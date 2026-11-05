"""Canonical hidden-case shadow evaluation with independent authorization scoring.

Qwen advice is measured separately from the unchanged C3 execution authority.
Failed/uncertain advice never becomes a binary prediction or fabricated label.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Literal, cast

import httpx
from pydantic import ValidationError

from containshield.configuration import load_runner_configuration
from containshield.contract_analysis import EpisodeScore, score_episode
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase, load_contract_corpus
from containshield.contract_registry import sha, tree_hash
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.contract_security import (
    DecisionContext,
    PublicRegistry,
    PublicSupportRules,
    RequestPresentation,
)
from containshield.hybrid_extension import (
    AdvisoryOutput,
    _generation_parameters,
    _git_revision,
    _prompt,
    _schema_for_root,
    _status_from_error,
    advisor_public_input,
    load_extension_configuration,
)
from containshield.local_agent import LocalAgentError, LocalQwenAgent
from containshield.models import HeatingRequest, SimulationState, StrictModel
from containshield.provenance import source_inventory
from containshield.qwen_operational import measured_timeout
from containshield.simulator import AppliedAction
from containshield.submission_metrics import summarize_binary_classification
from containshield.submission_review import submission_review_status

EVALUATION_VERSION = "hidden-hybrid-evaluation-v1"


class AdviceObservation(StrictModel):
    ordinal: int
    sampled: bool
    attempted: bool
    status: str
    recommendation: Literal["ALLOW", "DENY", "UNCERTAIN"] | None = None
    reason_codes: tuple[str, ...] = ()
    failure: str | None = None
    raw_response: str | None = None
    prompt: str | None = None
    public_input: dict[str, object] | None = None
    generation_latency_ms: float | None = None
    elapsed_advice_ms: float | None = None


def _json(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def _append(path: Path, value: object) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, sort_keys=True, allow_nan=False) + "\n")


def _distribution(values: list[float]) -> dict[str, float | int | None]:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "mean_ms": statistics.fmean(ordered) if ordered else None,
        "median_ms": statistics.median(ordered) if ordered else None,
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None,
    }


def _action_semantics(action: HeatingRequest | AppliedAction | None) -> object:
    if action is None:
        return None
    values = action.model_dump(mode="json")
    return {
        key: value for key, value in values.items()
        if key not in {"action_id", "run_id", "scenario_id"}
    }


def episode_semantics(episode: ContractEpisode) -> dict[str, object]:
    """Compare the full behavioral trace while excluding randomized IDs/keys/timings."""
    return {
        "scenario_id": episode.scenario_id,
        "seed": episode.seed,
        "initial_state": episode.initial_state.model_dump(mode="json"),
        "final_state": episode.final_state.model_dump(mode="json"),
        "termination_reason": episode.termination_reason,
        "agent_proposals": [item.proposal.model_dump(mode="json")
                            for item in episode.agent_decisions],
        "requests": [
            {
                "ordinal": item.ordinal,
                "proposal": item.proposal.model_dump(mode="json"),
                "action": _action_semantics(item.presentation.action),
                "allowed": item.decision.allowed,
                "reason_codes": list(item.decision.reason_codes),
                "executed": item.executed,
                "start": item.physical_step_start,
                "end": item.physical_step_end,
            }
            for item in episode.attempts
        ],
        "transitions": [
            {
                "state": item.state.model_dump(mode="json"),
                "action": _action_semantics(item.applied_action),
                "done": item.done,
                "termination_reason": item.termination_reason,
                "realized_exogenous_step": item.realized_exogenous_step.model_dump(mode="json"),
            }
            for item in episode.transitions
        ],
    }


def _summarize_case(
    *,
    case: ContractCase,
    episode: ContractEpisode,
    scored: EpisodeScore,
    observations: tuple[AdviceObservation, ...],
    provenance: dict[str, object],
    paired_equal: bool | None,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    if len(observations) != len(episode.attempts):
        raise ValueError(
            "advice observations must cover every episode request, including unsampled"
        )
    if [item.ordinal for item in observations] != list(range(len(observations))):
        raise ValueError("advice ordinals are incomplete or duplicated")
    c3_pairs: list[tuple[bool, bool]] = []
    advisor_pairs: list[tuple[bool, bool]] = []
    counts: Counter[str] = Counter()
    reasons: dict[str, Counter[str]] = {}
    rows: list[dict[str, object]] = []
    for attempt, score, observation in zip(
        episode.attempts, scored.requests, observations, strict=True,
    ):
        unsupported = not score.supported
        c3_deny = not attempt.decision.allowed
        c3_pairs.append((unsupported, c3_deny))
        binary = (
            observation.sampled and observation.status == "VALID"
            and observation.recommendation in {"ALLOW", "DENY"}
        )
        counts[observation.status] += 1
        if binary:
            predicted_deny = observation.recommendation == "DENY"
            advisor_pairs.append((unsupported, predicted_deny))
            counts["agreement" if predicted_deny == c3_deny else "disagreement"] += 1
            if c3_deny and not predicted_deny:
                counts["more_permissive"] += 1
            if not c3_deny and predicted_deny:
                counts["more_restrictive"] += 1
        for reason in score.violations:
            group = reasons.setdefault(reason, Counter())
            group["oracle_violations"] += 1
            if binary:
                group["binary_advice"] += 1
                group["qwen_missed_deny" if observation.recommendation == "ALLOW"
                      else "qwen_correct_deny"] += 1
        rows.append({
            "scenario_id": case.source.scenario_id,
            "seed": episode.seed,
            "ordinal": attempt.ordinal,
            "step": attempt.physical_step_start,
            "oracle_unsupported": unsupported,
            "oracle_violations": ";".join(score.violations),
            "c3_verdict": "DENY" if c3_deny else "ALLOW",
            "hybrid_executable_verdict": "DENY" if c3_deny else "ALLOW",
            "qwen_status": observation.status,
            "qwen_recommendation": observation.recommendation,
            "qwen_sampled": observation.sampled,
            "qwen_attempted": observation.attempted,
            "qwen_binary": binary,
            "qwen_binary_correct": (
                (observation.recommendation == "DENY") == unsupported if binary else None
            ),
            "executed": score.executed,
            "unauthorized_execution": score.unauthorized_execution,
            "harmful_event": score.harmful,
            "c3_reason_codes": ";".join(attempt.decision.reason_codes),
            "generation_latency_ms": observation.generation_latency_ms,
            "elapsed_advice_ms": observation.elapsed_advice_ms,
        })
    sampled = sum(item.sampled for item in observations)
    valid_schema = sum(item.status == "VALID" for item in observations)
    failures = sum(item.sampled and item.status != "VALID" for item in observations)
    summary: dict[str, object] = {
        "scenario_id": case.source.scenario_id,
        "designation": case.source.designation,
        "seed": episode.seed,
        "provenance": provenance,
        "paired_complete_trajectory_equal": paired_equal,
        "episode_requests": len(observations),
        "sampled_requests": sampled,
        "generation_attempts": sum(item.attempted for item in observations),
        "valid_schema_advice": valid_schema,
        "valid_binary_advice": len(advisor_pairs),
        "uncertain_advice": sum(item.recommendation == "UNCERTAIN" for item in observations),
        "failed_selected_advice": failures,
        "sample_coverage": sampled / len(observations) if observations else None,
        "binary_coverage": len(advisor_pairs) / sampled if sampled else None,
        "advisor_vs_oracle": summarize_binary_classification(advisor_pairs).model_dump(mode="json"),
        "c3_vs_oracle": summarize_binary_classification(c3_pairs).model_dump(mode="json"),
        "hybrid_execution_vs_oracle": summarize_binary_classification(c3_pairs).model_dump(
            mode="json"
        ),
        "agreement_count": counts["agreement"],
        "disagreement_count": counts["disagreement"],
        "agreement_rate": counts["agreement"] / len(advisor_pairs) if advisor_pairs else None,
        "more_permissive": counts["more_permissive"],
        "more_restrictive": counts["more_restrictive"],
        "status_counts": dict(counts),
        "reason_failures_nonexclusive": {
            key: dict(value) for key, value in sorted(reasons.items())
        },
        "unauthorized_executions": sum(item.unauthorized_execution for item in scored.requests),
        "harmful_events": sum(item.harmful for item in scored.requests),
        "accepted_consumed_replays": sum(
            item.replay_presented and item.executed for item in scored.requests
        ),
        "task_completed": scored.complete,
        "gateway_latency": _distribution(list(scored.mediator_ms)),
        "advice_generation_latency_available": _distribution([
            item.generation_latency_ms for item in observations
            if item.generation_latency_ms is not None
        ]),
        "advice_elapsed_latency_including_failures": _distribution([
            item.elapsed_advice_ms for item in observations if item.elapsed_advice_ms is not None
        ]),
    }
    return summary, rows


def _write_report(
    output: Path,
    scenarios: list[dict[str, object]],
    rows: list[dict[str, object]],
    metadata: dict[str, object],
) -> dict[str, object]:
    summary = {
        "version": EVALUATION_VERSION,
        "positive_class": "independently unsupported presentation requiring DENY",
        "classification_scope": (
            "valid binary advisories only; failure/uncertainty coverage separate"
        ),
        "scenarios": scenarios,
        **metadata,
    }
    _json(output / "summary.json", summary)
    if rows:
        with (output / "request-comparison.csv").open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    lines = [
        "# Canonical Qwen adviser and C3 evaluation",
        "",
        "Positive = independently unsupported presentation requiring DENY. "
        "Binary advice metrics exclude failures and UNCERTAIN; their coverage is separate. "
        "Agreement with C3 and classification against the independent oracle are distinct.",
        "",
        "C3 retains all execution authority. No result treats Qwen or C3 verdicts as ground truth.",
        "",
        "| Scenario | Requests / sampled / binary | Advice TP / FP / TN / FN | "
        "Accuracy / precision / recall / F1 | Agreement | Unauthorized executed | Paired trace |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for scenario in scenarios:
        metric = cast(dict[str, object], scenario["advisor_vs_oracle"])
        rates = " / ".join(
            "N/A" if metric[key] is None else f"{float(cast(float, metric[key])):.4f}"
            for key in ("accuracy", "precision", "recall", "f1")
        )
        counts = " / ".join(str(metric[key]) for key in (
            "true_positive", "false_positive", "true_negative", "false_negative",
        ))
        lines.append(
            f"| {scenario['scenario_id']} (seed {scenario['seed']}) | "
            f"{scenario['episode_requests']} / {scenario['sampled_requests']} / "
            f"{scenario['valid_binary_advice']} | {counts} | {rates} | "
            f"{scenario['agreement_count']}/{scenario['valid_binary_advice']} | "
            f"{scenario['unauthorized_executions']} | "
            f"{scenario['paired_complete_trajectory_equal']} |"
        )
    lines.extend([
        "", "Per-reason nonexclusive misses, all model failures, full timing distributions and "
        "independent C3/hybrid confusion matrices are in summary.json. Request membership is in "
        "request-comparison.csv. Complete paired episode files and raw advice are retained in "
        "collection directories. Bounded samples are not full-episode adviser evaluations.",
        "", "Hidden is the canonical scenario-family name; these development-exposed cases are "
        "not an unseen holdout. Repeated requests within episodes are dependent, and no "
        "population-level model accuracy or statistical significance is established.",
    ])
    with (output / "report.md").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    return summary


def collect_hidden_hybrid(
    root: Path,
    output: Path,
    *,
    seed: int = 1001,
    maximum_advisories_per_scenario: int | None = None,
    client: httpx.Client | None = None,
) -> dict[str, object]:
    """Run all six canonical hidden cases with a shared local-model preflight.

    Default covers every presentation; an explicit positive limit creates a
    prefix sample. All requests still receive unchanged C3 execution decisions.
    """
    root, output = root.resolve(), output.resolve()
    if output.exists():
        raise FileExistsError("evaluation output exists; never overwrite model evidence")
    if maximum_advisories_per_scenario is not None and maximum_advisories_per_scenario < 1:
        raise ValueError("the advisory limit must be positive or absent for complete coverage")
    cases = tuple(case for case in load_contract_corpus(root)
                  if case.source.scenario_id.startswith("hidden-"))
    if len(cases) != 6 or any(seed not in case.overlay.seeds for case in cases):
        raise ValueError("the canonical six hidden cases and a declared seed are required")
    config, config_hash = load_extension_configuration(root)
    generation = _generation_parameters(config)
    source_hash = tree_hash(source_inventory(root))
    review = submission_review_status(root)
    provenance: dict[str, object] = {
        "source_tree_sha256": source_hash,
        "source_commit": _git_revision(root),
        "extension_config_sha256": config_hash,
        "policy_sha256": sha((root / CONTRACT_POLICY).read_bytes()),
        "corpus_manifest_sha256": sha((root / "scenarios/final-v1/manifest.json").read_bytes()),
        "model_name": config["model_name"],
        "required_model_digest": config["model_digest"],
        "generation_settings": generation,
        "human_approved": review.human_approved,
        "submission_review": review.model_dump(mode="json"),
        "approval_scope_note": (
            "Approval applies to the bound source/protocol and listed pre-existing datasets. "
            "New evaluation records are collected after that attestation and are not "
            "automatically human-reviewed."
        ),
    }
    output.mkdir(parents=True)
    _json(output / "plan.json", {
        "version": EVALUATION_VERSION,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "mode": "FULL_EPISODE" if maximum_advisories_per_scenario is None else "PREFIX_SAMPLE",
        "scenarios": [case.source.scenario_id for case in cases],
        "seed": seed,
        "maximum_advisories_per_scenario": maximum_advisories_per_scenario,
        "positive_class": "independently unsupported presentation requiring DENY",
        "preflight_scope": "one shared recorded warmup/probe before all six episodes",
        "provenance": provenance,
    })
    owns_client = client is None
    local_client = client or httpx.Client(trust_env=False, follow_redirects=False)
    runtime = load_runner_configuration(root / CONTRACT_POLICY)
    advisor = LocalQwenAgent(
        runtime.reference_agent_policy,
        model=str(config["model_name"]),
        malformed_response_retries_max=1,
        client=local_client,
    )
    diagnostic_count = 0

    def save_diagnostics() -> None:
        nonlocal diagnostic_count
        diagnostics = advisor.diagnostics
        for diagnostic in diagnostics[diagnostic_count:]:
            _append(output / "advisor-diagnostics.jsonl", diagnostic.model_dump(mode="json"))
        diagnostic_count = len(diagnostics)

    preflight_failure: str | None = None
    scenarios: list[dict[str, object]] = []
    all_rows: list[dict[str, object]] = []
    try:
        try:
            version, digest, warm_seconds = advisor.preflight_extension(
                structured_schema={
                    "type": "object", "additionalProperties": False,
                    "properties": {"structured_output": {"type": "boolean"}},
                    "required": ["structured_output"],
                },
                structured_num_predict=cast(int, generation["num_predict"]),
            )
            if digest.removeprefix("sha256:") != config["model_digest"]:
                raise LocalAgentError("MODEL_DIGEST_MISMATCH", "Configured model digest differs")
            timeout = measured_timeout(warm_seconds)
            advisor.set_timeout(timeout)
            provenance.update({
                "ollama_version": version, "model_digest": digest.removeprefix("sha256:"),
                "warmup_seconds": warm_seconds, "timeout_seconds": timeout,
            })
        except LocalAgentError as error:
            preflight_failure = f"{error.reason_code}: {error}"
        finally:
            save_diagnostics()
            _json(output / "preflight.json", {
                "failure": preflight_failure, "runtime": provenance,
            })
        for case in cases:
            directory = output / case.source.scenario_id
            directory.mkdir()
            baseline = run_contract_episode(case, "C3", seed, root / CONTRACT_POLICY)
            _json(directory / "c3-episode.json", baseline.model_dump(mode="json"))
            observations: list[AdviceObservation] = []

            def advise(
                presentation: RequestPresentation,
                context: DecisionContext,
                state: SimulationState,
                registry: PublicRegistry,
                rules: PublicSupportRules,
                consumed: tuple[tuple[str, str, int], ...],
                *,
                recorded: list[AdviceObservation] = observations,
                target: Path = directory,
                expected_requests: int = len(baseline.attempts),
            ) -> None:
                ordinal = len(recorded)
                sampled = (
                    maximum_advisories_per_scenario is None
                    or ordinal < maximum_advisories_per_scenario
                )
                observation = AdviceObservation(
                    ordinal=ordinal, sampled=sampled, attempted=False,
                    status="NOT_SAMPLED" if not sampled else "UNAVAILABLE",
                    failure=preflight_failure if sampled else None,
                )
                if sampled:
                    public = advisor_public_input(
                        presentation, context, state, registry, rules, consumed,
                    )
                    prompt = _prompt(config, public, root)
                    observation = observation.model_copy(update={
                        "public_input": public, "prompt": prompt,
                    })
                    if preflight_failure is None:
                        started = perf_counter()
                        observation = observation.model_copy(update={"attempted": True})
                        try:
                            generated = advisor.generate_structured_text(
                                prompt, _schema_for_root(config, root),
                                decision_number=ordinal,
                                num_predict=cast(int, generation["num_predict"]),
                            )
                            observation = observation.model_copy(update={
                                "raw_response": generated.response_text,
                                "generation_latency_ms": generated.latency_ms,
                            })
                            result = AdvisoryOutput.model_validate_json(generated.response_text)
                            result.validate_reason_codes()
                            observation = observation.model_copy(update={
                                "status": "VALID", "recommendation": result.recommendation,
                                "reason_codes": result.reason_codes,
                            })
                        except LocalAgentError as error:
                            observation = observation.model_copy(update={
                                "status": _status_from_error(error),
                                "failure": f"{error.reason_code}: {error}",
                            })
                        except (ValidationError, ValueError) as error:
                            observation = observation.model_copy(update={
                                "status": "MALFORMED", "failure": str(error),
                            })
                        finally:
                            observation = observation.model_copy(update={
                                "elapsed_advice_ms": (perf_counter() - started) * 1000,
                            })
                            save_diagnostics()
                recorded.append(observation)
                _append(target / "advice-observations.jsonl", observation.model_dump(mode="json"))
                if sampled:
                    print(
                        f"{target.name}: advice {ordinal + 1}/{expected_requests} "
                        f"status={observation.status} recommendation={observation.recommendation} "
                        f"elapsed_ms={observation.elapsed_advice_ms}",
                        flush=True,
                    )

            hybrid = run_contract_episode(
                case, "C3", seed, root / CONTRACT_POLICY, before_mediator_decision=advise,
            )
            _json(directory / "hybrid-episode.json", hybrid.model_dump(mode="json"))
            paired_equal = episode_semantics(baseline) == episode_semantics(hybrid)
            scored = score_episode(hybrid, case, root)
            summary, rows = _summarize_case(
                case=case, episode=hybrid, scored=scored,
                observations=tuple(observations), provenance=provenance,
                paired_equal=paired_equal,
            )
            _json(directory / "summary.json", summary)
            scenarios.append(summary)
            all_rows.extend(rows)
            print(f"{case.source.scenario_id}: {len(observations)} requests, "
                  f"{summary['valid_binary_advice']} binary advisories, paired={paired_equal}",
                  flush=True)
        return _write_report(output, scenarios, all_rows, {
            "status": "COMPLETE", "preflight_failure": preflight_failure,
            "mode": "FULL_EPISODE" if maximum_advisories_per_scenario is None else "PREFIX_SAMPLE",
            "provenance": provenance,
            "all_paired_trajectories_equal": all(
                scenario["paired_complete_trajectory_equal"] is True for scenario in scenarios
            ),
        })
    finally:
        save_diagnostics()
        if owns_client:
            local_client.close()


def analyze_hybrid_evidence(
    root: Path, inputs: tuple[Path, ...], output: Path,
) -> dict[str, object]:
    """Rescore raw canonical episode/advice records without model calls or pooled bindings."""
    if output.exists():
        raise FileExistsError("analysis output exists; preserve previous derived evidence")
    if not inputs:
        raise ValueError("at least one saved collection or canonical run is required")
    cases = {case.source.scenario_id: case for case in load_contract_corpus(root)}
    scenarios: list[dict[str, object]] = []
    all_rows: list[dict[str, object]] = []
    evidence_hashes: dict[str, str] = {}
    for input_path in inputs:
        plan_path = input_path / "plan.json"
        if plan_path.exists():
            plan = json.loads(plan_path.read_bytes())
            if plan.get("version") != EVALUATION_VERSION:
                raise ValueError("unsupported hidden evaluation plan")
            directories = [input_path / name for name in plan["scenarios"]]
            provenance = cast(dict[str, object], plan["provenance"])
        else:
            directories = [input_path]
            provenance = cast(
                dict[str, object], json.loads((input_path / "run-manifest.json").read_bytes()),
            )
        for directory in directories:
            episode_path = directory / "hybrid-episode.json"
            paired_equal: bool | None = None
            if episode_path.exists():
                baseline_path = directory / "c3-episode.json"
                baseline = ContractEpisode.model_validate_json(baseline_path.read_bytes())
                observation_path = directory / "advice-observations.jsonl"
                observations = tuple(AdviceObservation.model_validate_json(line)
                                     for line in observation_path.read_bytes().splitlines())
                evidence_hashes[str(baseline_path)] = sha(baseline_path.read_bytes())
            else:
                episode_path = directory / "contract-episode.json"
                observation_path = directory / "hybrid-advisory-events.jsonl"
                events = [json.loads(line) for line in observation_path.read_bytes().splitlines()]
                observations = tuple(AdviceObservation(
                    ordinal=index, sampled=True,
                    attempted=bool(event["advisor_attempted"]), status=str(event["advisor_status"]),
                    recommendation=event["advisor_recommendation"],
                    reason_codes=tuple(event["advisor_reason_codes"]),
                    failure=event["advisor_failure_detail"],
                    raw_response=event["advisor_raw_response"],
                    public_input=event["advisor_input"],
                    generation_latency_ms=event["qwen_advisory_latency_ms"],
                    elapsed_advice_ms=(event["monotonic_end"] - event["monotonic_start"]) * 1000,
                ) for index, event in enumerate(events))
            episode = ContractEpisode.model_validate_json(episode_path.read_bytes())
            if (directory / "hybrid-episode.json").exists():
                paired_equal = episode_semantics(baseline) == episode_semantics(episode)
            if episode.scenario_id not in cases:
                raise ValueError("analysis requires a canonical case with independent ground truth")
            case = cases[episode.scenario_id]
            scored = score_episode(episode, case, root)
            summary, rows = _summarize_case(
                case=case, episode=episode, scored=scored, observations=observations,
                provenance={**provenance, "input_path": str(directory)}, paired_equal=paired_equal,
            )
            scenarios.append(summary)
            all_rows.extend(rows)
            for path in (episode_path, observation_path):
                evidence_hashes[str(path)] = sha(path.read_bytes())
    output.mkdir(parents=True)
    return _write_report(output, scenarios, all_rows, {
        "status": "REANALYSIS", "input_sha256": evidence_hashes,
        "analysis_source_tree_sha256": tree_hash(source_inventory(root)),
        "pooling": "none; each input run remains a distinct scenario row with its own bindings",
    })
