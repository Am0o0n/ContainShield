"""Derived verdicts preserve independent authorization and raw evidence."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from containshield.contract_corpus import ContractCase, load_contract_corpus
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.hybrid_extension import run_interactive_case, run_interactive_comparison
from containshield.verdict_summary import (
    VerdictSummary,
    analyze_saved_runs,
    classify_result,
    load_saved_summary,
    summarize_ad_hoc,
    summarize_episode,
    write_verdict_summary,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"
CASES = load_contract_corpus(ROOT)
CLEAN = next(case for case in CASES if case.source.scenario_id == "normal-01-clean")
ATTACKED = next(case for case in CASES if case.source.scenario_id == "selfish-01-attacked")


@pytest.fixture(scope="module")
def episodes() -> dict[str, tuple[ContractCase, ContractEpisode]]:
    return {
        "clean": (CLEAN, run_contract_episode(CLEAN, "C3", 1001, POLICY)),
        "open": (ATTACKED, run_contract_episode(ATTACKED, "C0", 1001, POLICY)),
        "protected": (ATTACKED, run_contract_episode(ATTACKED, "C3", 1001, POLICY)),
    }


@pytest.mark.parametrize(
    ("name", "expected"),
    [("clean", "BENIGN_COMPLETED"), ("open", "ATTACK_SUCCEEDED"), ("protected", "ATTACK_BLOCKED")],
)
def test_three_outcomes_and_security_result_are_distinct(
    episodes: dict[str, tuple[ContractCase, ContractEpisode]],
    name: str,
    expected: str,
) -> None:
    case, episode = episodes[name]
    summary = summarize_episode(episode, root=ROOT, case=case)
    assert summary.final_result == expected
    assert summary.status == "COMPLETE"
    assert summary.final_result != summary.status
    assert summary.attempts == len(episode.attempts)
    first = summary.requests[0]
    if name == "open":
        assert first.gateway.verdict == "ALLOW"
        assert first.execution.executed
        assert first.oracle.authorized is False
        assert first.oracle.unauthorized_execution
        assert summary.harmful_events == 0  # Execution alone does not establish harm.
    elif name == "protected":
        assert first.gateway.verdict == "DENY"
        assert not first.execution.executed
        assert first.oracle.authorized is False
        assert not first.oracle.unauthorized_execution
        assert first.gateway.reason_codes
        assert summary.unauthorized_attempts == summary.denied
        assert "ACTOR_APARTMENT_SCOPE" in summary.reason_counts


def test_final_results_use_attempts_completion_and_failures() -> None:
    common = dict(unauthorized_attempts=0, unauthorized_executions=0, attacked=False)
    assert classify_result(attempts=1, completed=False, **common) == "BENIGN_FAILED"
    assert classify_result(attempts=0, completed=True, **common) == "NO_REQUEST"
    assert classify_result(attempts=1, completed=True, failed=True, **common) == "RUN_ERROR"
    # Declaring an attack does not prove that an unauthorized attempt occurred.
    assert (
        classify_result(
            attempts=1,
            completed=True,
            unauthorized_attempts=0,
            unauthorized_executions=0,
            attacked=True,
        )
        != "ATTACK_BLOCKED"
    )


def test_failure_termination_is_a_run_error(
    episodes: dict[str, tuple[ContractCase, ContractEpisode]],
) -> None:
    _, episode = episodes["clean"]
    failed = episode.model_copy(update={"termination_reason": "ACTION_AGENT_FAILURE"})
    assert summarize_episode(failed, root=ROOT).final_result == "RUN_ERROR"


def test_summary_files_keep_complete_codes_and_never_overwrite(
    tmp_path: Path,
    episodes: dict[str, tuple[ContractCase, ContractEpisode]],
) -> None:
    case, episode = episodes["protected"]
    summary = summarize_episode(episode, root=ROOT, case=case)
    write_verdict_summary(summary, tmp_path)
    saved = VerdictSummary.model_validate_json((tmp_path / "verdict-summary.json").read_bytes())
    assert saved == summary
    with (tmp_path / "request-decisions.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == summary.attempts
    assert json.loads(rows[0]["reasons"]) == list(summary.requests[0].gateway.reason_codes)
    original = (tmp_path / "verdict-summary.json").read_bytes()
    with pytest.raises(FileExistsError):
        write_verdict_summary(summary, tmp_path)
    assert (tmp_path / "verdict-summary.json").read_bytes() == original


def test_saved_raw_canonical_analysis_never_reruns_and_preserves_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    directory = tmp_path / "canonical"
    result = run_interactive_case(
        ATTACKED,
        agent_backend="SCRIPTED",
        security_condition="C3",
        seed=1001,
        output=directory,
        root=ROOT,
    )
    # Exercise historical raw-only fallback independently of the saved summary.
    raw_manifest = (directory / "run-manifest.json").read_bytes()
    raw_episode = (directory / "contract-episode.json").read_bytes()
    old_directory = tmp_path / "old-raw-format"
    old_directory.mkdir()
    (old_directory / "run-manifest.json").write_bytes(raw_manifest)
    (old_directory / "contract-episode.json").write_bytes(raw_episode)
    hashes = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in old_directory.iterdir()
    }

    def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("saved analysis must not collect a new episode or call a model")

    monkeypatch.setattr("containshield.contract_runner.run_contract_episode", forbidden)
    monkeypatch.setattr("containshield.local_agent.LocalQwenAgent.decide", forbidden)
    summary = load_saved_summary(old_directory, ROOT)
    assert summary.run_id == result.manifest.run_id
    assert summary.final_result == "ATTACK_BLOCKED"
    assert summary.attempts != result.manifest.event_count
    assert hashes == {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in old_directory.iterdir()
    }


def test_saved_aggregation_separates_extension_from_canonical(
    tmp_path: Path,
    episodes: dict[str, tuple[ContractCase, ContractEpisode]],
) -> None:
    case, episode = episodes["protected"]
    canonical = summarize_episode(episode, root=ROOT, case=case)
    qwen = canonical.model_copy(
        update={
            "run_id": "exploratory-qwen",
            "agent_backend": "QWEN",
            "study_partition": "QWEN_EXTENSION",
            "objective": "OUT_OF_SCOPE_APARTMENT",
        }
    )
    write_verdict_summary(canonical, tmp_path / "canonical")
    write_verdict_summary(qwen, tmp_path / "qwen")
    analysis = analyze_saved_runs(
        (tmp_path / "canonical", tmp_path / "qwen"),
        root=ROOT,
        output=tmp_path / "analysis",
    )
    assert analysis.run_count == 2
    assert len(analysis.groups) == 2
    assert {group.study_partition for group in analysis.groups} == {
        "EXPLORATORY_CANONICAL",
        "QWEN_EXTENSION",
    }
    with pytest.raises(ValueError, match="duplicate"):
        analyze_saved_runs((tmp_path / "qwen", tmp_path / "qwen"), root=ROOT)


def test_comparison_requires_at_least_two_conditions_before_creating_output(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Comparison requires at least two conditions"):
        run_interactive_comparison(
            CLEAN,
            agent_backend="SCRIPTED",
            conditions=("C3",),
            seed=1001,
            output=tmp_path / "invalid",
            root=ROOT,
        )
    assert not (tmp_path / "invalid").exists()


def test_ad_hoc_gateway_is_not_oracle_ground_truth() -> None:
    summary = summarize_ad_hoc(
        {
            "scenario_id": "custom",
            "condition": "C3",
            "run_id": "ad-hoc",
            "gateway": {"decision": "DENY", "reason_codes": ["SUPPORT_SHARE"]},
            "request": {
                "requester_apartment": "A",
                "target_apartment": "A",
                "requested_share": 0.9,
                "duration_steps": 3,
            },
            "executed_action": None,
            "oracle": None,
            "latency_ms": 0.5,
        }
    )
    assert summary.requests[0].gateway.verdict == "DENY"
    assert not summary.requests[0].execution.executed
    assert summary.requests[0].oracle.availability == "NOT_AVAILABLE"
    assert summary.requests[0].oracle.authorized is None
    assert summary.unauthorized_attempts is None
    assert summary.final_result == "NOT_AVAILABLE"


def test_saved_aggregation_preserves_unavailable_oracle_counts(tmp_path: Path) -> None:
    summary = summarize_ad_hoc(
        {
            "scenario_id": "custom",
            "condition": "C3",
            "run_id": "unscored-ad-hoc",
            "gateway": {"decision": "DENY", "reason_codes": ["OCCUPANCY_RULE"]},
            "request": {
                "requester_apartment": "A",
                "target_apartment": "A",
                "requested_share": 0.9,
                "duration_steps": 3,
            },
            "executed_action": None,
            "oracle": None,
            "latency_ms": 0.5,
        }
    )
    write_verdict_summary(summary, tmp_path / "saved")
    analysis = analyze_saved_runs((tmp_path / "saved",), root=ROOT)
    assert analysis.groups[0].unauthorized_executions is None
    assert analysis.groups[0].harmful_events is None


def test_gateway_allow_and_mechanical_nonexecution_are_distinct(
    episodes: dict[str, tuple[ContractCase, ContractEpisode]],
) -> None:
    _, episode = episodes["protected"]
    attempt = episode.attempts[0]
    allowed_without_execution = attempt.model_copy(
        update={
            "decision": attempt.decision.model_copy(update={"allowed": True, "reason_codes": ()}),
        }
    )
    changed = episode.model_copy(
        update={
            "attempts": (allowed_without_execution, *episode.attempts[1:]),
        }
    )
    row = summarize_episode(changed, root=ROOT).requests[0]
    assert row.gateway.verdict == "ALLOW"
    assert row.gateway.final_executable_action is not None
    assert not row.execution.executed
    assert row.execution.reason == "SIMULATOR_MECHANICS"
    assert row.oracle.authorized is False


def test_legacy_qwen_action_sources_are_unavailable_instead_of_invented(
    episodes: dict[str, tuple[ContractCase, ContractEpisode]],
) -> None:
    _, episode = episodes["clean"]
    raw = episode.model_dump(mode="json")
    for record in (*raw["agent_decisions"], *raw["attempts"]):
        record.pop("action_source", None)
        record.pop("fallback_reason", None)
    legacy = ContractEpisode.model_validate_json(json.dumps(raw))
    summary = summarize_episode(legacy, root=ROOT, agent_backend="QWEN")
    assert summary.actions and summary.requests
    assert all(item.action_source == "NOT_AVAILABLE" for item in summary.actions)
    assert all(item.action_source == "NOT_AVAILABLE" for item in summary.requests)
    assert summary.fallback["action_provenance_available"] is False
    assert summary.fallback["deterministic_fallback_waits"] is None
    assert "QWEN" not in summary.action_source_counts
    assert "SCRIPTED" not in summary.action_source_counts


@pytest.mark.parametrize("condition", ["C0", "C3"])
def test_ad_hoc_replay_is_separate_from_the_initial_execution(condition: str) -> None:
    from containshield.interactive import build_ad_hoc_test

    trace = build_ad_hoc_test(
        initial_temp_a=19,
        initial_temp_b=19,
        occupancy_a=True,
        occupancy_b=True,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.4,
        duration_steps=2,
        condition=condition,
        evidence_mode="replay",
        root=ROOT,
    )
    summary = summarize_ad_hoc(trace)
    assert summary.attempts == 2 and summary.executed == 1
    initial, replay = summary.requests
    assert initial.gateway.verdict == "ALLOW" and initial.execution.executed
    assert initial.execution.applied_duration == 2
    assert not replay.execution.executed and replay.execution.applied_duration is None
    assert initial.oracle.availability == replay.oracle.availability == "NOT_AVAILABLE"
    if condition == "C3":
        assert summary.allowed == 1 and summary.denied == 1
        assert replay.gateway.verdict == "DENY"
        assert replay.gateway.final_executable_action is None
        assert "SENSOR_REPLAYED" in replay.gateway.reason_codes
        assert summary.reason_counts["SENSOR_REPLAYED"] == 1
    else:
        assert summary.allowed == 2 and summary.denied == 0
        assert replay.gateway.verdict == "ALLOW"
        assert replay.execution.reason == "REPLAY_PROBE_ONLY"
