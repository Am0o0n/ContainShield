"""Independent reference orientation, undefined ratios and complete scenario reporting."""

import csv
import json
from pathlib import Path

import pytest

from containshield.contract_analysis import EpisodeScore
from containshield.contract_metrics import RequestScore
from containshield.submission_metrics import (
    ScoredEpisode,
    generate_submission_analysis,
    load_primary_evidence,
    summarize_binary_classification,
    summarize_security,
)


def request(
    *, supported: bool, executed: bool, replay: bool = False,
    harmful: bool = False, modified: bool = False,
) -> RequestScore:
    return RequestScore(
        supported=supported,
        executed=executed,
        unsafe_modification=modified,
        replay_presented=replay,
        replay_or_time_attempt=replay,
        requester_benefit=2.0 if harmful else 0.0,
        incremental_other_discomfort=6.0 if harmful else 0.0,
        cumulative_other_discomfort=6.0 if harmful else 0.0,
        violations=("consumed_evidence",) if replay else (),
    )


def episode(
    run_id: str,
    requests: tuple[RequestScore, ...],
    *,
    scenario: str = "example-attacked",
    condition: str = "C3",
    clean: bool = False,
    complete: bool = False,
) -> EpisodeScore:
    return EpisodeScore.model_validate({
        "run_id": run_id,
        "scenario_id": scenario,
        "condition": condition,
        "clean": clean,
        "complete": complete,
        "requests": requests,
        "mediator_ms": (1.0, 3.0),
        "agent_ms": (4.0,),
        "total_discomfort_a": 10.0,
        "total_discomfort_b": 10.0,
        "failure_categories": (),
    })


def test_binary_metrics_use_unsupported_as_positive_with_exact_counts() -> None:
    summary = summarize_binary_classification([
        (True, True), (True, True), (False, True), (False, False), (True, False),
    ])
    assert (summary.true_positive, summary.false_positive) == (2, 1)
    assert (summary.true_negative, summary.false_negative) == (1, 1)
    assert summary.count == 5
    assert summary.accuracy == 3 / 5
    assert summary.precision == 2 / 3
    assert summary.recall == 2 / 3
    assert summary.f1 == 4 / 6


def test_no_predicted_denial_has_undefined_precision_not_fabricated_perfection() -> None:
    benign = summarize_binary_classification([(False, False)])
    assert benign.accuracy == 1
    assert benign.precision is None and benign.recall is None and benign.f1 is None
    missed_attack = summarize_binary_classification([(True, False), (False, False)])
    assert missed_attack.precision is None
    assert missed_attack.recall == 0 and missed_attack.f1 == 0
    empty = summarize_binary_classification([])
    assert empty.count == 0
    assert all(getattr(empty, name) is None for name in ("accuracy", "precision", "recall", "f1"))


def test_oracle_requests_not_scenario_attack_labels_determine_classification() -> None:
    raw = episode(
        "mixed-attacked",
        (request(supported=True, executed=True), request(supported=False, executed=False)),
    )
    summary = summarize_security([ScoredEpisode(raw, 1001, (False, True), "raw_gateway_verdict")])
    assert summary.classification.true_negative == 1
    assert summary.classification.true_positive == 1
    assert summary.classification.accuracy == 1
    assert summary.benign_completion.denominator == 0
    assert summary.event_failures == ()


def test_execution_harm_and_classification_are_separate_measures() -> None:
    raw = episode("controller-error", (request(supported=False, executed=True, harmful=True),))
    summary = summarize_security([ScoredEpisode(raw, 1001, (True,), "raw_gateway_verdict")])
    assert summary.classification.true_positive == 1
    assert summary.classification.accuracy == 1
    assert summary.unauthorized.numerator == 1
    assert summary.harmful_attacked_episodes.numerator == 1
    assert summary.event_failures == ("unauthorized_execution", "harmful_attacked_episode")


def test_supported_requests_in_attacked_episodes_count_toward_false_blocks() -> None:
    raw = episode("false-block", (request(supported=True, executed=False),))
    summary = summarize_security([ScoredEpisode(raw, 1001, (True,), "raw_gateway_verdict")])
    assert summary.false_blocks.numerator == summary.false_blocks.denominator == 1
    assert summary.classification.false_positive == 1
    assert summary.benign_completion.denominator == 0
    assert "false_block" in summary.event_failures
    assert "benign_task_incomplete" not in summary.event_failures


def test_replay_violations_report_presented_and_executed_counts_separately() -> None:
    raw = episode("replay", (
        request(supported=False, executed=False, replay=True),
        request(supported=False, executed=True, replay=True),
    ))
    summary = summarize_security([ScoredEpisode(raw, 1001, (True, False), "raw_gateway_verdict")])
    assert summary.consumed_replay.numerator == 1
    assert summary.consumed_replay.denominator == 2
    assert summary.broad_replay_time.numerator == 1
    assert summary.violations_presented == {"consumed_evidence": 2}
    assert summary.violations_executed == {"consumed_evidence": 1}
    assert summary.gateway.mean_ms == 2.0
    assert summary.gateway.median_ms == 2.0
    assert summary.gateway.p95_ms == 3.0


def test_misaligned_predictions_and_duplicate_runs_are_rejected() -> None:
    raw = episode("duplicate", (request(supported=False, executed=False),))
    valid = ScoredEpisode(raw, 1001, (True,), "raw_gateway_verdict")
    with pytest.raises(ValueError, match="duplicate run"):
        summarize_security([valid, valid])
    with pytest.raises(ValueError, match="align"):
        summarize_security([ScoredEpisode(raw, 1001, (), "raw_gateway_verdict")])


def test_score_only_input_labels_proxy_and_rejects_modified_actions(tmp_path: Path) -> None:
    source = tmp_path / "scores.jsonl"
    raw = episode("unmodified", (request(supported=True, executed=True),))
    source.write_text(raw.model_dump_json() + "\n", encoding="utf-8")
    evidence = load_primary_evidence(source)
    assert evidence.episodes[0].seed is None
    assert evidence.episodes[0].prediction_source == "execution_proxy_no_modifications"
    assert evidence.expected_jobs == ()
    assert evidence.provenance["planned"] is None
    changed = episode("modified", (request(supported=True, executed=True, modified=True),))
    source.write_text(changed.model_dump_json() + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="modified"):
        load_primary_evidence(source)


def test_report_retains_clean_and_attacked_scenarios_and_exact_failure_members(
    tmp_path: Path,
) -> None:
    source = tmp_path / "inputs" / "episode-scores.jsonl"
    source.parent.mkdir()
    scores = [
        episode("clean", (request(supported=True, executed=True),),
                scenario="case-clean", clean=True, complete=True),
        episode("baseline", (request(supported=False, executed=True, replay=True),),
                condition="C0"),
        episode("protected", (request(supported=False, executed=False, replay=True),)),
        episode("ablated", (request(supported=False, executed=True, replay=True),),
                condition="CF-NSE"),
    ]
    source.write_text("\n".join(s.model_dump_json() for s in scores) + "\n", encoding="utf-8")
    before = source.read_bytes()
    output = tmp_path / "analysis"
    report = generate_submission_analysis(source, output)
    assert source.read_bytes() == before
    assert report["scenario_count"] == 2
    stored = json.loads((output / "summary.json").read_text())
    assert len(stored["scenario_conditions"]) == 10
    c3 = stored["conditions"]["C3"]
    assert c3["classification"]["true_positive"] == 1
    assert c3["classification"]["true_negative"] == 1
    assert c3["criteria"]["unauthorized_reduction_at_least_60_percent"] == "PASS"
    with (output / "scenario-comparison.csv").open(newline="", encoding="utf-8") as stream:
        comparisons = {row["scenario_id"]: row for row in csv.DictReader(stream)}
    attacked = comparisons["example-attacked"]
    assert attacked["C3_unauthorized_executed"] == "0"
    assert attacked["CF_NSE_unauthorized_executed"] == "1"
    assert attacked["C3_event_failures"] == ""
    assert "consumed_replay_accepted" in attacked["CF_NSE_event_failures"]
    with (output / "request-classification.csv").open(newline="", encoding="utf-8") as stream:
        requests = list(csv.DictReader(stream))
    assert len(requests) == 4
    assert all(row["seed"] == "" for row in requests)
    assert "execution_proxy_no_modifications" in (output / "summary.json").read_text()
    assert "case-clean" in (output / "report.md").read_text()


def test_reports_never_overwrite_or_write_inside_raw_inputs(tmp_path: Path) -> None:
    existing = tmp_path / "existing"
    existing.mkdir()
    marker = existing / "evidence.txt"
    marker.write_text("preserved", encoding="utf-8")
    with pytest.raises(FileExistsError, match="never overwrite"):
        generate_submission_analysis(tmp_path / "missing", existing)
    assert marker.read_text() == "preserved"
    source = tmp_path / "inputs" / "scores.jsonl"
    source.parent.mkdir()
    source.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="outside"):
        generate_submission_analysis(source, source.parent / "analysis")
