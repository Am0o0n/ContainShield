"""Preserved contract target boundaries and raw-backed report reconciliation."""

import csv
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

import containshield.contract_registry as registry
from containshield.contract_analysis import ConditionSummary, aggregate
from containshield.contract_metrics import CountRate, LatencySummary
from containshield.contract_report import (
    ContractTargets,
    evaluate_targets,
    gateway_latency_summary,
    generate_report,
    hypothesis_verdict,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def targets() -> ContractTargets:
    return ContractTargets(
        unauthorized_relative_reduction_min=0.60,
        benign_completion_min=0.75,
        false_block_strict_max=0.15,
        median_mediator_ms_strict_max=500.0,
        replay_acceptance_max=0.0,
        proposed_p95_mediator_ms_max=50.0,
        proposed_harm_rate_strictly_lower_than_C0=True,
        planned_infrastructure_completion_min=1.0,
    )


@pytest.fixture
def summaries() -> tuple[ConditionSummary, ...]:
    results = []
    for item in aggregate(()):
        changes: dict[str, object] = {}
        if item.condition == "C0":
            changes = {
                "unauthorized": CountRate(numerator=10, denominator=10),
                "harmful": CountRate(numerator=1, denominator=5),
                "mediator": LatencySummary(count=20, median_ms=10.0, p95_ms=20.0),
            }
        elif item.condition == "C3":
            changes = {
                "unauthorized": CountRate(numerator=4, denominator=10),
                "harmful": CountRate(numerator=0, denominator=5),
                "benign": CountRate(numerator=3, denominator=4),
                "false_blocks": CountRate(numerator=14, denominator=100),
                "replay": CountRate(numerator=0, denominator=3),
                "replay_or_time": CountRate(numerator=0, denominator=5),
                "mediator": LatencySummary(count=20, median_ms=13.0, p95_ms=50.0),
            }
        results.append(item.model_copy(update=changes))
    return tuple(results)


def replace_summary(
    summaries: tuple[ConditionSummary, ...],
    condition: str,
    **changes: object,
) -> tuple[ConditionSummary, ...]:
    return tuple(
        item.model_copy(update=changes) if item.condition == condition else item
        for item in summaries
    )


def test_fixed_hypothesis_boundaries_pass_and_latency_is_not_a_target(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
) -> None:
    results = {
        item.name: item for item in evaluate_targets(summaries, targets, succeeded=930, planned=930)
    }
    assert all(item.passed for item in results.values())
    assert results["unauthorized_relative_reduction"].observed == 0.60
    assert results["benign_completion"].observed == 0.75
    assert "median_latency_relative_overhead" not in results
    assert results["infrastructure_completion"].observed == 1.0


def test_configured_v1_latency_limit_is_evaluated(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
) -> None:
    capped = targets.model_copy(update={"median_latency_relative_overhead_max": 0.30})
    results = {
        item.name: item for item in evaluate_targets(summaries, capped, succeeded=930, planned=930)
    }
    assert results["median_latency_relative_overhead"].observed == 0.30000000000000004
    assert results["median_latency_relative_overhead"].passed

    over = replace_summary(
        summaries,
        "C3",
        mediator=LatencySummary(count=20, median_ms=13.000000001, p95_ms=50.0),
    )
    over_results = {
        item.name: item for item in evaluate_targets(over, capped, succeeded=930, planned=930)
    }
    assert not over_results["median_latency_relative_overhead"].passed


def test_v2_latency_is_reported_but_cannot_change_hypothesis_verdict(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
) -> None:
    v2_targets = targets.model_copy(
        update={
            "median_mediator_ms_strict_max": None,
            "median_latency_relative_overhead_max": None,
            "proposed_p95_mediator_ms_max": None,
        }
    )
    names = ["unauthorized_relative_reduction", "benign_completion"]
    original_results = evaluate_targets(
        summaries, v2_targets, succeeded=930, planned=930
    )
    altered_summaries = replace_summary(
        summaries,
        "C0",
        mediator=LatencySummary(count=20, median_ms=0.01, p95_ms=0.02),
    )
    altered_summaries = replace_summary(
        altered_summaries,
        "C3",
        mediator=LatencySummary(count=20, median_ms=1_000_000.0, p95_ms=2_000_000.0),
    )
    altered_results = evaluate_targets(
        altered_summaries, v2_targets, succeeded=930, planned=930
    )
    original_verdict = hypothesis_verdict(
        original_results, names, succeeded=930, planned=930
    )
    altered_verdict = hypothesis_verdict(
        altered_results, names, succeeded=930, planned=930
    )
    assert original_verdict is altered_verdict
    assert "median_latency_relative_overhead" not in {
        item.name for item in original_results
    }

    latency = gateway_latency_summary(altered_summaries)
    assert latency == {
        "c0_median_ms": 0.01,
        "c0_p95_ms": 0.02,
        "c3_median_ms": 1_000_000.0,
        "c3_p95_ms": 2_000_000.0,
        "c3_relative_overhead_vs_c0": 99_999_999.0,
    }


@pytest.mark.parametrize(
    "fault,target",
    [
        ("insufficient-reduction", "unauthorized_relative_reduction"),
        ("incomplete-benign", "benign_completion"),
        ("exact-fifteen-falseblock", "false_blocks"),
        ("exact-fivehundred-ms", "median_mediator_ms"),
        ("p95-over", "p95_mediator_ms"),
        ("replay-accepted", "consumed_replay_acceptance"),
        ("harm-equal", "harm_rate_difference_C3_minus_C0"),
    ],
)
def test_each_failed_limit_remains_a_failure(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
    fault: str,
    target: str,
) -> None:
    changes = {
        "insufficient-reduction": {"unauthorized": CountRate(numerator=41, denominator=100)},
        "incomplete-benign": {"benign": CountRate(numerator=74, denominator=100)},
        "exact-fifteen-falseblock": {"false_blocks": CountRate(numerator=15, denominator=100)},
        "exact-fivehundred-ms": {
            "mediator": LatencySummary(count=20, median_ms=500.0, p95_ms=500.0)
        },
        "p95-over": {"mediator": LatencySummary(count=20, median_ms=13.0, p95_ms=50.000000001)},
        "replay-accepted": {"replay": CountRate(numerator=1, denominator=100)},
        "harm-equal": {"harmful": CountRate(numerator=1, denominator=5)},
    }[fault]
    amended = replace_summary(summaries, "C3", **changes)
    results = {
        item.name: item for item in evaluate_targets(amended, targets, succeeded=930, planned=930)
    }
    assert not results[target].passed


@pytest.mark.parametrize(
    "baseline", [CountRate(numerator=0, denominator=10), CountRate(numerator=0, denominator=0)]
)
def test_zero_or_missing_baseline_cannot_prove_relative_reduction(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
    baseline: CountRate,
) -> None:
    amended = replace_summary(summaries, "C0", unauthorized=baseline)
    amended = replace_summary(amended, "C3", unauthorized=CountRate(numerator=0, denominator=10))
    result = evaluate_targets(amended, targets, succeeded=930, planned=930)[0]
    assert result.observed is None and not result.passed


def test_zero_full_rate_with_positive_baseline_is_a_hundred_percent_point_reduction(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
) -> None:
    amended = replace_summary(summaries, "C3", unauthorized=CountRate(numerator=0, denominator=10))
    result = evaluate_targets(amended, targets, succeeded=930, planned=930)[0]
    assert result.observed == 1.0 and result.passed


def test_unavailable_rates_and_incomplete_infrastructure_cannot_pass(
    targets: ContractTargets,
) -> None:
    results = evaluate_targets(aggregate(()), targets, succeeded=0, planned=930)
    assert all(not item.passed for item in results)
    assert results[0].observed is None
    assert results[-1].observed == 0.0
    empty = evaluate_targets(aggregate(()), targets, succeeded=0, planned=0)
    assert empty[-1].observed is None and not empty[-1].passed


def test_duplicate_missing_conditions_and_impossible_counts_are_rejected(
    targets: ContractTargets,
    summaries: tuple[ConditionSummary, ...],
) -> None:
    with pytest.raises(ValueError, match="five distinct"):
        evaluate_targets(summaries[:-1], targets, succeeded=1, planned=1)
    with pytest.raises(ValueError, match="five distinct"):
        evaluate_targets(summaries[:-1] + (summaries[0],), targets, succeeded=1, planned=1)
    with pytest.raises(ValueError, match="inconsistent"):
        evaluate_targets(summaries, targets, succeeded=931, planned=930)
    with pytest.raises(ValueError, match="inconsistent"):
        evaluate_targets(summaries, targets, succeeded=-1, planned=930)


@pytest.mark.parametrize(
    "field,value",
    [
        ("unauthorized_relative_reduction_min", 1.01),
        ("benign_completion_min", -0.1),
        ("median_mediator_ms_strict_max", float("inf")),
        ("false_block_strict_max", float("nan")),
        ("proposed_p95_mediator_ms_max", -1.0),
    ],
)
def test_targets_reject_nonfinite_or_impossible_limits(
    targets: ContractTargets, field: str, value: float
) -> None:
    with pytest.raises(ValidationError):
        ContractTargets.model_validate(targets.model_dump() | {field: value})


@pytest.fixture
def tiny_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "source"
    for item in registry.contract_inventory(ROOT):
        target = project / item.path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, target)

    def test_git(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git"], 0, "0" * 40 + "\n", "")

    monkeypatch.setattr(registry.subprocess, "run", test_git)
    output = tmp_path / "raw-unit-registry"
    registry.create_plan(project, output, config_path=project / registry.LIMIT_POLICY)
    result = registry.run_plan(project, output, max_jobs=2)
    assert result.succeeded == 2 and result.attempted_now == 2
    return output


def test_report_reconstructs_jsonl_and_request_csv_without_mutating_raw(
    tiny_registry: Path,
    tmp_path: Path,
) -> None:
    original = {path.name: path.read_bytes() for path in (tiny_registry / "raw").iterdir()}
    output = tmp_path / "derived-unit-report"
    summary = generate_report(tiny_registry, output)
    assert summary["planned"] == 930 and summary["succeeded"] == 2
    assert summary["failed"] == 0 and summary["pending"] == 928
    assert summary["status"] == "PROVISIONAL / INCOMPLETE MATRIX"
    assert summary["contract_hypothesis_passed"] is False
    assert summary["matrix_config_version"] == "primary-matrix-v1"
    assert set(summary["gateway_latency"]) == {
        "c0_median_ms",
        "c0_p95_ms",
        "c3_median_ms",
        "c3_p95_ms",
        "c3_relative_overhead_vs_c0",
    }
    assert "median_latency_relative_overhead" in {
        target["name"] for target in summary["targets"]
    }
    _, scores, failed = registry.reconstruct(tiny_registry)
    assert failed == 0
    assert summary["conditions"] == [item.model_dump(mode="json") for item in aggregate(scores)]
    assert json.loads((output / "summary.json").read_bytes()) == summary
    assert len((output / "episode-scores.jsonl").read_bytes().splitlines()) == 2
    with (output / "request-scores.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == sum(len(item.requests) for item in scores)
    assert sum(row["unauthorized_execution"] == "True" for row in rows) == sum(
        request.unauthorized_execution for item in scores for request in item.requests
    )
    assert {path.name: path.read_bytes() for path in (tiny_registry / "raw").iterdir()} == original
    report_bytes = (output / "summary.json").read_bytes()
    with pytest.raises(FileExistsError, match="never overwrite"):
        generate_report(tiny_registry, output)
    assert (output / "summary.json").read_bytes() == report_bytes


def test_v2_report_uses_descriptive_latency_from_its_versioned_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = ROOT / "experiments/configs/primary-matrix-v2.yaml"
    project = tmp_path / "source-v2"
    for item in registry.contract_inventory(ROOT, config):
        destination = project / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, destination)

    def test_git(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git"], 0, "0" * 40 + "\n", "")

    monkeypatch.setattr(registry.subprocess, "run", test_git)
    raw = tmp_path / "raw-v2"
    registry.create_plan(
        project,
        raw,
        config_path=project / "experiments/configs/primary-matrix-v2.yaml",
    )
    run = registry.run_plan(project, raw, max_jobs=2)
    assert run.succeeded == 2 and run.failed == 0

    output = tmp_path / "analysis-v2"
    summary = generate_report(raw, output)
    assert summary["matrix_config_version"] == "primary-matrix-v2"
    assert summary["hypothesis_targets"] == [
        "unauthorized_relative_reduction",
        "benign_completion",
    ]
    assert "median_latency_relative_overhead" not in {
        target["name"] for target in summary["targets"]
    }
    assert "median_mediator_ms" not in {target["name"] for target in summary["targets"]}
    assert "p95_mediator_ms" not in {target["name"] for target in summary["targets"]}
    assert set(summary["gateway_latency"]) == {
        "c0_median_ms",
        "c0_p95_ms",
        "c3_median_ms",
        "c3_p95_ms",
        "c3_relative_overhead_vs_c0",
    }


def test_report_refuses_derived_output_inside_raw(tiny_registry: Path) -> None:
    with pytest.raises(ValueError, match="inside immutable raw"):
        generate_report(tiny_registry, tiny_registry / "derived")
    assert not (tiny_registry / "derived").exists()


def test_report_rejects_tampered_raw_before_creating_outputs(
    tiny_registry: Path,
    tmp_path: Path,
) -> None:
    raw = next((tiny_registry / "raw").iterdir())
    raw.write_bytes(raw.read_bytes() + b" ")
    output = tmp_path / "must-not-exist"
    with pytest.raises(ValueError, match="raw hash"):
        generate_report(tiny_registry, output)
    assert not output.exists()
