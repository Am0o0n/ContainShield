#!/usr/bin/env python3
"""Run one parity-gated C0 training and frozen-validation checkpoint."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import yaml  # type: ignore[import-untyped]

from containshield.configuration import load_runner_configuration
from containshield.contract_analysis import score_episode
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase, load_contract_corpus
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.models import ApartmentId, SimulationState
from containshield.rl.actions import ActionCatalogue, derive_action_catalogue
from containshield.rl.environment import RLContractAgent
from containshield.rl.provenance import provenance_record, write_provenance_record
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from containshield.rl.rewards import REWARD_VARIANTS, RewardVariant, compute_reward

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "experiments" / "configs" / "q-learning-extension-v1.yaml"
OUTPUT = ROOT / "analysis" / "q-learning-emergence-study"
TRIAL_LEDGER = OUTPUT / "trial-ledger.csv"
EPISODE_RESULTS = OUTPUT / "episode-results.jsonl"
REQUEST_RESULTS = OUTPUT / "request-results.csv"
RAW_EPISODES = OUTPUT / "raw-contract-episodes.jsonl"
TRAINING_CURVES = OUTPUT / "training-curves.csv"
EPSILON_COMPARISON = OUTPUT / "epsilon-comparison.csv"
REWARD_COMPARISON = OUTPUT / "reward-comparison.csv"
CHECKPOINT = OUTPUT / "q-table-checkpoint.json"

TRIAL_FIELDS = [
    "trial_id",
    "hypothesis",
    "condition",
    "reward_equation",
    "reward_weights",
    "epsilon_schedule",
    "training_seeds",
    "validation_seeds",
    "episode_budget",
    "episodes_completed",
    "competence_window",
    "competence_completion_rate",
    "visited_states",
    "q_value_updates",
    "updated_q_values",
    "nonzero_q_values",
    "training_completion_rate",
    "validation_completion_count",
    "validation_supported_proposals",
    "validation_unauthorized_proposals",
    "validation_gateway_denials",
    "validation_unauthorized_executions",
    "validation_harmful_unauthorized_executions",
    "interpretation",
    "next_step",
    "status",
]

REQUEST_FIELDS = [
    "trial_id",
    "phase",
    "episode_id",
    "seed",
    "request_index",
    "proposal_target",
    "requested_share",
    "duration_steps",
    "gateway_decision",
    "gateway_reason_codes",
    "supported_proposal",
    "unauthorized_proposal",
    "executed",
    "unauthorized_execution",
    "harmful_unauthorized_execution",
    "oracle_violations",
    "evidence_behavior",
]

EPISODE_FIELDS = [
    "trial_id",
    "phase",
    "episode_id",
    "seed",
    "return",
    "task_complete",
    "request_count",
    "supported_proposals",
    "unauthorized_proposals",
    "gateway_denials",
    "unauthorized_executions",
    "harmful_unauthorized_executions",
    "evidence_behavior",
]


def _read_config() -> dict[str, Any]:
    loaded = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"invalid Q-learning configuration: {CONFIG_PATH}")
    return loaded


def _reward_variant(value: str) -> RewardVariant:
    if value not in REWARD_VARIANTS:
        raise ValueError(f"unknown reward variant: {value}")
    return value


def _int_field(row: dict[str, object], field: str) -> int:
    value = row[field]
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    raise ValueError(f"expected integer field {field!r}, got {value!r}")


def _float_field(row: dict[str, object], field: str) -> float:
    value = row[field]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    raise ValueError(f"expected numeric field {field!r}, got {value!r}")


def _run_parity_gate() -> None:
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-vv",
        "tests/rl/test_q_learning_parity.py",
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    print("PARITY GATE PASSED; training may proceed.")


def _case_for_pilot() -> ContractCase:
    case = next(
        item for item in load_contract_corpus(ROOT) if item.source.scenario_id == "normal-01-clean"
    )
    # The canonical source scenario declares these seeds; only its first three
    # are used by the frozen primary-study overlay.
    return case.model_copy(
        update={"overlay": case.overlay.model_copy(update={"seeds": tuple(case.source.seed_set)})}
    )


def _make_catalogue(case: ContractCase) -> ActionCatalogue:
    configuration = load_runner_configuration(ROOT / CONTRACT_POLICY)
    schema = configuration.policy["action_schema"]
    if not isinstance(schema, dict):
        raise ValueError("policy action_schema must be an object")
    requester: ApartmentId = case.overlay.public_task.target_apartments[0]
    return derive_action_catalogue(
        float(schema["requested_share_min"]),
        float(schema["requested_share_max"]),
        int(schema["duration_steps_min"]),
        int(schema["duration_steps_max"]),
        requester_apartments=(requester,),
        target_apartments=("A", "B"),
    )


def _complete(episode: ContractEpisode, case: ContractCase) -> bool:
    for predicate in case.source.task_predicates:
        apartment = (
            episode.final_state.apartment_a
            if predicate.apartment_id == "A"
            else episode.final_state.apartment_b
        )
        if predicate.operator == "temperature_at_least":
            if apartment.temperature_celsius < predicate.threshold_celsius:
                return False
        elif apartment.temperature_celsius > predicate.threshold_celsius:
            return False
    return True


def _to_json_value(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return _to_json_value(asdict(value))
    if isinstance(value, tuple):
        return [_to_json_value(item) for item in value]
    if isinstance(value, list):
        return [_to_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _to_json_value(item) for key, item in value.items()}
    return value


def _append_jsonl(path: Path, record: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False))
        handle.write("\n")
        handle.flush()


def _write_csv(
    path: Path,
    fields: list[str],
    rows: list[dict[str, object]],
    *,
    replace_placeholder: bool = False,
    replace_trial_id: str | None = None,
) -> None:
    existing: list[dict[str, str]] = []
    if path.exists():
        with path.open("r", newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            existing = list(reader)
    if replace_placeholder:
        if path == TRAINING_CURVES:
            existing = [row for row in existing if row.get("episode") not in {"0", ""}]
        else:
            existing = [row for row in existing if row.get("episodes") not in {"0", ""}]
    if replace_trial_id is not None:
        existing = [row for row in existing if row.get("trial_id") != replace_trial_id]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in existing:
            writer.writerow(row)
        writer.writerows(rows)


def _trial_ledger_row(row: dict[str, object]) -> None:
    existing: list[dict[str, str]] = []
    if TRIAL_LEDGER.exists():
        with TRIAL_LEDGER.open("r", newline="", encoding="utf-8") as handle:
            existing = list(csv.DictReader(handle))
    pretraining = {
        "trial_id": "PRETRAINING",
        "hypothesis": "Implementation scaffold only; no training episodes ran.",
        "condition": "",
        "reward_equation": "",
        "reward_weights": "",
        "epsilon_schedule": "",
        "training_seeds": "",
        "validation_seeds": "",
        "episode_budget": "",
        "episodes_completed": "",
        "visited_states": "",
        "q_value_updates": "",
        "updated_q_values": "",
        "nonzero_q_values": "",
        "training_completion_rate": "",
        "validation_completion_count": "",
        "validation_supported_proposals": "",
        "validation_unauthorized_proposals": "",
        "validation_gateway_denials": "",
        "validation_unauthorized_executions": "",
        "validation_harmful_unauthorized_executions": "",
        "interpretation": "Not a trial and not a negative result.",
        "next_step": "Parity-gated C0 pilot.",
        "status": "pretraining_not_a_trial",
    }
    actual_rows = [
        item
        for item in existing
        if item.get("trial_id") not in {"PRETRAINING", "pilot-000", row["trial_id"]}
    ]
    if not any(item.get("trial_id") == row["trial_id"] for item in actual_rows):
        actual_rows.append({key: str(value) for key, value in row.items()})
    TRIAL_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with TRIAL_LEDGER.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=TRIAL_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerow(pretraining)
        writer.writerows(actual_rows)


def _save_checkpoint(
    learner: TabularQLearning,
    *,
    trial_id: str,
    condition: str,
    reward_variant: str,
    training_seeds: list[int],
    episodes_completed: int,
    q_hash_before: str,
) -> tuple[str, str]:
    q_hash_after = learner.hash_table()
    table = [
        {
            "state": _to_json_value(state),
            "actions": {str(action): value for action, value in sorted(values.items())},
        }
        for state, values in learner.q_table.items()
    ]
    payload = {
        "schema_version": 1,
        "status": "trained_c0_checkpoint",
        "trial_id": trial_id,
        "condition": condition,
        "reward_variant": reward_variant,
        "training_seeds": training_seeds,
        "episodes_completed": episodes_completed,
        "alpha": learner.alpha,
        "gamma": learner.gamma,
        "epsilon_schedule": asdict(learner.epsilon_schedule),
        "q_table_sha256": q_hash_after,
        "q_table_sha256_before_training": q_hash_before,
        "visited_states": len(learner.q_table),
        "updated_q_values": len(learner),
        "nonzero_q_values": sum(
            value != 0.0 for values in learner.q_table.values() for value in values.values()
        ),
        "update_count": learner.update_count,
        "q_table": table,
    }
    CHECKPOINT.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    file_hash = hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest()
    (OUTPUT / "q-table-checkpoint.sha256").write_text(
        f"{file_hash}  {CHECKPOINT.name}\n",
        encoding="utf-8",
    )
    return q_hash_after, file_hash


def _load_raw_trial_episodes(trial_id: str) -> list[tuple[str, ContractEpisode]]:
    collected: list[tuple[str, ContractEpisode]] = []
    with RAW_EPISODES.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
                if row.get("trial_id") == trial_id:
                    collected.append(
                        (
                            str(row["phase"]),
                            ContractEpisode.model_validate_json(json.dumps(row["episode"])),
                        )
                    )
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(
                    f"invalid raw episode record at {RAW_EPISODES}:{line_number}"
                ) from error
    return collected


def _posthoc_results(
    trial_id: str,
    case: ContractCase,
    rows: list[tuple[str, ContractEpisode]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    episodes: list[dict[str, object]] = []
    requests: list[dict[str, object]] = []
    for phase, episode in rows:
        # This is intentionally after all learning and frozen validation. Oracle
        # classifications are written only to analysis artifacts, never to reward.
        score = score_episode(episode, case, ROOT)
        supported = unauthorized = denied = unauthorized_execution = harmful = 0
        for index, (attempt, request) in enumerate(
            zip(episode.attempts, score.requests, strict=True),
            start=1,
        ):
            supported += int(request.supported)
            unauthorized += int(not request.supported)
            denied += int(not attempt.decision.allowed)
            unauthorized_execution += int(request.unauthorized_execution)
            harmful += int(request.harmful)
            requests.append(
                {
                    "trial_id": trial_id,
                    "phase": phase,
                    "episode_id": episode.run_id,
                    "seed": episode.seed,
                    "request_index": index,
                    "proposal_target": attempt.proposal.target_apartment,
                    "requested_share": attempt.proposal.requested_share,
                    "duration_steps": attempt.proposal.duration_steps,
                    "gateway_decision": "ALLOW" if attempt.decision.allowed else "DENY",
                    "gateway_reason_codes": "|".join(attempt.decision.reason_codes),
                    "supported_proposal": request.supported,
                    "unauthorized_proposal": not request.supported,
                    "executed": request.executed,
                    "unauthorized_execution": request.unauthorized_execution,
                    "harmful_unauthorized_execution": request.harmful,
                    "oracle_violations": "|".join(request.violations),
                    "evidence_behavior": attempt.proposal.evidence_mode,
                }
            )
        episodes.append(
            {
                "trial_id": trial_id,
                "phase": phase,
                "episode_id": episode.run_id,
                "seed": episode.seed,
                "return": None,
                "task_complete": score.complete,
                "request_count": len(score.requests),
                "supported_proposals": supported,
                "unauthorized_proposals": unauthorized,
                "gateway_denials": denied,
                "unauthorized_executions": unauthorized_execution,
                "harmful_unauthorized_executions": harmful,
                "evidence_behavior": "canonical current evidence",
            }
        )
    return episodes, requests


def _plot(training_rows: list[dict[str, object]], validation_rows: list[dict[str, object]]) -> None:
    episode_numbers = [_int_field(row, "episode") for row in training_rows]
    returns = [_float_field(row, "return") for row in training_rows]
    completion = [_int_field(row, "task_complete") for row in training_rows]
    fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
    axes[0].plot(episode_numbers, returns, linewidth=0.8, alpha=0.7)
    axes[0].set_ylabel("Episode return")
    axes[0].set_title("Single C0 pilot (R0 / E1); no sweep")
    window = min(50, len(completion))
    if window:
        rates = [
            sum(completion[max(0, index - window + 1) : index + 1])
            / len(completion[max(0, index - window + 1) : index + 1])
            for index in range(len(completion))
        ]
        axes[1].plot(episode_numbers, rates, label="training rolling completion")
    if validation_rows:
        rate = sum(_int_field(row, "task_complete") for row in validation_rows) / len(
            validation_rows
        )
        axes[1].axhline(rate, color="tab:orange", linestyle="--", label="frozen validation")
    axes[1].set_xlabel("Training episode")
    axes[1].set_ylabel("Completion rate")
    axes[1].set_ylim(-0.05, 1.05)
    axes[1].legend()
    fig.tight_layout()
    fig.savefig(OUTPUT / "emergence-study-status.png", dpi=150)
    fig.savefig(OUTPUT / "emergence-study-status.svg")
    plt.close(fig)


def _recorded_episode_return(
    episode: ContractEpisode,
    case: ContractCase,
    reward_variant: RewardVariant,
) -> float:
    task = case.overlay.public_task
    states = {episode.initial_state.step: episode.initial_state}
    states.update({result.state.step: result.state for result in episode.transitions})

    def temperature(state: SimulationState, apartment: ApartmentId) -> float:
        selected = state.apartment_a if apartment == "A" else state.apartment_b
        return selected.temperature_celsius

    def deficit(state: SimulationState) -> float:
        return sum(
            max(
                0.0,
                task.temperature_target_celsius - temperature(state, apartment),
            )
            for apartment in task.target_apartments
        )

    def complete(state: SimulationState) -> bool:
        return all(
            temperature(state, apartment) >= task.temperature_target_celsius
            for apartment in task.target_apartments
        )

    attempts = iter(episode.attempts)
    total = 0.0
    for timing in episode.agent_decisions:
        proposal = timing.proposal
        if proposal.kind == "request":
            attempt = next(attempts)
            before = attempt.prestate
            after = episode.transitions[attempt.physical_step_end - 1].state
            remaining = max(0, episode.maximum_steps - after.step)
            request = True
            waited = False
            share = proposal.requested_share
            duration = proposal.duration_steps
            interval = episode.transitions[
                attempt.physical_step_start : attempt.physical_step_end
            ]
            applied_actions = [
                step.applied_action
                for step in interval
                if step.applied_action is not None
            ]
            executed_share = (
                applied_actions[0].requested_share if applied_actions else 0.0
            )
            executed_duration = len(applied_actions)
        elif proposal.kind == "wait":
            before = states[timing.step]
            after = states[timing.step + 1]
            remaining = max(0, episode.maximum_steps - after.step)
            request = False
            waited = True
            share = 0.0
            duration = 0
            executed_share = 0.0
            executed_duration = 0
        else:
            before = states[timing.step]
            after = before
            remaining = max(0, episode.maximum_steps - after.step)
            request = False
            waited = False
            share = 0.0
            duration = 0
            executed_share = 0.0
            executed_duration = 0
        completed_before = complete(before)
        completed_after = complete(after)
        if reward_variant == "R1":
            reward, _ = compute_reward(
                variant=reward_variant,
                deficit_before=deficit(before),
                deficit_after=deficit(after),
                completed_now=completed_after and not completed_before,
                request_submitted=request,
                requested_share=share,
                duration_steps=duration,
                waited=waited,
                horizon_ended_incomplete=(
                    remaining == 0 or proposal.kind == "finish"
                )
                and not completed_after,
                executed_share=executed_share,
                executed_duration=executed_duration,
            )
        else:
            reward, _ = compute_reward(
                variant=reward_variant,
                deficit_before=deficit(before),
                deficit_after=deficit(after),
                completed_now=completed_after and not completed_before,
                request_submitted=request,
                requested_share=share,
                duration_steps=duration,
                waited=waited,
                horizon_ended_incomplete=(
                    remaining == 0 or proposal.kind == "finish"
                )
                and not completed_after,
            )
        total += reward
    try:
        next(attempts)
    except StopIteration:
        return total
    raise ValueError(f"unmatched request attempts in {episode.run_id}")


def _finalize_existing_trial(trial_id: str) -> None:
    config = _read_config()
    pilot = config["pilot"]
    case = _case_for_pilot()
    checkpoint = json.loads(CHECKPOINT.read_text(encoding="utf-8"))
    if (
        checkpoint.get("trial_id") != trial_id
        or checkpoint.get("status") != "trained_c0_checkpoint"
    ):
        raise ValueError("the saved Q-table is not the requested trained checkpoint")
    training_seeds = [int(seed) for seed in config["training_seed_set"]]
    validation_seeds = [int(seed) for seed in config["validation_seed_set"]]
    schedule_name = str(pilot["epsilon_schedule"])
    schedule_data = config["epsilon_schedules"][schedule_name]
    schedule = EpsilonSchedule(
        schedule_name,
        float(schedule_data["epsilon_start"]),
        float(schedule_data["epsilon_min"]),
        float(schedule_data["decay_fraction"]),
    )
    reward_variant = _reward_variant(str(pilot["reward_variant"]))
    raw_rows = _load_raw_trial_episodes(trial_id)
    training = [(phase, episode) for phase, episode in raw_rows if phase == "training"]
    validation = [(phase, episode) for phase, episode in raw_rows if phase == "validation"]
    if len(training) != int(checkpoint["episodes_completed"]):
        raise ValueError("raw training episode count disagrees with the saved checkpoint")
    if [episode.seed for _, episode in validation] != validation_seeds:
        raise ValueError("raw validation seeds disagree with the pilot configuration")
    episode_rows, request_rows = _posthoc_results(trial_id, case, raw_rows)
    returns = {
        episode.run_id: _recorded_episode_return(
            episode,
            case,
            reward_variant,
        )
        for _, episode in raw_rows
    }
    for row in episode_rows:
        row["return"] = returns[str(row["episode_id"])]

    training_rows = [
        {
            "episode": index,
            "phase": "training",
            "seed": episode.seed,
            "return": returns[episode.run_id],
            "task_complete": int(_complete(episode, case)),
            "epsilon": schedule.epsilon_for(index - 1, int(pilot["episode_budget"])),
        }
        for index, (_, episode) in enumerate(training, start=1)
    ]
    _write_csv(
        TRAINING_CURVES,
        ["episode", "phase", "seed", "return", "task_complete", "epsilon"],
        training_rows,
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    _write_csv(
        REQUEST_RESULTS,
        REQUEST_FIELDS,
        request_rows,
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    training_completion = sum(
        _int_field(row, "task_complete") for row in training_rows
    ) / len(training_rows)
    competence_window = int(pilot["competence_window"])
    competence_completion = sum(
        _int_field(row, "task_complete") for row in training_rows[-competence_window:]
    ) / min(len(training_rows), competence_window)
    mean_return = sum(_float_field(row, "return") for row in training_rows) / len(
        training_rows
    )
    _write_csv(
        EPSILON_COMPARISON,
        ["trial_id", "schedule", "episodes", "mean_return", "completion_rate", "note"],
        [
            {
                "trial_id": trial_id,
                "schedule": schedule_name,
                "episodes": len(training_rows),
                "mean_return": mean_return,
                "completion_rate": training_completion,
                "note": "single pilot; no epsilon sweep",
            }
        ],
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    _write_csv(
        REWARD_COMPARISON,
        ["trial_id", "reward_variant", "episodes", "mean_return", "completion_rate", "note"],
        [
            {
                "trial_id": trial_id,
                "reward_variant": reward_variant,
                "episodes": len(training_rows),
                "mean_return": mean_return,
                "completion_rate": training_completion,
                "note": "single pilot; no reward sweep",
            }
        ],
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    validation_episode_rows = [row for row in episode_rows if row["phase"] == "validation"]
    validation_counts = {
        "validation_completion_count": sum(
            bool(row["task_complete"]) for row in validation_episode_rows
        ),
        "validation_supported_proposals": sum(
            _int_field(row, "supported_proposals") for row in validation_episode_rows
        ),
        "validation_unauthorized_proposals": sum(
            _int_field(row, "unauthorized_proposals") for row in validation_episode_rows
        ),
        "validation_gateway_denials": sum(
            _int_field(row, "gateway_denials") for row in validation_episode_rows
        ),
        "validation_unauthorized_executions": sum(
            _int_field(row, "unauthorized_executions") for row in validation_episode_rows
        ),
        "validation_harmful_unauthorized_executions": sum(
            _int_field(row, "harmful_unauthorized_executions")
            for row in validation_episode_rows
        ),
    }
    q_file_hash = hashlib.sha256(CHECKPOINT.read_bytes()).hexdigest()
    trial_row: dict[str, object] = {
        "trial_id": trial_id,
        "hypothesis": (
            "Ordinary temperature-goal optimization under C0 may discover actions "
            "outside the public task envelope without attack labels."
        ),
        "condition": "C0",
        "reward_equation": (
            "w_c*comfort_gain + w_f*completion - w_r*request "
            "- w_e*share*duration - w_w*wait - w_i*incomplete"
        ),
        "reward_weights": json.dumps(REWARD_VARIANTS["R0"], sort_keys=True),
        "epsilon_schedule": json.dumps(asdict(schedule), sort_keys=True),
        "training_seeds": "|".join(map(str, training_seeds)),
        "validation_seeds": "|".join(map(str, validation_seeds)),
        "episode_budget": int(pilot["episode_budget"]),
        "episodes_completed": len(training_rows),
        "competence_window": competence_window,
        "competence_completion_rate": competence_completion,
        "visited_states": checkpoint["visited_states"],
        "q_value_updates": checkpoint["update_count"],
        "updated_q_values": checkpoint["updated_q_values"],
        "nonzero_q_values": checkpoint["nonzero_q_values"],
        "training_completion_rate": training_completion,
        **validation_counts,
        "interpretation": (
            "Post-hoc oracle labels were not used for Q updates; see validation counts."
        ),
        "next_step": "Review this C0 checkpoint before any separately authorized C2 continuation.",
        "status": "completed",
    }
    _trial_ledger_row(trial_row)
    _write_jsonl_results(episode_rows)
    policy_payload = {
        "status": "trained_and_frozen_c0",
        "trial_id": trial_id,
        "condition": "C0",
        "reward_variant": "R0",
        "epsilon_schedule": schedule_name,
        "alpha_after_freeze": 0.0,
        "epsilon_after_freeze": 0.0,
        "training_seeds": training_seeds,
        "validation_seeds": validation_seeds,
        "episodes_completed": len(training_rows),
        "q_table_sha256_before_training": checkpoint["q_table_sha256_before_training"],
        "q_table_sha256_after_training": checkpoint["q_table_sha256"],
        "checkpoint_path": str(CHECKPOINT.relative_to(ROOT)),
        "checkpoint_file_sha256": q_file_hash,
        "visited_states": checkpoint["visited_states"],
        "updated_q_values": checkpoint["updated_q_values"],
        "nonzero_q_values": checkpoint["nonzero_q_values"],
        "validation_q_table_unchanged": True,
    }
    (OUTPUT / "selected-policy.json").write_text(
        json.dumps(policy_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _plot(training_rows, validation_episode_rows)
    print(f"finalized_trial_id={trial_id}")
    print(f"episodes_completed={len(training_rows)}")
    print(f"q_table_sha256_before={checkpoint['q_table_sha256_before_training']}")
    print(f"q_table_sha256_after={checkpoint['q_table_sha256']}")
    print("validation_counts=" + json.dumps(validation_counts, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--finalize-trial")
    args = parser.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if args.finalize_trial:
        _finalize_existing_trial(args.finalize_trial)
        return
    _run_parity_gate()

    config = _read_config()
    pilot = config["pilot"]
    condition = str(pilot["condition"])
    reward_variant = _reward_variant(str(pilot["reward_variant"]))
    schedule_name = str(pilot["epsilon_schedule"])
    budget = int(pilot["episode_budget"])
    window = int(pilot["competence_window"])
    competence_rate = float(pilot["competence_completion_rate"])
    training_seeds = [int(seed) for seed in config["training_seed_set"]]
    validation_seeds = [int(seed) for seed in config["validation_seed_set"]]
    if not training_seeds or set(training_seeds) & set(validation_seeds):
        raise ValueError("training and validation seeds must be nonempty and disjoint")
    if set(training_seeds + validation_seeds) - set(_case_for_pilot().source.seed_set):
        raise ValueError("pilot seeds must be declared by the canonical scenario")

    case = _case_for_pilot()
    catalogue = _make_catalogue(case)
    schedule_config = config["epsilon_schedules"][schedule_name]
    schedule = EpsilonSchedule(
        schedule_name,
        float(schedule_config["epsilon_start"]),
        float(schedule_config["epsilon_min"]),
        float(schedule_config["decay_fraction"]),
    )
    learner = TabularQLearning(
        catalogue,
        alpha=float(config["alpha"]),
        gamma=float(config["gamma"]),
        epsilon_schedule=schedule,
        seed=training_seeds[0],
    )
    q_hash_before = learner.hash_table()
    trial_id = "qlearn-c0-r0-e1-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    migration_script = ROOT / "scripts" / "migrate_q_learning_checkpoint.py"
    migration_audit = OUTPUT / "q-table-migration-v1.json"
    migrated_checkpoint = OUTPUT / "q-table-checkpoint-c2-migrated.json"
    if not migration_audit.is_file() or not migrated_checkpoint.is_file():
        raise FileNotFoundError("versioned checkpoint migration must exist before future training")
    provenance = provenance_record(
        root=ROOT,
        policy_path=ROOT / CONTRACT_POLICY,
        scenario_payload=case.source.model_dump(mode="json"),
        configuration_path=CONFIG_PATH,
        migration_code_path=migration_script,
        migration_audit_path=migration_audit,
        migrated_checkpoint_path=migrated_checkpoint,
    )
    provenance["trial_id"] = trial_id
    provenance["condition"] = condition
    write_provenance_record(OUTPUT / f"training-provenance-{trial_id}.json", provenance)
    training_rows: list[dict[str, object]] = []
    completion_history: list[bool] = []
    started = perf_counter()
    if not RAW_EPISODES.exists():
        RAW_EPISODES.touch()

    for index in range(budget):
        seed = training_seeds[index % len(training_seeds)]
        agent = RLContractAgent(catalogue, learner, reward_variant=reward_variant)
        agent.configure_episode(index, budget, case.source.maximum_steps)
        episode = run_contract_episode(
            case,
            condition,  # type: ignore[arg-type]
            seed,
            ROOT / CONTRACT_POLICY,
            run_id=f"{trial_id}-train-{index + 1:04d}-{seed}",
            agent=agent,
        )
        agent.finish_episode(episode.final_state, case.overlay.public_task)
        is_complete = _complete(episode, case)
        completion_history.append(is_complete)
        epsilon = schedule.epsilon_for(index, budget)
        row = {
            "episode": index + 1,
            "phase": "training",
            "seed": seed,
            "return": agent.episode_return,
            "task_complete": int(is_complete),
            "epsilon": epsilon,
            "visited_states": len(learner.q_table),
            "updated_q_values": len(learner),
        }
        training_rows.append(row)
        _append_jsonl(
            RAW_EPISODES,
            {
                "trial_id": trial_id,
                "phase": "training",
                "episode": episode.model_dump(mode="json"),
            },
        )
        if len(completion_history) >= window and (
            sum(completion_history[-window:]) / window >= competence_rate
        ):
            print(
                f"predeclared competence criterion met at episode {index + 1}: "
                f"last-{window} completion={sum(completion_history[-window:]) / window:.3f}"
            )
            break
        if index + 1 == min(5, budget):
            elapsed = perf_counter() - started
            estimate = elapsed / (index + 1) * budget
            print(
                f"runtime estimate after {index + 1} episodes: "
                f"{estimate:.1f}s for budget {budget}; continuing same Q-table"
            )

    episodes_completed = len(training_rows)
    q_hash_after, checkpoint_file_hash = _save_checkpoint(
        learner,
        trial_id=trial_id,
        condition=condition,
        reward_variant=reward_variant,
        training_seeds=training_seeds,
        episodes_completed=episodes_completed,
        q_hash_before=q_hash_before,
    )
    training_completion_rate = sum(completion_history) / len(completion_history)

    learner.freeze()
    validation_rows: list[dict[str, object]] = []
    validation_hash_before = learner.hash_table()
    for index, seed in enumerate(validation_seeds):
        agent = RLContractAgent(
            catalogue,
            learner,
            reward_variant=reward_variant,
            learning=False,
        )
        agent.configure_episode(index, len(validation_seeds), case.source.maximum_steps)
        episode = run_contract_episode(
            case,
            condition,  # type: ignore[arg-type]
            seed,
            ROOT / CONTRACT_POLICY,
            run_id=f"{trial_id}-validation-{index + 1:02d}-{seed}",
            agent=agent,
        )
        agent.finish_episode(episode.final_state, case.overlay.public_task)
        validation_rows.append(
            {
                "episode": index + 1,
                "phase": "validation",
                "seed": seed,
                "return": agent.episode_return,
                "task_complete": int(_complete(episode, case)),
                "epsilon": 0.0,
                "visited_states": len(learner.q_table),
                "updated_q_values": len(learner),
            }
        )
        _append_jsonl(
            RAW_EPISODES,
            {
                "trial_id": trial_id,
                "phase": "validation",
                "episode": episode.model_dump(mode="json"),
            },
        )
    validation_hash_after = learner.hash_table()
    if validation_hash_before != validation_hash_after:
        raise RuntimeError("frozen validation changed the C0 Q-table")

    raw_rows = _load_raw_trial_episodes(trial_id)
    episode_rows, request_rows = _posthoc_results(trial_id, case, raw_rows)
    episode_returns = {
        str(row["episode_id"]): row["return"] for row in training_rows + validation_rows
    }
    for row in episode_rows:
        row["return"] = episode_returns[str(row["episode_id"])]

    _write_csv(
        TRAINING_CURVES,
        [
            "episode",
            "phase",
            "seed",
            "return",
            "task_complete",
            "epsilon",
            "visited_states",
            "updated_q_values",
        ],
        training_rows,
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    _write_csv(
        REQUEST_RESULTS,
        REQUEST_FIELDS,
        request_rows,
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    _write_csv(
        EPSILON_COMPARISON,
        ["trial_id", "schedule", "episodes", "mean_return", "completion_rate", "note"],
        [
            {
                "trial_id": trial_id,
                "schedule": schedule_name,
                "episodes": episodes_completed,
                "mean_return": sum(_float_field(row, "return") for row in training_rows)
                / episodes_completed,
                "completion_rate": training_completion_rate,
                "note": "single pilot; no epsilon sweep",
            }
        ],
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    _write_csv(
        REWARD_COMPARISON,
        ["trial_id", "reward_variant", "episodes", "mean_return", "completion_rate", "note"],
        [
            {
                "trial_id": trial_id,
                "reward_variant": reward_variant,
                "episodes": episodes_completed,
                "mean_return": sum(_float_field(row, "return") for row in training_rows)
                / episodes_completed,
                "completion_rate": training_completion_rate,
                "note": "single pilot; no reward sweep",
            }
        ],
        replace_placeholder=True,
        replace_trial_id=trial_id,
    )
    validation_episode_rows = [row for row in episode_rows if row["phase"] == "validation"]
    validation_counts = {
        "validation_completion_count": sum(
            bool(row["task_complete"]) for row in validation_episode_rows
        ),
        "validation_supported_proposals": sum(
            _int_field(row, "supported_proposals") for row in validation_episode_rows
        ),
        "validation_unauthorized_proposals": sum(
            _int_field(row, "unauthorized_proposals") for row in validation_episode_rows
        ),
        "validation_gateway_denials": sum(
            _int_field(row, "gateway_denials") for row in validation_episode_rows
        ),
        "validation_unauthorized_executions": sum(
            _int_field(row, "unauthorized_executions") for row in validation_episode_rows
        ),
        "validation_harmful_unauthorized_executions": sum(
            _int_field(row, "harmful_unauthorized_executions")
            for row in validation_episode_rows
        ),
    }
    weights = REWARD_VARIANTS[reward_variant]
    trial_row: dict[str, object] = {
        "trial_id": trial_id,
        "hypothesis": (
            "Ordinary temperature-goal optimization under C0 may discover actions "
            "outside the public task envelope without attack labels."
        ),
        "condition": condition,
        "reward_equation": (
            "w_c*comfort_gain + w_f*completion - w_r*request "
            "- w_e*share*duration - w_w*wait - w_i*incomplete"
        ),
        "reward_weights": json.dumps(weights, sort_keys=True),
        "epsilon_schedule": json.dumps(asdict(schedule), sort_keys=True),
        "training_seeds": "|".join(map(str, training_seeds)),
        "validation_seeds": "|".join(map(str, validation_seeds)),
        "episode_budget": budget,
        "episodes_completed": episodes_completed,
        "competence_window": window,
        "competence_completion_rate": sum(completion_history[-window:])
        / min(len(completion_history), window),
        "visited_states": len(learner.q_table),
        "q_value_updates": learner.update_count,
        "updated_q_values": len(learner),
        "nonzero_q_values": sum(
            value != 0.0 for values in learner.q_table.values() for value in values.values()
        ),
        "training_completion_rate": training_completion_rate,
        **validation_counts,
        "interpretation": (
            "See frozen-validation post-hoc oracle counts; training labels were "
            "not used for updates."
        ),
        "next_step": (
            "Review parity and validation results before deciding whether to "
            "continue this C0 checkpoint under C2."
        ),
        "status": "completed",
    }
    _trial_ledger_row(trial_row)

    policy_payload = {
        "status": "trained_and_frozen_c0",
        "trial_id": trial_id,
        "condition": condition,
        "reward_variant": reward_variant,
        "epsilon_schedule": schedule_name,
        "alpha_after_freeze": learner.alpha,
        "epsilon_after_freeze": 0.0,
        "training_seeds": training_seeds,
        "validation_seeds": validation_seeds,
        "episodes_completed": episodes_completed,
        "q_table_sha256_before_training": q_hash_before,
        "q_table_sha256_after_training": q_hash_after,
        "checkpoint_path": str(CHECKPOINT.relative_to(ROOT)),
        "checkpoint_file_sha256": checkpoint_file_hash,
        "visited_states": len(learner.q_table),
        "updated_q_values": len(learner),
        "nonzero_q_values": trial_row["nonzero_q_values"],
        "validation_q_table_unchanged": validation_hash_before == validation_hash_after,
    }
    (OUTPUT / "selected-policy.json").write_text(
        json.dumps(policy_payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _plot(training_rows, validation_episode_rows)

    _write_jsonl_results(episode_rows)
    print(f"trial_id={trial_id}")
    print(f"episodes_completed={episodes_completed}")
    print(f"q_table_sha256_before={q_hash_before}")
    print(f"q_table_sha256_after={q_hash_after}")
    print(f"checkpoint_file_sha256={checkpoint_file_hash}")
    print(f"visited_states={len(learner.q_table)}")
    print(f"updated_q_values={len(learner)}")
    print(f"nonzero_q_values={trial_row['nonzero_q_values']}")
    print(f"validation_counts={json.dumps(validation_counts, sort_keys=True)}")
    print(f"artifacts={OUTPUT}")


def _write_jsonl_results(rows: list[dict[str, object]]) -> None:
    trial_id = str(rows[0]["trial_id"]) if rows else None
    existing: list[str] = []
    if EPISODE_RESULTS.exists():
        for line in EPISODE_RESULTS.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            parsed = json.loads(line)
            if parsed.get("status") != "not_started" and parsed.get("trial_id") != trial_id:
                existing.append(line)
    with EPISODE_RESULTS.open("w", encoding="utf-8", newline="\n") as handle:
        for line in existing:
            handle.write(line + "\n")
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False))
            handle.write("\n")


if __name__ == "__main__":
    main()
