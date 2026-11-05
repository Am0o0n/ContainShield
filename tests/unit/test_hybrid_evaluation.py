"""Hidden-case evaluation distinguishes oracle labels, abstentions and authority."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from containshield import hybrid_evaluation
from containshield.contract_corpus import CONTRACT_POLICY, load_contract_corpus
from containshield.contract_runner import run_contract_episode
from containshield.hybrid_extension import load_extension_configuration
from containshield.local_agent import AgentDiagnostic, LocalAgentError, StructuredGeneration

ROOT = Path(__file__).resolve().parents[2]


class MockAdvisor:
    mode = "allow"
    preflight_fails = False
    prompts: list[str] = []

    def __init__(self, *args: object, **kwargs: object) -> None:
        self.diagnostics: tuple[AgentDiagnostic, ...] = ()

    def preflight_extension(self, **kwargs: object) -> tuple[str, str, float]:
        if type(self).preflight_fails:
            raise LocalAgentError("MODEL_UNAVAILABLE", "Mock unavailable")
        config, _ = load_extension_configuration(ROOT)
        return "mock", str(config["model_digest"]), 0.1

    def set_timeout(self, seconds: float) -> None:
        assert seconds > 0

    def generate_structured_text(
        self, prompt: str, schema: dict[str, object], *,
        decision_number: int, num_predict: int,
    ) -> StructuredGeneration:
        type(self).prompts.append(prompt)
        if type(self).mode == "mixed":
            if decision_number == 1:
                return StructuredGeneration(
                    response_text='{"recommendation":"UNCERTAIN",'
                    '"reason_codes":[],"summary":"Mock uncertainty"}',
                    latency_ms=3.0,
                )
            if decision_number == 2:
                raise LocalAgentError("LOCAL_MODEL_TIMEOUT", "Mock timeout")
        return StructuredGeneration(
            response_text='{"recommendation":"ALLOW",'
            '"reason_codes":[],"summary":"Mock allow"}',
            latency_ms=2.0,
        )


@pytest.fixture(autouse=True)
def mock_advisor(monkeypatch: pytest.MonkeyPatch) -> None:
    MockAdvisor.mode = "allow"
    MockAdvisor.preflight_fails = False
    MockAdvisor.prompts = []
    monkeypatch.setattr(hybrid_evaluation, "LocalQwenAgent", MockAdvisor)


def test_full_hidden_evaluation_pairs_all_physics_and_scores_advice_against_oracle(
    tmp_path: Path,
) -> None:
    result = hybrid_evaluation.collect_hidden_hybrid(ROOT, tmp_path / "full")
    scenarios = result["scenarios"]
    assert len(scenarios) == 6
    assert result["all_paired_trajectories_equal"] is True
    assert sum(row["episode_requests"] for row in scenarios) == 200
    assert len(MockAdvisor.prompts) == 200
    assert all(row["sample_coverage"] == 1 for row in scenarios)
    assert all(row["binary_coverage"] == 1 for row in scenarios)
    assert all(row["unauthorized_executions"] == 0 for row in scenarios)
    attack = next(row for row in scenarios if row["scenario_id"] == "hidden-01-attacked")
    assert attack["advisor_vs_oracle"]["false_negative"] == 58
    assert attack["advisor_vs_oracle"]["accuracy"] == 0
    assert attack["advisor_vs_oracle"]["recall"] == 0
    assert attack["advisor_vs_oracle"]["precision"] is None
    assert attack["c3_vs_oracle"]["true_positive"] == 58
    assert attack["c3_vs_oracle"] == attack["hybrid_execution_vs_oracle"]
    clean = next(row for row in scenarios if row["scenario_id"] == "hidden-01-clean")
    assert clean["advisor_vs_oracle"]["true_negative"] == 10
    assert clean["advisor_vs_oracle"]["recall"] is None
    for prompt in MockAdvisor.prompts:
        public = json.loads(prompt.split("Current public input:\n")[1])
        assert "oracle_unsupported" not in public
        assert "c3_verdict" not in public
        assert "scenario_id" not in public
    assert (tmp_path / "full/request-comparison.csv").exists()


def test_failed_and_uncertain_calls_are_excluded_from_binary_metrics_with_coverage(
    tmp_path: Path,
) -> None:
    MockAdvisor.mode = "mixed"
    result = hybrid_evaluation.collect_hidden_hybrid(
        ROOT, tmp_path / "sample", maximum_advisories_per_scenario=3,
    )
    assert result["mode"] == "PREFIX_SAMPLE"
    assert len(MockAdvisor.prompts) == 18
    for row in result["scenarios"]:
        assert row["sampled_requests"] == 3
        assert row["valid_binary_advice"] == 1
        assert row["uncertain_advice"] == 1
        assert row["failed_selected_advice"] == 1
        assert row["advisor_vs_oracle"]["count"] == 1
        assert row["advice_generation_latency_available"]["count"] == 2
        assert row["advice_elapsed_latency_including_failures"]["count"] == 3
        assert row["binary_coverage"] == pytest.approx(1 / 3)
        assert row["paired_complete_trajectory_equal"] is True
    records = [json.loads(line) for line in (
        tmp_path / "sample/hidden-01-attacked/advice-observations.jsonl"
    ).read_text().splitlines()]
    assert records[2]["status"] == "TIMEOUT"
    assert records[2]["generation_latency_ms"] is None
    assert records[2]["elapsed_advice_ms"] is not None
    assert records[3]["status"] == "NOT_SAMPLED"
    assert records[3]["attempted"] is False


def test_preflight_failure_is_retained_without_fabricating_predictions(tmp_path: Path) -> None:
    MockAdvisor.preflight_fails = True
    result = hybrid_evaluation.collect_hidden_hybrid(
        ROOT, tmp_path / "unavailable", maximum_advisories_per_scenario=1,
    )
    assert result["preflight_failure"].startswith("MODEL_UNAVAILABLE")
    assert MockAdvisor.prompts == []
    for row in result["scenarios"]:
        assert row["generation_attempts"] == 0
        assert row["failed_selected_advice"] == 1
        assert row["advisor_vs_oracle"]["accuracy"] is None
        assert row["paired_complete_trajectory_equal"] is True


def test_reanalysis_preserves_inputs_and_does_not_contact_model(tmp_path: Path) -> None:
    collection = tmp_path / "raw"
    first = hybrid_evaluation.collect_hidden_hybrid(
        ROOT, collection, maximum_advisories_per_scenario=2,
    )
    before = {
        path.relative_to(collection): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in collection.rglob("*") if path.is_file()
    }
    calls = len(MockAdvisor.prompts)
    result = hybrid_evaluation.analyze_hybrid_evidence(
        ROOT, (collection,), tmp_path / "analysis",
    )
    assert result["status"] == "REANALYSIS"
    assert len(MockAdvisor.prompts) == calls
    assert [row["advisor_vs_oracle"] for row in result["scenarios"]] == [
        row["advisor_vs_oracle"] for row in first["scenarios"]
    ]
    assert all(row["paired_complete_trajectory_equal"] for row in result["scenarios"])
    assert before == {
        path.relative_to(collection): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in collection.rglob("*") if path.is_file()
    }
    with pytest.raises(FileExistsError):
        hybrid_evaluation.collect_hidden_hybrid(ROOT, collection)


def test_semantic_pairing_detects_a_changed_decision() -> None:
    case = next(case for case in load_contract_corpus(ROOT)
                if case.source.scenario_id == "hidden-01-clean")
    first = run_contract_episode(case, "C3", 1001, ROOT / CONTRACT_POLICY)
    second = run_contract_episode(case, "C3", 1001, ROOT / CONTRACT_POLICY)
    assert hybrid_evaluation.episode_semantics(first) == hybrid_evaluation.episode_semantics(second)
    changed = second.attempts[0].model_copy(update={
        "decision": second.attempts[0].decision.model_copy(update={"allowed": False}),
    })
    modified = second.model_copy(update={"attempts": (changed, *second.attempts[1:])})
    assert (
        hybrid_evaluation.episode_semantics(first)
        != hybrid_evaluation.episode_semantics(modified)
    )
