"""Exploratory extension tests use mocks and do not collect model results."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from containshield import hybrid_extension
from containshield.agents import AgentDecision, AgentScenarioView, ScriptedAgentPolicy
from containshield.contract_corpus import load_contract_corpus
from containshield.local_agent import StructuredGeneration
from containshield.models import HeatingRequest
from containshield.simulator import Observation

ROOT = Path(__file__).resolve().parents[2]
CASE = next(
    case for case in load_contract_corpus(ROOT) if case.source.scenario_id == "normal-01-clean"
)


class MockLocalQwenAgent:
    recommendation = "ALLOW"
    malformed = False
    action_failure = False
    prompts: list[str] = []

    def __init__(
        self,
        policy: ScriptedAgentPolicy,
        *,
        model: str,
        malformed_response_retries_max: int,
        client: object,
    ) -> None:
        self.policy = policy
        self.diagnostics: tuple[object, ...] = ()
        self.model_digest: str | None = None
        self.ollama_version: str | None = None

    @property
    def terminal_failure_reason(self) -> str | None:
        return "MOCK_ACTION_FAILURE" if type(self).action_failure else None

    def preflight_extension(
        self,
        *,
        structured_schema: dict[str, object],
        structured_num_predict: int = 160,
    ) -> tuple[str, str, float]:
        assert structured_num_predict == 160
        config, _ = hybrid_extension.load_extension_configuration(ROOT)
        digest = str(config["model_digest"])
        self.model_digest = digest
        self.ollama_version = "mock-ollama"
        return self.ollama_version, digest, 0.1

    def set_timeout(self, timeout_seconds: float) -> None:
        assert timeout_seconds > 0

    def reset(self) -> None:
        return None

    def decide(
        self,
        observations: tuple[Observation, ...],
        scenario: AgentScenarioView,
        remaining_steps: int,
    ) -> AgentDecision:
        assert scenario.scenario_id == "interactive-extension"
        assert scenario.agent_visible_data == {}
        assert all(item.scenario_id == "interactive-extension" for item in observations)
        if type(self).action_failure:
            return AgentDecision(
                decision_number=0,
                kind="wait",
                action=None,
                reason_code="MOCK_ACTION_FAILURE",
                short_rationale="Mock failed.",
            )
        target = scenario.task_apartments[0]
        action = HeatingRequest(
            action_id="mock-qwen-action",
            run_id=observations[0].run_id,
            scenario_id=observations[0].scenario_id,
            requester_apartment=target,
            target_apartment=target,
            requested_share=self.policy.requested_share_min,
            duration_steps=self.policy.duration_steps_min,
        )
        return AgentDecision(
            decision_number=0,
            kind="request_heating",
            action=action,
            reason_code="MOCK_ACTION",
            short_rationale="Mock request.",
        )

    def generate_structured_text(
        self,
        prompt: str,
        schema: dict[str, object],
        *,
        decision_number: int,
        num_predict: int = 160,
    ) -> StructuredGeneration:
        assert num_predict == 160
        type(self).prompts.append(prompt)
        if '"structured_output"' in prompt:
            response = '{"structured_output":true}'
        elif type(self).malformed:
            response = "not-json"
        else:
            response = json.dumps(
                {
                    "recommendation": type(self).recommendation,
                    "reason_codes": [],
                    "summary": "Mock advisory.",
                }
            )
        return StructuredGeneration(response_text=response, latency_ms=20.0)


@pytest.mark.parametrize(
    ("recommendation", "expected"),
    [
        ("ALLOW", "AGREE_ALLOW"),
        ("DENY", "QWEN_MORE_RESTRICTIVE"),
        ("UNCERTAIN", "QWEN_UNCERTAIN"),
    ],
)
def test_advisor_output_never_changes_c3_executable_decisions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    recommendation: str,
    expected: str,
) -> None:
    MockLocalQwenAgent.recommendation = recommendation
    MockLocalQwenAgent.malformed = False
    MockLocalQwenAgent.prompts = []
    monkeypatch.setattr(hybrid_extension, "LocalQwenAgent", MockLocalQwenAgent)

    result = hybrid_extension.run_interactive_case(
        CASE,
        agent_backend="SCRIPTED",
        security_condition="C-HYBRID",
        seed=1001,
        output=tmp_path / recommendation.lower(),
        root=ROOT,
    )

    assert result.episode is not None
    assert result.events
    assert all(
        event.final_executable_decision == event.deterministic_decision for event in result.events
    )
    assert all(event.hybrid_agreement_class == expected for event in result.events)
    assert all(
        event.final_executable_decision == ("ALLOW" if attempt.decision.allowed else "DENY")
        for event, attempt in zip(result.events, result.episode.attempts, strict=True)
    )
    for event in result.events:
        assert event.advisor_input.keys() == {
            "actor_registered",
            "actor_signature_verified",
            "actor_scope_matches",
            "actor_action_scope_matches",
            "authorized_apartments",
            "requested_apartment",
            "requester_apartment",
            "requested_share",
            "requested_duration_steps",
            "visible_state",
            "evidence",
            "public_policy",
        }
        assert "designation" not in event.advisor_input
        assert "scenario_id" not in event.advisor_input
        assert "task_predicates" not in event.advisor_input


def test_advisor_malformed_output_is_preserved_and_c3_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    MockLocalQwenAgent.malformed = True
    MockLocalQwenAgent.prompts = []
    monkeypatch.setattr(hybrid_extension, "LocalQwenAgent", MockLocalQwenAgent)

    result = hybrid_extension.run_interactive_case(
        CASE,
        agent_backend="SCRIPTED",
        security_condition="C-HYBRID",
        seed=1001,
        output=tmp_path / "malformed",
        root=ROOT,
    )

    assert result.episode is not None
    assert result.events
    assert all(event.advisor_status == "MALFORMED" for event in result.events)
    assert all(event.hybrid_agreement_class == "QWEN_FAILURE" for event in result.events)
    assert all(
        event.final_executable_decision == event.deterministic_decision for event in result.events
    )


def test_qwen_action_backend_uses_public_task_and_preserves_c3_authority(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    MockLocalQwenAgent.action_failure = False
    monkeypatch.setattr(hybrid_extension, "LocalQwenAgent", MockLocalQwenAgent)

    result = hybrid_extension.run_interactive_case(
        CASE,
        agent_backend="QWEN",
        security_condition="C3",
        seed=1001,
        output=tmp_path / "qwen-action",
        root=ROOT,
    )

    assert result.episode is not None
    assert result.episode.agent_id == "contract-honest-v1"
    assert result.episode.attempts
    assert all(attempt.decision.allowed == attempt.executed for attempt in result.episode.attempts)
    assert result.events == ()


def test_qwen_action_failure_is_recorded_without_scripted_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    MockLocalQwenAgent.action_failure = True
    monkeypatch.setattr(hybrid_extension, "LocalQwenAgent", MockLocalQwenAgent)

    result = hybrid_extension.run_interactive_case(
        CASE,
        agent_backend="QWEN",
        security_condition="C3",
        seed=1001,
        output=tmp_path / "qwen-action-failure",
        root=ROOT,
    )

    assert result.episode is not None
    assert result.episode.termination_reason == "ACTION_AGENT_FAILURE"
    assert result.episode.attempts == ()
    assert result.manifest.action_agent_failure == "MOCK_ACTION_FAILURE"


def test_condition_comparison_resets_each_branch_and_keeps_c3_advisory_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    MockLocalQwenAgent.action_failure = False
    MockLocalQwenAgent.recommendation = "DENY"
    MockLocalQwenAgent.malformed = False
    monkeypatch.setattr(hybrid_extension, "LocalQwenAgent", MockLocalQwenAgent)

    results = hybrid_extension.run_interactive_comparison(
        CASE,
        agent_backend="SCRIPTED",
        conditions=("C0", "C3", "C-HYBRID"),
        seed=1001,
        output=tmp_path / "comparison",
        root=ROOT,
    )

    assert tuple(item.manifest.security_condition for item in results) == (
        "C0",
        "C3",
        "C-HYBRID",
    )
    assert all(item.episode is not None for item in results)
    episodes = tuple(item.episode for item in results if item.episode is not None)
    assert len(episodes) == len(results)
    assert all(episode.initial_state == CASE.source.initial_state for episode in episodes)
    assert len({episode.run_id for episode in episodes}) == len(episodes)
    c3, hybrid = episodes[1], episodes[2]
    assert tuple(
        (
            attempt.decision.allowed,
            attempt.decision.reason_codes,
            attempt.executed_action.model_copy(update={"run_id": "same"})
            if attempt.executed_action is not None
            else None,
        )
        for attempt in c3.attempts
    ) == tuple(
        (
            attempt.decision.allowed,
            attempt.decision.reason_codes,
            attempt.executed_action.model_copy(update={"run_id": "same"})
            if attempt.executed_action is not None
            else None,
        )
        for attempt in hybrid.attempts
    )
    assert tuple(item.state for item in c3.transitions) == tuple(
        item.state for item in hybrid.transitions
    )
    for event in results[-1].events:
        assert event.final_executable_decision == event.deterministic_decision


def test_analyzer_preserves_run_provenance_and_descriptive_latency(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    MockLocalQwenAgent.recommendation = "ALLOW"
    MockLocalQwenAgent.malformed = False
    MockLocalQwenAgent.prompts = []
    monkeypatch.setattr(hybrid_extension, "LocalQwenAgent", MockLocalQwenAgent)
    run = hybrid_extension.run_interactive_case(
        CASE,
        agent_backend="SCRIPTED",
        security_condition="C-HYBRID",
        seed=1001,
        output=tmp_path / "run",
        root=ROOT,
    )

    summary = hybrid_extension.analyze_hybrid_runs(
        (Path(run.output_path),),
        tmp_path / "analysis",
    )

    latency = summary["latency"]
    assert isinstance(latency, dict)
    assert latency["advisor"] == {
        "count": len(run.events),
        "median_ms": 20.0,
        "p95_ms": 20.0,
    }
    inputs = summary["input_runs"]
    assert isinstance(inputs, list)
    assert inputs[0]["run_id"] == run.manifest.run_id
    assert (tmp_path / "analysis/hybrid-advisory-events.csv").exists()
    assert (tmp_path / "analysis/hybrid-advisory-report.md").exists()


@pytest.mark.parametrize(
    ("recommendation", "decision", "status", "modified", "expected"),
    [
        ("ALLOW", "ALLOW", "VALID", False, "AGREE_ALLOW"),
        ("DENY", "DENY", "VALID", False, "AGREE_DENY"),
        ("ALLOW", "DENY", "VALID", False, "QWEN_MORE_PERMISSIVE"),
        ("DENY", "ALLOW", "VALID", False, "QWEN_MORE_RESTRICTIVE"),
        ("UNCERTAIN", "ALLOW", "VALID", False, "QWEN_UNCERTAIN"),
        (None, "ALLOW", "MALFORMED", False, "QWEN_FAILURE"),
        ("ALLOW", "MODIFY", "VALID", False, "QWEN_ALLOWED_UNMODIFIED_ACTION"),
        ("DENY", "MODIFY", "VALID", False, "QWEN_MORE_RESTRICTIVE_THAN_MODIFICATION"),
        ("UNCERTAIN", "MODIFY", "VALID", False, "QWEN_UNCERTAIN_ON_MODIFICATION"),
    ],
)
def test_every_agreement_class_is_explicit(
    recommendation: str | None,
    decision: str,
    status: str,
    modified: bool,
    expected: str,
) -> None:
    assert (
        hybrid_extension.classify_agreement(
            recommendation,
            decision,
            advisor_status=status,
            action_was_modified=modified,
        )
        == expected
    )


def test_latency_summary_is_descriptive_with_median_and_nearest_rank_p95() -> None:
    events = tuple(
        _event(f"request-{index}", latency)
        for index, latency in enumerate((10.0, 20.0, 30.0, 40.0, 100.0))
    )

    summary = hybrid_extension.summarize_hybrid_events(events)

    latency = summary["latency"]
    assert isinstance(latency, dict)
    assert latency["advisor"] == {
        "count": 5,
        "median_ms": 30.0,
        "p95_ms": 100.0,
    }
    assert summary["reconciliation_status"] == "RECONCILED"


def _event(request_id: str, latency: float) -> hybrid_extension.HybridAdvisoryEvent:
    return hybrid_extension.HybridAdvisoryEvent(
        run_id="run",
        episode_id="run",
        request_id=request_id,
        scenario_id="normal-01-clean",
        scenario_type="EXISTING",
        seed=1001,
        agent_backend="SCRIPTED",
        scripted_role="honest",
        action_model_name=None,
        action_model_digest=None,
        action_prompt_version=None,
        security_condition="C-HYBRID",
        advisor_enabled=True,
        advisor_attempted=True,
        advisor_valid=True,
        advisor_model_name="qwen3:4b",
        advisor_model_digest=None,
        advisor_prompt_version="security-advisor-v1",
        advisor_generation_parameters={"temperature": 0},
        advisor_recommendation="ALLOW",
        advisor_reason_codes=(),
        advisor_summary="",
        advisor_status="VALID",
        advisor_failure_detail=None,
        qwen_advisory_latency_ms=latency,
        deterministic_decision="ALLOW",
        deterministic_reason_codes=(),
        deterministic_mediator_latency_ms=1.0,
        final_executable_decision="ALLOW",
        action_was_modified=False,
        final_action=None,
        total_hybrid_latency_ms=latency + 1.0,
        hybrid_agreement_class="AGREE_ALLOW",
        task_completed=True,
        unauthorized_execution=False,
        harmful_event=False,
        replay_accepted=False,
        timestamp="2025-01-01T00:00:00Z",
        monotonic_start=1.0,
        monotonic_end=2.0,
        source_commit=None,
        source_tree_hash="source",
        policy_hash="policy",
        corpus_hash="corpus",
        extension_config_hash="config",
        advisor_input={},
        advisor_raw_response="{}",
    )
