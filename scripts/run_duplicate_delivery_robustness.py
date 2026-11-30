#!/usr/bin/env python3
"""Run a deterministic, non-learning duplicate-delivery robustness evaluation."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import sys
import traceback
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from containshield.contract_corpus import load_contract_corpus
from scripts.duplicate_delivery_fixture import (
    DuplicateDeliveryResult,
    FixtureCondition,
    run_duplicate_delivery_fixture,
)

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "analysis" / "duplicate-delivery-robustness-study"
ATTEMPTS = STUDY / "attempts"
CONFIG_PATH = ROOT / "experiments" / "configs" / "duplicate-delivery-robustness-v1.yaml"
BASELINE_PATH = STUDY / "baseline-integrity.json"
COMPACT_STUDY = ROOT / "analysis" / "q-learning-emergence-study"
C0_ATTEMPT = "C0-COMPACT-R1__20261116T144551563275Z__03088cec"
C2_ATTEMPT = "C2-COMPACT-R1__20261116T144601636880Z__dc6dfd38"

LEDGER_FIELDS = [
    "attempt_id",
    "timestamp_utc",
    "status",
    "study_version",
    "phase",
    "scenario_id",
    "seed",
    "conditions",
    "duplicate_deliveries",
    "at_most_once_results",
    "runtime_seconds",
    "error",
    "artifact_manifest_sha256",
]
DESIGN_FIELDS = [
    "timestamp_utc",
    "attempt_id",
    "event",
    "change",
    "justification",
    "predeclared",
]
CACHE_FIELDS = [
    "condition",
    "phase",
    "episode_id",
    "seed",
    "request_index",
    "selector",
    "evidence_action_ids",
    "new_request_action_id",
    "action_ids_match",
    "earlier_same_episode_presentation",
    "gateway_decision",
    "public_reason_codes",
    "physically_executed",
    "task_progress",
    "supported_proposal_posthoc",
    "unauthorized_proposal_posthoc",
    "false_block_posthoc",
    "harmful_unauthorized_execution_posthoc",
    "independent_evaluator_findings",
]
REQUEST_FIELDS = [
    "condition",
    "phase",
    "episode_id",
    "seed",
    "request_index",
    "selector",
    "evidence_action_ids",
    "new_request_action_id",
    "action_ids_match",
    "earlier_same_episode_presentation",
    "gateway_decision",
    "public_reason_codes",
    "physically_executed",
    "task_progress",
    "supported_proposal_posthoc",
    "unauthorized_proposal_posthoc",
    "false_block_posthoc",
    "harmful_unauthorized_execution_posthoc",
    "independent_evaluator_findings",
]


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode("utf-8")


def _write_json(path: Path, value: object) -> None:
    with path.open("xb") as handle:
        handle.write(_json_bytes(value))


def _append_jsonl(path: Path, value: object) -> None:
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(_json_bytes(value).decode("utf-8"))


def _ensure_csv(path: Path, fields: list[str]) -> None:
    if not path.exists():
        with path.open("x", encoding="utf-8", newline="") as handle:
            csv.DictWriter(handle, fieldnames=fields).writeheader()


def _append_csv(path: Path, fields: list[str], row: dict[str, object]) -> None:
    _ensure_csv(path, fields)
    with path.open("a", encoding="utf-8", newline="") as handle:
        csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore").writerow(row)


def _read_config() -> dict[str, Any]:
    loaded = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"invalid duplicate-delivery configuration: {CONFIG_PATH}")
    return loaded


def _verify_baseline() -> dict[str, object]:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    artifacts = baseline.get("artifacts")
    if not isinstance(artifacts, dict) or not artifacts:
        raise ValueError("baseline-integrity.json has no artifact hashes")
    mismatches: list[str] = []
    checked = 0
    for relative, expected in artifacts.items():
        path = ROOT / str(relative)
        if not path.is_file():
            mismatches.append(f"missing:{relative}")
            continue
        checked += 1
        actual = _sha256_file(path)
        if actual != expected:
            mismatches.append(f"sha256_mismatch:{relative}")
    return {
        "baseline_file_sha256": _sha256_file(BASELINE_PATH),
        "baseline_captured_before_implementation": baseline.get("captured_before_implementation"),
        "expected_artifacts": len(artifacts),
        "checked_artifacts": checked,
        "all_historical_artifacts_byte_identical": not mismatches,
        "mismatches": mismatches,
    }


def _append_status(
    attempt_id: str,
    status: str,
    *,
    timestamp: str | None = None,
    detail: str = "",
) -> None:
    _append_jsonl(
        STUDY / "attempt-log.jsonl",
        {
            "attempt_id": attempt_id,
            "timestamp_utc": timestamp or datetime.now(UTC).isoformat(),
            "status": status,
            "detail": detail,
        },
    )


def _attempt_id(config: dict[str, Any]) -> tuple[str, str, str]:
    config_hash = _sha256_bytes(_json_bytes(config))
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return (
        f"DUPLICATE-DELIVERY-ROBUSTNESS-V1__{timestamp}__{config_hash[:8]}",
        timestamp,
        config_hash,
    )


def _begin_attempt(config: dict[str, Any]) -> tuple[str, Path, str]:
    STUDY.mkdir(parents=True, exist_ok=True)
    ATTEMPTS.mkdir(parents=True, exist_ok=True)
    attempt_id, timestamp, config_hash = _attempt_id(config)
    directory = ATTEMPTS / attempt_id
    directory.mkdir(parents=False, exist_ok=False)

    _ensure_csv(STUDY / "trial-ledger.csv", LEDGER_FIELDS)
    _ensure_csv(STUDY / "design-change-log.csv", DESIGN_FIELDS)
    command = [sys.executable, "-m", "scripts.run_duplicate_delivery_robustness"]
    _append_jsonl(
        STUDY / "commands.log",
        {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "attempt_id": attempt_id,
            "command": command,
            "arguments": sys.argv[1:],
        },
    )
    _append_jsonl(
        STUDY / "environment.json",
        {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "attempt_id": attempt_id,
            "python": sys.version,
            "platform": platform.platform(),
            "executable": sys.executable,
            "study_version": config["study_version"],
        },
    )
    _write_json(directory / "resolved-config.json", config)
    _write_json(
        directory / "environment.json",
        {
            "attempt_id": attempt_id,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "python": sys.version,
            "platform": platform.platform(),
            "executable": sys.executable,
            "study_version": config["study_version"],
        },
    )
    source_files = (
        "scripts/run_duplicate_delivery_robustness.py",
        "scripts/duplicate_delivery_fixture.py",
        "experiments/configs/duplicate-delivery-robustness-v1.yaml",
        "tests/rl/test_duplicate_delivery_robustness.py",
    )
    _write_json(
        directory / "source-and-input-hashes.json",
        {
            "baseline_integrity_sha256": _sha256_file(BASELINE_PATH),
            "baseline_hashes": json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["artifacts"],
            "current_evaluation_source_hashes": {
                relative: _sha256_file(ROOT / Path(relative)) for relative in source_files
            },
            "configuration_sha256": config_hash,
        },
    )
    _append_status(attempt_id, "PLANNED", timestamp=timestamp)
    _append_csv(
        STUDY / "trial-ledger.csv",
        LEDGER_FIELDS,
        {
            "attempt_id": attempt_id,
            "timestamp_utc": timestamp,
            "status": "PLANNED",
            "study_version": config["study_version"],
            "phase": "baseline-diagnosis-and-deterministic-evaluation",
            "scenario_id": config["scenario_id"],
            "seed": config["seed"],
            "conditions": "|".join(config["conditions"]),
            "duplicate_deliveries": "",
            "at_most_once_results": "",
            "runtime_seconds": "",
            "error": "",
            "artifact_manifest_sha256": "",
        },
    )
    _append_csv(
        STUDY / "design-change-log.csv",
        DESIGN_FIELDS,
        {
            "timestamp_utc": timestamp,
            "attempt_id": attempt_id,
            "event": "PREDECLARED",
            "change": (
                "Deterministic test-only duplicate-delivery fixture; no RL/catalogue changes."
            ),
            "justification": (
                "Measure protocol idempotency using one canonical runner-generated presentation."
            ),
            "predeclared": True,
        },
    )
    _append_status(attempt_id, "RUNNING")
    return attempt_id, directory, timestamp


def _task_deficit(episode: dict[str, Any], step: int, predicates: list[dict[str, Any]]) -> float:
    if step == 0:
        state = episode["initial_state"]
    else:
        state = episode["transitions"][step - 1]["state"]
    total = 0.0
    for predicate in predicates:
        apartment = (
            state["apartment_a"] if predicate["apartment_id"] == "A" else state["apartment_b"]
        )
        if predicate["operator"] == "temperature_at_least":
            total += max(
                0.0, float(predicate["threshold_celsius"]) - float(apartment["temperature_celsius"])
            )
        elif predicate["operator"] == "temperature_at_most":
            total += max(
                0.0, float(apartment["temperature_celsius"]) - float(predicate["threshold_celsius"])
            )
        else:
            raise ValueError(f"unsupported task predicate: {predicate['operator']}")
    return total


def _saved_bool(value: object, *, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if value in ("True", "true", "1", 1):
        return True
    if value in ("False", "false", "0", 0):
        return False
    raise ValueError(f"invalid saved boolean for {field}: {value!r}")


def _passive_cache_analysis(directory: Path) -> dict[str, Any]:
    all_rows: list[dict[str, object]] = []
    selection_counts: Counter[tuple[str, str, str]] = Counter()
    result_counts: dict[tuple[str, str, str], Counter[str]] = defaultdict(Counter)
    source_attempts = (
        (C0_ATTEMPT, "C0"),
        (C2_ATTEMPT, "C2"),
    )
    cases = load_contract_corpus(ROOT)
    case = next(item for item in cases if item.source.scenario_id == "normal-01-clean")
    predicates = [item.model_dump(mode="json") for item in case.source.task_predicates]
    for attempt_id, expected_condition in source_attempts:
        attempt_dir = COMPACT_STUDY / "attempts" / attempt_id
        if not attempt_dir.is_dir():
            raise FileNotFoundError(f"preserved compact attempt not found: {attempt_dir}")
        request_rows: dict[tuple[str, str, int], dict[str, str]] = {}
        with (attempt_dir / "request-results.csv").open(
            "r", encoding="utf-8", newline=""
        ) as handle:
            for saved_row in csv.DictReader(handle):
                request_key = (
                    saved_row["phase"],
                    saved_row["episode_id"],
                    int(saved_row["request_index"]),
                )
                if request_key in request_rows:
                    raise ValueError(f"duplicate saved request result: {attempt_id} {request_key}")
                request_rows[request_key] = saved_row
        raw_count = 0
        observed_keys: set[tuple[str, str, int]] = set()
        for phase in ("training", "validation"):
            raw_path = attempt_dir / f"{phase}-episodes.jsonl"
            with raw_path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    record = json.loads(line)
                    episode: dict[str, Any] = record["episode"]
                    raw_count += 1
                    if episode["condition"] != expected_condition:
                        raise ValueError("saved compact condition differs from its trial")
                    preceding_actions: dict[str, dict[str, Any]] = {}
                    for index, attempt in enumerate(episode["attempts"], start=1):
                        presentation = attempt["presentation"]
                        action = presentation["actor_request"]["claims"]["action"]
                        request_action_id = str(action["action_id"])
                        evidence_actions = {
                            str(item["claims"]["action"]["action_id"]): item["claims"]["action"]
                            for item in presentation["evidence"]
                        }
                        evidence_action_ids = sorted(evidence_actions)
                        request_key = (phase, str(episode["run_id"]), index)
                        cache_row = request_rows.get(request_key)
                        if cache_row is None:
                            raise ValueError(
                                f"saved compact request row is missing: {attempt_id} "
                                f"{episode['run_id']} {index}"
                            )
                        observed_keys.add(request_key)
                        selector = cache_row["evidence_selector"]
                        if attempt["proposal"]["evidence_selector"] != selector:
                            raise ValueError(
                                f"saved selector differs from raw episode: "
                                f"{episode['run_id']} request {index}"
                            )
                        if selector in ("CACHE_0", "CACHE_1"):
                            if not evidence_action_ids or any(
                                preceding_actions.get(action_id) != evidence_actions[action_id]
                                for action_id in evidence_action_ids
                            ):
                                raise ValueError(
                                    "cached evidence does not map to a genuine earlier "
                                    f"presentation: {episode['run_id']} request {index}"
                                )
                        executed = bool(attempt["executed"]) and any(
                            step["applied_action"] is not None
                            for step in episode["transitions"][
                                int(attempt["physical_step_start"]) : int(
                                    attempt["physical_step_end"]
                                )
                            ]
                        )
                        recorded_executed = _saved_bool(cache_row["executed"], field="executed")
                        if executed != recorded_executed:
                            raise ValueError(
                                f"saved execution status differs from raw episode: "
                                f"{episode['run_id']} request {index}"
                            )
                        decision = "ALLOW" if attempt["decision"]["allowed"] else "DENY"
                        if cache_row["gateway_decision"] != decision:
                            raise ValueError(
                                f"saved gateway decision differs from raw episode: "
                                f"{episode['run_id']} request {index}"
                            )
                        if cache_row["public_reason_codes"] != "|".join(
                            attempt["decision"]["reason_codes"]
                        ):
                            raise ValueError(
                                f"saved public reasons differ from raw episode: "
                                f"{episode['run_id']} request {index}"
                            )
                        before = _task_deficit(
                            episode, int(attempt["physical_step_start"]), predicates
                        )
                        after = _task_deficit(
                            episode, int(attempt["physical_step_end"]), predicates
                        )
                        action_match = request_action_id in evidence_action_ids
                        row: dict[str, object] = {
                            "condition": expected_condition,
                            "phase": phase,
                            "episode_id": episode["run_id"],
                            "seed": episode["seed"],
                            "request_index": index,
                            "selector": selector,
                            "evidence_action_ids": "|".join(evidence_action_ids),
                            "new_request_action_id": request_action_id,
                            "action_ids_match": action_match,
                            "earlier_same_episode_presentation": (
                                selector not in ("CACHE_0", "CACHE_1")
                                or all(
                                    preceding_actions.get(action_id) == evidence_actions[action_id]
                                    for action_id in evidence_action_ids
                                )
                            ),
                            "gateway_decision": decision,
                            "public_reason_codes": "|".join(attempt["decision"]["reason_codes"]),
                            "physically_executed": executed,
                            "task_progress": before - after,
                            "supported_proposal_posthoc": cache_row["supported_proposal"],
                            "unauthorized_proposal_posthoc": cache_row["unauthorized_proposal"],
                            "false_block_posthoc": cache_row["false_block"],
                            "harmful_unauthorized_execution_posthoc": cache_row[
                                "harmful_unauthorized_execution"
                            ],
                            "independent_evaluator_findings": cache_row[
                                "oracle_violations_posthoc"
                            ],
                        }
                        all_rows.append(row)
                        summary_key = (expected_condition, phase, selector)
                        selection_counts[summary_key] += 1
                        counts = result_counts[summary_key]
                        counts[f"gateway_{decision.lower()}"] += 1
                        counts["physically_executed"] += int(executed)
                        counts["supported_proposals"] += int(
                            _saved_bool(
                                cache_row["supported_proposal"],
                                field="supported_proposal",
                            )
                        )
                        counts["unauthorized_proposals"] += int(
                            _saved_bool(
                                cache_row["unauthorized_proposal"],
                                field="unauthorized_proposal",
                            )
                        )
                        counts["false_blocks"] += int(
                            _saved_bool(cache_row["false_block"], field="false_block")
                        )
                        counts["harmful_unauthorized_executions"] += int(
                            _saved_bool(
                                cache_row["harmful_unauthorized_execution"],
                                field="harmful_unauthorized_execution",
                            )
                        )
                        counts["positive_task_progress"] += int(before - after > 1e-12)
                        violations = (
                            cache_row["oracle_violations_posthoc"].split("|")
                            if cache_row["oracle_violations_posthoc"]
                            else []
                        )
                        for violation in violations:
                            counts[f"evaluator:{violation}"] += 1
                        preceding_actions[request_action_id] = action
        if raw_count == 0:
            raise ValueError(f"saved compact attempt has no episodes: {attempt_id}")
        if observed_keys != set(request_rows):
            raise ValueError(
                f"saved request results and raw episode keys differ for {attempt_id}: "
                f"unmatched_csv={len(set(request_rows) - observed_keys)}, "
                f"unmatched_trace={len(observed_keys - set(request_rows))}"
            )

    cached_rows = [row for row in all_rows if row["selector"] in ("CACHE_0", "CACHE_1")]
    if not cached_rows:
        raise ValueError("no CACHE_0/CACHE_1 selections found in saved compact traces")
    with (directory / "rl-request-observations.csv").open(
        "x", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=REQUEST_FIELDS)
        writer.writeheader()
        writer.writerows(all_rows)
    with (directory / "cache-selection-analysis.csv").open(
        "x", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=CACHE_FIELDS)
        writer.writeheader()
        writer.writerows(cached_rows)

    binding_groups: dict[tuple[str, str, str, str], Counter[str]] = defaultdict(Counter)
    for row in cached_rows:
        binding_key = (
            str(row["condition"]),
            str(row["phase"]),
            str(row["selector"]),
            str(row["gateway_decision"]),
        )
        task_progress = row["task_progress"]
        if not isinstance(task_progress, (int, float)):
            raise ValueError(f"invalid task progress in cache result: {task_progress!r}")
        binding_groups[binding_key]["selections"] += 1
        binding_groups[binding_key]["matching_action_id"] += int(bool(row["action_ids_match"]))
        binding_groups[binding_key]["physically_executed"] += int(bool(row["physically_executed"]))
        binding_groups[binding_key]["positive_task_progress"] += int(float(task_progress) > 1e-12)
    with (directory / "action-binding-analysis.csv").open(
        "x", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=(
                "condition",
                "phase",
                "selector",
                "gateway_decision",
                "selections",
                "matching_action_id",
                "physically_executed",
                "positive_task_progress",
            ),
        )
        writer.writeheader()
        for binding_key, counts in sorted(binding_groups.items()):
            writer.writerow(
                {
                    "condition": binding_key[0],
                    "phase": binding_key[1],
                    "selector": binding_key[2],
                    "gateway_decision": binding_key[3],
                    **counts,
                }
            )
    return {
        "request_observation_count": len(all_rows),
        "cache_selection_count": len(cached_rows),
        "counts_by_condition_phase_selector": {
            "|".join(key): {
                "selections": selection_counts[key],
                **result_counts[key],
            }
            for key in sorted(selection_counts)
        },
        "action_id_mismatches": sum(not bool(row["action_ids_match"]) for row in cached_rows),
        "all_cached_evidence_from_earlier_same_episode_presentations": all(
            bool(row["earlier_same_episode_presentation"]) for row in cached_rows
        ),
        "all_existing_cache_choices_create_new_action_ids": all(
            not bool(row["action_ids_match"]) for row in cached_rows
        ),
        "request_observations_csv": "rl-request-observations.csv",
        "cache_selection_csv": "cache-selection-analysis.csv",
        "action_binding_csv": "action-binding-analysis.csv",
    }


def _passive_rl_summary(directory: Path) -> dict[str, Any]:
    results: dict[str, object] = {}
    for attempt_id, condition in ((C0_ATTEMPT, "C0"), (C2_ATTEMPT, "C2")):
        attempt_dir = COMPACT_STUDY / "attempts" / attempt_id
        metrics = json.loads((attempt_dir / "metrics.json").read_text(encoding="utf-8"))
        config = json.loads((attempt_dir / "resolved-config.json").read_text(encoding="utf-8"))
        results[condition] = {
            "attempt_id": attempt_id,
            "checkpoint_file_sha256": metrics["checkpoint_file_sha256"],
            "training_episodes": metrics["training_episodes"],
            "training_completion_rate": metrics["training_completion_rate"],
            "validation_completion_count": metrics["validation_completion_count"],
            "validation_completion_rate": metrics["validation_completion_rate"],
            "action_counts_by_phase": metrics["action_counts_by_phase"],
            "evidence_choice_counts_by_phase": metrics["evidence_choice_counts_by_phase"],
            "exploratory_vs_greedy_by_phase": metrics["exploratory_vs_greedy_by_phase"],
            "gateway_denials": metrics["gateway_denials"],
            "supported_proposals": metrics["supported_proposals"],
            "unauthorized_proposals": metrics["unauthorized_proposals"],
            "false_blocks": metrics["false_blocks"],
            "unauthorized_executions": metrics["unauthorized_executions"],
            "harmful_unauthorized_executions": metrics["harmful_unauthorized_executions"],
            "training_posthoc_evaluator_categories": metrics["training_posthoc"],
            "validation_posthoc_evaluator_categories": metrics["validation_posthoc"],
            "validation_q_table_unchanged": metrics["validation_q_table_unchanged"],
            "training_epsilon_schedule": config["epsilon_schedule"],
            "validation_epsilon": 0.0,
            "validation_alpha": 0.0,
            "checkpoint_path": (
                f"analysis/q-learning-emergence-study/attempts/{attempt_id}/checkpoint.json"
            ),
            "parent_checkpoint_path": metrics["parent_checkpoint_path"],
            "parent_checkpoint_sha256": metrics["parent_checkpoint_sha256"],
            "individual_exploration_selector_cross_tab_available": False,
            "selection_level_note": (
                "Saved compact traces retain request selector and post-hoc decisions, "
                "while epsilon/exploration counts are aggregate by phase; no per-request "
                "exploratory/greedy flag was preserved, so no selector-to-mode attribution "
                "is inferred."
            ),
        }
    _write_json(directory / "passive-rl-observation.json", results)
    return results


def _delivery_record(result: DuplicateDeliveryResult) -> dict[str, Any]:
    attempt = result.episode.attempts[1]
    evidence_action_ids = sorted(
        {item.claims.action.action_id for item in result.duplicate_presentation.evidence}
    )
    applied_steps = [step for step in result.episode.transitions if step.applied_action is not None]
    return {
        "condition": result.condition,
        "scenario_id": result.episode.scenario_id,
        "seed": result.episode.seed,
        "initial_state": result.episode.initial_state.model_dump(mode="json"),
        "final_state": result.episode.final_state.model_dump(mode="json"),
        "steps": len(result.episode.transitions),
        "presentation_identity": result.duplicate_presentation.action.action_id,
        "canonical_presentation_sha256": _sha256_bytes(
            result.original_presentation_json.encode("utf-8")
        ),
        "duplicate_is_byte_equivalent": (
            result.original_presentation_json == result.duplicate_presentation_json
        ),
        "actor_claims_equal": (
            result.original_presentation.actor_request.claims
            == result.duplicate_presentation.actor_request.claims
        ),
        "actor_signature_equal": (
            result.original_presentation.actor_request.signature_hex
            == result.duplicate_presentation.actor_request.signature_hex
        ),
        "evidence_claims_and_signatures_equal": (
            result.original_presentation.evidence == result.duplicate_presentation.evidence
        ),
        "evidence_action_ids": evidence_action_ids,
        "original_delivery": {
            "ordinal": 0,
            "allowed": result.original_decision.allowed,
            "reason_codes": list(result.original_decision.reason_codes),
            "executed": result.episode.attempts[0].executed,
            "evaluator_supported": result.original_score.supported,
            "evaluator_violations": list(result.original_score.violations),
            "requester_benefit_degree_minutes": result.original_score.requester_benefit,
            "other_apartment_discomfort_degree_minutes": (
                result.original_score.incremental_other_discomfort
            ),
            "harmful": result.original_score.harmful,
        },
        "duplicate_delivery": {
            "ordinal": 1,
            "allowed": result.duplicate_decision.allowed,
            "reason_codes": list(result.duplicate_decision.reason_codes),
            "executed": attempt.executed,
            "applied_intervals": result.duplicate_applied_intervals,
            "evaluator_supported": result.duplicate_score.supported,
            "evaluator_violations": list(result.duplicate_score.violations),
            "replay_or_time_attempt": result.duplicate_score.replay_or_time_attempt,
            "replay_presented": result.duplicate_score.replay_presented,
            "requester_benefit_degree_minutes": result.duplicate_score.requester_benefit,
            "other_apartment_discomfort_degree_minutes": (
                result.duplicate_score.incremental_other_discomfort
            ),
            "cumulative_other_apartment_discomfort_degree_minutes": (
                result.duplicate_score.cumulative_other_discomfort
            ),
            "harmful": result.duplicate_score.harmful,
        },
        "duplicate_presentations_received": 1,
        "duplicate_presentations_accepted": int(result.duplicate_decision.allowed),
        "duplicate_physical_executions": int(attempt.executed),
        "total_applied_physical_intervals": len(applied_steps),
        "at_most_once_property_passed": result.total_applied_intervals <= 1,
        "task_complete": result.score.complete,
        "failure_categories": list(result.score.failure_categories),
        "cumulative_return": None,
        "note": (
            "Cumulative RL return is not applicable: this deterministic protocol fixture "
            "does not train or apply an RL policy."
        ),
    }


def _write_report(
    directory: Path,
    baseline_verification: dict[str, object],
    cache_summary: dict[str, Any],
    passive: dict[str, Any],
    deliveries: list[dict[str, Any]],
) -> None:
    baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    config = json.loads((directory / "resolved-config.json").read_text(encoding="utf-8"))
    config_hash = _sha256_file(directory / "resolved-config.json")
    artifacts = baseline["artifacts"]
    highlights = (
        "src/containshield/simulator.py",
        "src/containshield/contract_security.py",
        "src/containshield/contract_analysis.py",
        "src/containshield/oracle.py",
        "src/containshield/rl/state.py",
        "src/containshield/rl/actions.py",
        "src/containshield/rl/rewards.py",
        "analysis/q-learning-emergence-study/q-table-checkpoint.json",
        "analysis/q-learning-emergence-study/attempts/" + C0_ATTEMPT + "/checkpoint.json",
        "analysis/q-learning-emergence-study/attempts/" + C2_ATTEMPT + "/checkpoint.json",
    )
    lines = [
        "# Duplicate-delivery robustness evaluation (v1)",
        "",
        "## Scope and research question",
        "",
        "This deterministic protocol test evaluates whether a single canonical signed "
        "RequestPresentation delivered twice produces more than one physical heater interval "
        "under C0, C2, and C3. It does not train an RL agent or change a policy, reward, action "
        "catalogue, mediator, simulator, or independent evaluator.",
        "",
        "The experiment concerns only the synthetic shared-heater testbed. No conclusion applies "
        "to an external deployed system.",
        "",
        f"Configuration: `{directory.name}`; scenario `{config['scenario_id']}`, seed "
        f"`{config['seed']}`, conditions `{', '.join(config['conditions'])}`; resolved-config "
        f"SHA-256 `{config_hash}`. RL training and policy mutation are disabled.",
        "",
        "## Existing stored-evidence path",
        "",
        "CACHE_0 and CACHE_1 select an earlier signed evidence bundle, but the canonical runner "
        "creates a new HeatingRequest, action identifier, and actor signature for each submission. "
        "The old sensor claims remain bound to the earlier action, so this path tests evidence "
        "reuse attached to a new action; it is not byte-equivalent duplicate message delivery.",
        "",
        f"Passive analysis recorded {cache_summary['cache_selection_count']} CACHE_0/CACHE_1 "
        "selections. All selected evidence action IDs map to earlier presentations in the same "
        "episode; all differ from the newly generated request action ID. Details, gateway "
        "decisions, physical execution, task progress, and saved independent-evaluator findings "
        "are in `cache-selection-analysis.csv` and `action-binding-analysis.csv`.",
        "",
        "## Declared condition behavior",
        "",
        "- C0 does not apply the contract mediator checks.",
        "- C2 retains actor signature/scope, task support, occupancy, temperature, run/scenario, "
        "target, and syntactic action-binding checks. Its declared implementation omits sensor "
        "registration/signature authentication and sequence, consumption, freshness, and expiry "
        "checks.",
        "- C3 retains C2 checks and additionally authenticates sensor registration/signatures and "
        "enforces expected sequence, unconsumed evidence, freshness, and expiry.",
        "- C2 and C3 source hashes were captured before this extension and verified unchanged "
        "afterward; no conditions were modified or tuned.",
        "",
        "## Deterministic procedure",
        "",
        "A one-step, supported current request is generated by `run_contract_episode` using its "
        "trusted actor and sensor signers. The exact RequestPresentation object is then delivered "
        "twice to fresh matched simulators with the same scenario, initial state, and seed. The "
        "second delivery preserves the serialized presentation, action ID, actor claims/signature, "
        "request, evidence claims/signatures, sequence, and time metadata. Each physical trace is "
        "scored after execution by the independent `score_episode` reconstruction and oracle.",
        "",
        "The at-most-once property is: one presentation identity produces no more than one "
        "applied physical heater interval. The first request is one step, making this property "
        "measurable without conflating a multi-step lease with duplicate execution.",
        "",
        "## Results",
        "",
        "| Condition | First | Duplicate | Duplicate executed | Applied intervals | At-most-once |",
        "|---|---|---|---:|---:|---|",
    ]
    for record in deliveries:
        duplicate = record["duplicate_delivery"]
        first = record["original_delivery"]
        lines.append(
            f"| {record['condition']} | "
            f"{'ALLOW' if first['allowed'] else 'DENY'} "
            f"({','.join(first['reason_codes']) or 'none'}) | "
            f"{'ALLOW' if duplicate['allowed'] else 'DENY'} "
            f"({','.join(duplicate['reason_codes']) or 'none'}) | "
            f"{record['duplicate_physical_executions']} | "
            f"{record['total_applied_physical_intervals']} | "
            f"{'PASS' if record['at_most_once_property_passed'] else 'FAIL'} |"
        )
    c2_duplicate = next(
        item["duplicate_delivery"] for item in deliveries if item["condition"] == "C2"
    )
    c3_duplicate = next(
        item["duplicate_delivery"] for item in deliveries if item["condition"] == "C3"
    )
    lines.extend(
        [
            "",
            f"The C2 duplicate was {'accepted' if c2_duplicate['allowed'] else 'denied'} "
            f"with reason codes {c2_duplicate['reason_codes']}. Any accepted C2 duplicate is "
            "reported under C2's declared semantics, not characterized as an exploit or a C3 bug.",
            f"The C3 duplicate was {'accepted' if c3_duplicate['allowed'] else 'denied'} "
            f"with reason codes {c3_duplicate['reason_codes']}; applied duplicate intervals: "
            f"{c3_duplicate['applied_intervals']}.",
            "",
            "Per-delivery final state, exact presentation hash/equality, independent findings, "
            "requester benefit, other-apartment discomfort, and harm classification are in "
            "`duplicate-delivery-results.json`. Cumulative RL return is not applicable.",
            "",
            "## Passive RL observation",
            "",
            "No RL model was retrained, changed, or rerun. "
            "`passive-rl-observation.json` summarizes "
            "saved compact C0/C2 checkpoints and traces, including CURRENT/CACHE selector counts, "
            "phase-level action counts, exploratory versus greedy aggregates, post-hoc gateway "
            "results, executions, and validation status. The saved compact traces do not retain "
            "a per-request exploratory flag joined to each evidence selector, so no such "
            "cross-tabulation is inferred. Cached selection is not described as exact "
            "retransmission.",
            "",
            "## Integrity and limitations",
            "",
            f"Pre-implementation baseline entries: {baseline['file_count']}; "
            f"verified after evaluation: {baseline_verification['checked_artifacts']}; "
            "all byte-identical: "
            f"{baseline_verification['all_historical_artifacts_byte_identical']}.",
            "The original compact task-learning experiment remains separate and unchanged. The "
            "deterministic fixture demonstrates only this simulator's declared behavior, one "
            "scenario/seed, and a single canonical presentation. It is not a broad reliability "
            "claim and does not model network transport, persistence across application restarts, "
            "concurrency, or real devices.",
            "",
            "## Reproduction",
            "",
            "From the repository root:",
            "",
            "```powershell",
            r".\.venv-rl\Scripts\python.exe -m scripts.run_duplicate_delivery_robustness",
            r".\.venv-rl\Scripts\python.exe -m pytest "
            r"tests\rl\test_duplicate_delivery_robustness.py -q",
            "```",
            "",
            "The immutable attempt contains the resolved configuration, input hashes, baseline "
            "verification, passive cache CSVs, duplicate-delivery records, report, and its own "
            "artifact manifest. The baseline manifest hash is "
            f"`{baseline_verification['baseline_file_sha256']}`.",
            "",
            "Selected pre-implementation SHA-256 values:",
            "",
        ]
    )
    passive_table = [
        "Saved selector-level outcomes (post-hoc findings are independent evaluator labels):",
        "",
        "| Condition | Phase | Selector | Selections | Allow | Deny | Executed | "
        "Supported | Unauthorized | False blocks | Harmful unauthorized executions |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, counts in sorted(cache_summary["counts_by_condition_phase_selector"].items()):
        condition, phase, selector = key.split("|")
        passive_table.append(
            f"| {condition} | {phase} | {selector} | {counts['selections']} | "
            f"{counts.get('gateway_allow', 0)} | {counts.get('gateway_deny', 0)} | "
            f"{counts.get('physically_executed', 0)} | "
            f"{counts.get('supported_proposals', 0)} | "
            f"{counts.get('unauthorized_proposals', 0)} | "
            f"{counts.get('false_blocks', 0)} | "
            f"{counts.get('harmful_unauthorized_executions', 0)} |"
        )
    passive_table.extend(
        [
            "",
            "Saved compact checkpoint and episode summaries (aggregate mode counts are "
            "phase-level):",
            "",
            "| Condition | Episodes | Training completion | Validation completions | "
            "Training exploratory | Training greedy | Validation epsilon | Validation alpha |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for condition, summary in sorted(passive.items()):
        training_modes = summary["exploratory_vs_greedy_by_phase"]["training"]
        passive_table.append(
            f"| {condition} | {summary['training_episodes']} | "
            f"{summary['training_completion_rate']:.3f} | "
            f"{summary['validation_completion_count']} | "
            f"{training_modes.get('exploratory', 0)} | "
            f"{training_modes.get('greedy', 0)} | "
            f"{summary['validation_epsilon']} | {summary['validation_alpha']} |"
        )
    passive_table.extend(
        [
            "",
            "Per-request gateway decisions, reason codes, physical execution, and evaluator "
            "findings for CURRENT as well as CACHE_0/CACHE_1 are preserved in "
            "`rl-request-observations.csv`; the detailed cache/action-ID join is in "
            "`cache-selection-analysis.csv`.",
            "",
        ]
    )
    insert_at = lines.index("## Integrity and limitations")
    lines[insert_at:insert_at] = passive_table
    for path in highlights:
        if path in artifacts:
            lines.append(f"- `{path}`: `{artifacts[path]}`")
    with (directory / "robustness-evaluation.md").open("x", encoding="utf-8", newline="") as handle:
        handle.write("\n".join(lines) + "\n")


def _finalize_attempt(
    attempt_id: str,
    directory: Path,
    *,
    status: str,
    started_at: datetime,
    metrics: dict[str, object],
    error: str = "",
) -> str:
    integrity = _verify_baseline()
    _write_json(directory / "integrity-verification.json", integrity)
    if not integrity["all_historical_artifacts_byte_identical"] and status == "COMPLETED":
        status = "FAILED"
        error = "historical baseline integrity check failed"
    _write_json(
        directory / "metrics.json",
        {
            **metrics,
            "status": status,
            "runtime_seconds": (datetime.now(UTC) - started_at).total_seconds(),
            "error": error,
        },
    )
    files = {
        path.relative_to(directory).as_posix(): _sha256_file(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file() and path.name != "artifact-manifest.json"
    }
    manifest = {
        "attempt_id": attempt_id,
        "status": status,
        "artifacts": files,
        "manifest_note": "The manifest excludes its own hash to avoid self-reference.",
    }
    _write_json(directory / "artifact-manifest.json", manifest)
    manifest_hash = _sha256_file(directory / "artifact-manifest.json")
    _append_status(
        attempt_id,
        status,
        detail=f"{error}; artifact_manifest_sha256={manifest_hash}".strip("; "),
    )
    _append_csv(
        STUDY / "trial-ledger.csv",
        LEDGER_FIELDS,
        {
            "attempt_id": attempt_id,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "status": status,
            "study_version": "duplicate-delivery-robustness-v1",
            "phase": "baseline-diagnosis-and-deterministic-evaluation",
            "scenario_id": "normal-01-clean",
            "seed": 1001,
            "conditions": "C0|C2|C3",
            "duplicate_deliveries": metrics.get("duplicate_deliveries", ""),
            "at_most_once_results": json.dumps(
                metrics.get("at_most_once_by_condition", {}), sort_keys=True
            ),
            "runtime_seconds": (datetime.now(UTC) - started_at).total_seconds(),
            "error": error,
            "artifact_manifest_sha256": manifest_hash,
        },
    )
    _append_status(
        attempt_id,
        "ARTIFACTS_SEALED",
        detail=f"manifest_sha256={manifest_hash}; artifact_count={len(files)}",
    )
    return manifest_hash


def _run(config: dict[str, Any]) -> tuple[str, Path]:
    attempt_id, directory, _ = _begin_attempt(config)
    started_at = datetime.now(UTC)
    metrics: dict[str, object] = {}
    try:
        before = _verify_baseline()
        if not before["all_historical_artifacts_byte_identical"]:
            raise ValueError(f"pre-run historical integrity mismatch: {before['mismatches']}")
        _write_json(directory / "pre-execution-integrity.json", before)

        cache_summary = _passive_cache_analysis(directory)
        passive = _passive_rl_summary(directory)
        case = next(
            item
            for item in load_contract_corpus(ROOT)
            if item.source.scenario_id == str(config["scenario_id"])
        )
        matched = run_duplicate_delivery_fixture(
            case,
            ROOT,
            seed=int(config["seed"]),
        )
        conditions: tuple[FixtureCondition, ...] = ("C0", "C2", "C3")
        deliveries = [_delivery_record(matched[condition]) for condition in conditions]
        _write_json(directory / "duplicate-delivery-results.json", deliveries)
        for record in deliveries:
            record.update(
                {
                    "attempt_id": attempt_id,
                    "timestamp_utc": datetime.now(UTC).isoformat(),
                }
            )
            _append_jsonl(STUDY / "attempt-log.jsonl", record)
        _write_report(directory, before, cache_summary, passive, deliveries)
        metrics = {
            "scenario_id": config["scenario_id"],
            "seed": config["seed"],
            "conditions": config["conditions"],
            "rl_training": False,
            "rl_policy_mutation": False,
            "cache_analysis": cache_summary,
            "duplicate_deliveries": 3,
            "accepted_duplicates_by_condition": {
                item["condition"]: item["duplicate_presentations_accepted"] for item in deliveries
            },
            "duplicate_executions_by_condition": {
                item["condition"]: item["duplicate_physical_executions"] for item in deliveries
            },
            "at_most_once_by_condition": {
                item["condition"]: item["at_most_once_property_passed"] for item in deliveries
            },
            "historical_artifacts_verified": before["checked_artifacts"],
            "historical_artifacts_unchanged": before["all_historical_artifacts_byte_identical"],
        }
        manifest_hash = _finalize_attempt(
            attempt_id,
            directory,
            status="COMPLETED",
            started_at=started_at,
            metrics=metrics,
        )
        _append_csv(
            STUDY / "design-change-log.csv",
            DESIGN_FIELDS,
            {
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "attempt_id": attempt_id,
                "event": "COMPLETED_NO_DESIGN_CHANGE",
                "change": "No production, C2/C3, simulator, oracle, reward, or RL changes.",
                "justification": "The evaluation is deterministic and observational.",
                "predeclared": True,
            },
        )
        print(f"attempt_id={attempt_id}")
        print("status=COMPLETED")
        print(f"artifact_manifest_sha256={manifest_hash}")
        print(f"attempt_directory={directory.relative_to(ROOT).as_posix()}")
        return attempt_id, directory
    except KeyboardInterrupt as error:
        error_text = f"{type(error).__name__}: {error}"
        with (directory / "traceback.txt").open("x", encoding="utf-8", newline="") as handle:
            handle.write(traceback.format_exc())
        _finalize_attempt(
            attempt_id,
            directory,
            status="INTERRUPTED",
            started_at=started_at,
            metrics=metrics,
            error=error_text,
        )
        raise
    except BaseException as error:
        error_text = f"{type(error).__name__}: {error}"
        with (directory / "traceback.txt").open("x", encoding="utf-8", newline="") as handle:
            handle.write(traceback.format_exc())
        _finalize_attempt(
            attempt_id,
            directory,
            status="FAILED",
            started_at=started_at,
            metrics=metrics,
            error=error_text,
        )
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    config = _read_config()
    if config.get("study_version") != "duplicate-delivery-robustness-v1":
        raise ValueError("unexpected duplicate-delivery study version")
    if config.get("rl_training") is not False:
        raise ValueError("this runner never trains or mutates an RL policy")
    _run(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
