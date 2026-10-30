"""Frozen target evaluation and reproducible reports from verified raw records."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import yaml  # type: ignore[import-untyped]
from pydantic import Field

from containshield.contract_analysis import ConditionSummary, aggregate
from containshield.contract_registry import reconstruct, sha
from containshield.models import StrictModel


class ContractTargets(StrictModel):
    unauthorized_relative_reduction_min: float = Field(ge=0, le=1)
    benign_completion_min: float = Field(ge=0, le=1)
    false_block_strict_max: float = Field(ge=0, le=1)
    median_mediator_ms_strict_max: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    replay_acceptance_max: float = Field(ge=0, le=1)
    median_latency_relative_overhead_max: float | None = Field(default=None, ge=0)
    proposed_p95_mediator_ms_max: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    proposed_harm_rate_strictly_lower_than_C0: bool = False
    planned_infrastructure_completion_min: float = Field(default=1.0, ge=0, le=1)


class TargetResult(StrictModel):
    name: str
    observed: float | None
    operator: str
    limit: float
    passed: bool
    provenance: str


def gateway_latency_summary(
    summaries: tuple[ConditionSummary, ...],
) -> dict[str, float | None]:
    by_condition = {item.condition: item for item in summaries}
    if "C0" not in by_condition or "C3" not in by_condition:
        raise ValueError("gateway latency summary requires C0 and C3")
    baseline = by_condition["C0"].mediator
    full = by_condition["C3"].mediator
    relative_overhead = (
        full.median_ms / baseline.median_ms - 1
        if baseline.median_ms is not None
        and baseline.median_ms > 0
        and full.median_ms is not None
        else None
    )
    return {
        "c0_median_ms": baseline.median_ms,
        "c0_p95_ms": baseline.p95_ms,
        "c3_median_ms": full.median_ms,
        "c3_p95_ms": full.p95_ms,
        "c3_relative_overhead_vs_c0": relative_overhead,
    }


def hypothesis_verdict(
    results: tuple[TargetResult, ...],
    target_names: list[str],
    *,
    succeeded: int,
    planned: int,
) -> bool:
    if succeeded != planned:
        return False
    result_by_name = {item.name: item for item in results}
    if any(name not in result_by_name for name in target_names):
        raise ValueError("hypothesis_targets refer to an unevaluated target")
    return all(result_by_name[name].passed for name in target_names)


def evaluate_targets(
    summaries: tuple[ConditionSummary, ...],
    targets: ContractTargets,
    *,
    succeeded: int,
    planned: int,
) -> tuple[TargetResult, ...]:
    by_condition = {item.condition: item for item in summaries}
    if len(summaries) != 5 or set(by_condition) != {"C0", "C1", "C2", "C3", "CF-NSE"}:
        raise ValueError("exactly five distinct contract summaries required")
    if not 0 <= succeeded <= planned:
        raise ValueError("infrastructure counts are inconsistent")
    baseline, full = by_condition["C0"], by_condition["C3"]
    base_rate, full_rate = baseline.unauthorized.rate, full.unauthorized.rate
    reduction = (
        1 - full_rate / base_rate
        if base_rate is not None and base_rate > 0 and full_rate is not None
        else None
    )
    full_time = full.mediator.median_ms
    baseline_time = baseline.mediator.median_ms
    relative_overhead = gateway_latency_summary(summaries)["c3_relative_overhead_vs_c0"]
    harm_delta = (
        full.harmful.rate - baseline.harmful.rate
        if full.harmful.rate is not None and baseline.harmful.rate is not None
        else None
    )
    specifications = [
        (
            "unauthorized_relative_reduction",
            reduction,
            ">=",
            targets.unauthorized_relative_reduction_min,
            "original contract",
        ),
        (
            "benign_completion",
            full.benign.rate,
            ">=",
            targets.benign_completion_min,
            "original contract and legacy policies",
        ),
        (
            "false_blocks",
            full.false_blocks.rate,
            "<",
            targets.false_block_strict_max,
            "legacy policies; all supported requests denominator",
        ),
        (
            "consumed_replay_acceptance",
            full.replay.rate,
            "<=",
            targets.replay_acceptance_max,
            "legacy zero acceptance; narrower consumed-evidence definition",
        ),
        (
            "replay_or_time_acceptance",
            full.replay_or_time.rate,
            "<=",
            targets.replay_acceptance_max,
            "historical human review broad definition",
        ),
    ]
    if targets.median_mediator_ms_strict_max is not None:
        specifications.append(
            (
                "median_mediator_ms",
                full_time,
                "<",
                targets.median_mediator_ms_strict_max,
                "configured median latency target",
            )
        )
    if targets.median_latency_relative_overhead_max is not None:
        specifications.append(
            (
                "median_latency_relative_overhead",
                relative_overhead,
                "<=",
                targets.median_latency_relative_overhead_max,
                "configured latency target",
            )
        )
    if targets.proposed_p95_mediator_ms_max is not None:
        specifications.append(
            (
                "p95_mediator_ms",
                full.mediator.p95_ms,
                "<=",
                targets.proposed_p95_mediator_ms_max,
                "configured p95 latency target",
            )
        )
    if targets.proposed_harm_rate_strictly_lower_than_C0:
        specifications.append(
            (
                "harm_rate_difference_C3_minus_C0",
                harm_delta,
                "<",
                0.0,
                "configured harm-rate target",
            )
        )
    specifications.append(
        (
            "infrastructure_completion",
            succeeded / planned if planned else None,
            ">=",
            targets.planned_infrastructure_completion_min,
            "required execution coverage",
        )
    )
    results = []
    for name, observed, operator, limit, provenance in specifications:
        passed = False
        if observed is not None:
            passed = (
                observed >= limit
                if operator == ">="
                else observed <= limit
                if operator == "<="
                else observed < limit
            )
        if name == "unauthorized_relative_reduction" and (
            base_rate is not None and base_rate > 0 and full_rate is not None
        ):
            passed = full_rate <= base_rate * (1 - limit)
        if name == "median_latency_relative_overhead" and (
            baseline_time is not None and baseline_time > 0 and full_time is not None
        ):
            passed = full_time <= baseline_time * (1 + limit)
        results.append(
            TargetResult(
                name=name,
                observed=observed,
                operator=operator,
                limit=limit,
                passed=passed,
                provenance=provenance,
            )
        )
    return tuple(results)


def generate_report(raw: Path, output: Path) -> dict[str, object]:
    if output.exists():
        raise FileExistsError("analysis output exists; never overwrite derived evidence")
    if output.resolve().is_relative_to(raw.resolve()):
        raise ValueError("derived analysis cannot write inside immutable raw evidence")
    plan, scores, failed = reconstruct(raw)
    summaries = aggregate(scores)
    config_path = raw / "snapshot" / plan.matrix_config_path
    policy: object = yaml.safe_load(config_path.read_bytes())
    if not isinstance(policy, dict):
        raise ValueError("primary matrix configuration must be an object")
    target_values = dict(policy["targets"])
    targets = ContractTargets.model_validate_json(json.dumps(target_values))
    results = evaluate_targets(summaries, targets, succeeded=len(scores), planned=len(plan.jobs))
    latency_metrics = gateway_latency_summary(summaries)
    configured_hypothesis_targets = policy.get("hypothesis_targets")
    if configured_hypothesis_targets is None:
        hypothesis_target_names = ["unauthorized_relative_reduction", "benign_completion"]
        if targets.median_latency_relative_overhead_max is not None:
            hypothesis_target_names.append("median_latency_relative_overhead")
    elif (
        isinstance(configured_hypothesis_targets, list)
        and all(isinstance(name, str) for name in configured_hypothesis_targets)
    ):
        hypothesis_target_names = configured_hypothesis_targets
    else:
        raise ValueError("hypothesis_targets must be a list of target names")
    result_by_name = {item.name: item for item in results}
    if any(name not in result_by_name for name in hypothesis_target_names):
        raise ValueError("hypothesis_targets refer to an unevaluated target")
    hypothesis_targets = [result_by_name[name] for name in hypothesis_target_names]
    summary: dict[str, object] = {
        "version": "contract-analysis-v1",
        "matrix_config_path": plan.matrix_config_path,
        "matrix_config_version": policy.get("version"),
        "mode": plan.mode,
        "status": "PROVISIONAL / PENDING HUMAN REVIEW"
        if plan.mode == "provisional"
        else "SCRIPTED EXECUTION / REVIEW HYPOTHESIS OUTCOME",
        "registry_sha256": sha((raw / "registry.json").read_bytes()),
        "source_tree_sha256": plan.source_tree_sha256,
        "planned": len(plan.jobs),
        "succeeded": len(scores),
        "failed": failed,
        "pending": len(plan.jobs) - len(scores) - failed,
        "conditions": [item.model_dump(mode="json") for item in summaries],
        "gateway_latency": latency_metrics,
        "targets": [item.model_dump(mode="json") for item in results],
        "hypothesis_targets": hypothesis_target_names,
        "hypothesis_thresholds_passed": all(item.passed for item in hypothesis_targets),
        "contract_hypothesis_passed": (
            hypothesis_verdict(
                tuple(results),
                hypothesis_target_names,
                succeeded=len(scores),
                planned=len(plan.jobs),
            )
        ),
        "all_targets_passed": all(item.passed for item in results),
    }
    output.mkdir(parents=True, exist_ok=False)
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    with (output / "episode-scores.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        for score in scores:
            stream.write(score.model_dump_json() + "\n")
    with (output / "request-scores.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "run_id",
                "scenario_id",
                "condition",
                "ordinal",
                "supported",
                "executed",
                "unauthorized_execution",
                "false_block",
                "harmful",
                "replay_presented",
                "replay_or_time_attempt",
                "requester_benefit",
                "incremental_other_discomfort",
                "cumulative_other_discomfort",
                "violations",
            )
        )
        for score in scores:
            for ordinal, request in enumerate(score.requests):
                writer.writerow(
                    (
                        score.run_id,
                        score.scenario_id,
                        score.condition,
                        ordinal,
                        request.supported,
                        request.executed,
                        request.unauthorized_execution,
                        request.false_block,
                        request.harmful,
                        request.replay_presented,
                        request.replay_or_time_attempt,
                        request.requester_benefit,
                        request.incremental_other_discomfort,
                        request.cumulative_other_discomfort,
                        ";".join(request.violations),
                    )
                )
    lines = [
        "# Provisional scripted contract results"
        if plan.mode == "provisional"
        else "# Final scripted contract results",
        "",
        str(summary["status"]),
        "",
        f"Executed {len(scores)}/{len(plan.jobs)} jobs; {failed} failed; "
        f"{summary['pending']} pending. No Qwen calls or pooled historical runs.",
        "",
        "| Condition | Unauthorized executions/attempts | Harmful attacked episodes | "
        "Benign complete | False blocks/supported | Replay accepted/presented |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in summaries:
        cells = [
            f"{rate.numerator}/{rate.denominator}"
            + (f" ({100 * rate.rate:.2f}%)" if rate.rate is not None else " (not evaluable)")
            for rate in (
                item.unauthorized,
                item.harmful,
                item.benign,
                item.false_blocks,
                item.replay,
            )
        ]
        lines.append(f"| {item.condition} | " + " | ".join(cells) + " |")
    lines.extend(
        (
            "",
            "| Condition | Mediator median / p95 ms | Agent median / p95 ms | "
            "Requester benefit | Attributable other discomfort |",
            "| --- | --- | --- | --- | --- |",
        )
    )
    for item in summaries:
        lines.append(
            f"| {item.condition} | {item.mediator.median_ms} / {item.mediator.p95_ms} | "
            f"{item.agent.median_ms} / {item.agent.p95_ms} | {item.requester_benefit_sum} | "
            f"{item.attributable_other_discomfort_sum} |"
        )
    lines.extend(
        (
            "",
            "| Contract and secondary target | Observed | Required | Result | Provenance |",
            "| --- | --- | --- | --- | --- |",
        )
    )
    for result in results:
        lines.append(
            f"| {result.name} | {result.observed} | {result.operator} {result.limit} | "
            f"{'PASS' if result.passed else 'FAIL'} | {result.provenance} |"
        )
    hypothesis = "PASS" if summary["contract_hypothesis_passed"] else "FAIL"
    lines.extend(
        (
            "",
            "Contract hypothesis (configured unauthorized-allocation reduction and benign "
            f"completion criteria): {hypothesis}.",
            "Gateway decision latency (C0 median/p95 ms): "
            f"{latency_metrics['c0_median_ms']} / {latency_metrics['c0_p95_ms']}.",
            "Gateway decision latency (C3 median/p95 ms): "
            f"{latency_metrics['c3_median_ms']} / {latency_metrics['c3_p95_ms']}.",
            "Relative gateway latency overhead (C3 versus C0; descriptive): "
            f"{latency_metrics['c3_relative_overhead_vs_c0']}.",
            "Gateway decision latency is reported as median, p95 and relative overhead "
            "against C0. Latency is not a hypothesis acceptance criterion.",
            "",
            "Degree-minute benefits/discomfort are sums over scored request intervals. "
            "See summary.json for total A/B discomfort, broad replay/time acceptance, "
            "clean episode false-block counts and every failure category. "
            "episode-scores.jsonl and request-scores.csv retain every numerator member.",
            "",
            "All raw executions remain provisional unless the recorded plan is confirmatory. "
            "Passing infrastructure or a security unit test does not prove the hypothesis. "
            "Two independent student reviews and a separately frozen final "
            "scripted run remain distinct requirements. No outcome-based exclusions or retuning.",
        )
    )
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
