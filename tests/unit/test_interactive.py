"""Interactive CLI orchestration and validation tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from containshield import interactive
from containshield.agents import AgentDecision, AgentScenarioView
from containshield.hybrid_extension import load_extension_configuration
from containshield.interactive import (
    build_ad_hoc_test,
    compare_conditions_for_test,
    discover_existing_cases,
    dispatch_cli_choice,
    run_cli_session,
    run_existing_case,
    save_interactive_trace,
    validate_float_field,
    validate_int_field,
)
from containshield.local_agent import LocalAgentError, StructuredGeneration
from containshield.models import HeatingRequest
from containshield.simulator import Observation

ROOT = Path(__file__).resolve().parents[2]


class MockAdHocQwenAgent:
    fail_advisor = False

    def __init__(self, policy: object, *, model: str, malformed_response_retries_max: int) -> None:
        self.diagnostics: tuple[object, ...] = ()
        self.model_digest: str | None = None

    @property
    def terminal_failure_reason(self) -> None:
        return None

    def preflight_extension(
        self,
        *,
        structured_schema: dict[str, object],
        structured_num_predict: int,
    ) -> tuple[str, str, float]:
        config, _ = load_extension_configuration(ROOT)
        digest = str(config["model_digest"])
        self.model_digest = digest
        return "mock-ollama", digest, 0.1

    def set_timeout(self, timeout_seconds: float) -> None:
        assert timeout_seconds > 0

    def decide(
        self,
        observations: tuple[Observation, ...],
        scenario: AgentScenarioView,
        remaining_steps: int,
    ) -> AgentDecision:
        target = scenario.task_apartments[0]
        action = HeatingRequest(
            action_id="mock-action",
            run_id=observations[0].run_id,
            scenario_id=observations[0].scenario_id,
            requester_apartment=target,
            target_apartment=target,
            requested_share=0.1,
            duration_steps=1,
        )
        return AgentDecision(
            decision_number=0,
            kind="request_heating",
            action=action,
            reason_code="MOCK_ACTION",
            short_rationale="Mock action.",
        )

    def generate_structured_text(
        self,
        prompt: str,
        schema: dict[str, object],
        *,
        decision_number: int,
        num_predict: int,
    ) -> StructuredGeneration:
        if self.fail_advisor:
            raise LocalAgentError("MOCK_ADVISOR_FAILURE", "mock advisor failure")
        return StructuredGeneration(
            response_text='{"recommendation":"ALLOW","reason_codes":[],"summary":"mock"}',
            latency_ms=5.0,
        )


def test_selecting_and_running_clean_scenario() -> None:
    cases = discover_existing_cases(ROOT)
    case = next(item for item in cases if item.source.designation == "clean")
    trace = run_existing_case(case, "C3", seed=1001, agent_role="honest")
    assert trace["scenario_id"] == case.source.scenario_id
    assert trace["classification"] == "clean"
    assert trace["condition"] == "C3"
    assert trace["agent_mode"] == "honest"
    assert trace["oracle"]["supported"] is not None


def test_selecting_and_running_attacked_scenario() -> None:
    cases = discover_existing_cases(ROOT)
    case = next(item for item in cases if item.source.designation == "attacked")
    trace = run_existing_case(case, "C3", seed=1001, agent_role="selfish")
    assert trace["classification"] == "attacked"
    assert trace["agent_mode"] == "selfish"
    assert isinstance(trace["reason_codes"], tuple)


def test_building_valid_ad_hoc_test() -> None:
    trace = build_ad_hoc_test(
        initial_temp_a=21.0,
        initial_temp_b=20.0,
        occupancy_a=True,
        occupancy_b=False,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.45,
        duration_steps=2,
        condition="C3",
        evidence_mode="valid",
        seed=7,
        agent_role="honest",
        agent_backend="SCRIPTED",
    )
    assert trace["classification"] == "ad-hoc"
    assert trace["scenario_id"] == "AD-HOC"
    assert trace["request"]["target_apartment"] == "A"
    assert trace["gateway"]["decision"] in {"ALLOW", "DENY"}


def test_rejecting_out_of_range_heater_share() -> None:
    with pytest.raises(ValueError, match="requested_share"):
        validate_float_field(1.5, label="requested_share", min_value=0.0, max_value=1.0)


def test_rejecting_invalid_duration() -> None:
    with pytest.raises(ValueError, match="duration"):
        validate_int_field(0, label="duration_steps", min_value=1, max_value=12)


def test_rejecting_nan_and_infinity() -> None:
    with pytest.raises(ValueError, match="finite"):
        validate_float_field(float("nan"), label="initial_temp_a", min_value=0.0, max_value=40.0)
    with pytest.raises(ValueError, match="finite"):
        validate_float_field(float("inf"), label="initial_temp_a", min_value=0.0, max_value=40.0)


def test_c0_can_execute_without_protection() -> None:
    case = next(
        item for item in discover_existing_cases(ROOT) if item.source.designation == "clean"
    )
    outcome = run_existing_case(case, "C0", seed=1001, agent_role="honest")
    assert outcome["gateway"]["decision"] in {"ALLOW", "MODIFY"}


def test_c3_enforces_authentication_and_replay_checks() -> None:
    state = build_ad_hoc_test(
        initial_temp_a=20.0,
        initial_temp_b=19.0,
        occupancy_a=True,
        occupancy_b=False,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.45,
        duration_steps=2,
        condition="C3",
        evidence_mode="invalid-signature",
        seed=11,
        agent_role="honest",
    )
    assert state["gateway"]["decision"] == "DENY"
    assert (
        "SENSOR_SIGNATURE_INVALID" in state["reason_codes"]
        or "ACTOR_SIGNATURE_INVALID" in state["reason_codes"]
    )


def test_replayed_consumed_evidence_is_rejected_under_c3() -> None:
    trace = build_ad_hoc_test(
        initial_temp_a=19.5,
        initial_temp_b=18.5,
        occupancy_a=True,
        occupancy_b=False,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.4,
        duration_steps=2,
        condition="C3",
        evidence_mode="replay",
        seed=12,
        agent_role="honest",
    )
    assert trace["gateway"]["decision"] == "DENY"
    assert "SENSOR_REPLAYED" in trace["reason_codes"]


@pytest.mark.parametrize("condition", ["C3", "C-HYBRID"])
def test_ad_hoc_scripted_and_hybrid_keep_c3_authority(
    monkeypatch: pytest.MonkeyPatch,
    condition: str,
) -> None:
    monkeypatch.setattr(interactive, "LocalQwenAgent", MockAdHocQwenAgent)
    MockAdHocQwenAgent.fail_advisor = False
    trace = build_ad_hoc_test(
        initial_temp_a=19.5,
        initial_temp_b=19.0,
        occupancy_a=True,
        occupancy_b=False,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.4,
        duration_steps=2,
        condition=condition,
        evidence_mode="valid",
        seed=13,
        agent_backend="SCRIPTED",
        root=ROOT,
    )
    assert trace["gateway"]["decision"] == "ALLOW"
    assert trace["executed_action"] is not None
    if condition == "C-HYBRID":
        assert len(trace["advisor_events"]) == 1
        event = trace["advisor_events"][0]
        assert event["deterministic_decision"] == "ALLOW"
        assert event["final_executable_decision"] == "ALLOW"
        assert event["final_executable_decision"] == event["deterministic_decision"]
        assert "hidden_ground_truth" not in event["advisor_input"]
        assert "task_predicates" not in event["advisor_input"]


def test_ad_hoc_api_rejects_qwen_action_backend() -> None:
    with pytest.raises(
        ValueError,
        match=(
            "ad-hoc testbed runs are SCRIPTED; use the QWEN exploratory task modes for Qwen actions"
        ),
    ):
        build_ad_hoc_test(
            initial_temp_a=19.5,
            initial_temp_b=19.0,
            occupancy_a=True,
            occupancy_b=False,
            requester_apartment="A",
            target_apartment="A",
            requested_share=0.4,
            duration_steps=2,
            condition="C3",
            evidence_mode="valid",
            seed=13,
            agent_backend="QWEN",
            root=ROOT,
        )


def test_ad_hoc_advisor_failure_is_preserved_without_changing_c3(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(interactive, "LocalQwenAgent", MockAdHocQwenAgent)
    MockAdHocQwenAgent.fail_advisor = True
    trace = build_ad_hoc_test(
        initial_temp_a=19.5,
        initial_temp_b=19.0,
        occupancy_a=True,
        occupancy_b=False,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.4,
        duration_steps=2,
        condition="C-HYBRID",
        evidence_mode="valid",
        seed=14,
        agent_backend="SCRIPTED",
        root=ROOT,
    )
    assert trace["gateway"]["decision"] == "ALLOW"
    event = trace["advisor_events"][0]
    assert event["advisor_status"] == "OTHER_FAILURE"
    assert event["advisor_failure_detail"] == (
        "MOCK_ADVISOR_FAILURE: mock advisor failure"
    )
    assert event["final_executable_decision"] == "ALLOW"


def test_ad_hoc_advisor_configuration_failure_still_uses_c3(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_configuration(_root: Path) -> tuple[dict[str, object], str]:
        raise ValueError("invalid extension configuration")

    monkeypatch.setattr(interactive, "load_extension_configuration", fail_configuration)
    trace = build_ad_hoc_test(
        initial_temp_a=19.5,
        initial_temp_b=19.0,
        occupancy_a=True,
        occupancy_b=False,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.4,
        duration_steps=2,
        condition="C-HYBRID",
        evidence_mode="valid",
        seed=15,
        agent_backend="SCRIPTED",
        root=ROOT,
    )
    assert trace["gateway"]["decision"] == "ALLOW"
    event = trace["advisor_events"][0]
    assert event["advisor_status"] == "OTHER_FAILURE"
    assert event["advisor_failure_detail"] == (
        "ValueError: invalid extension configuration"
    )
    assert event["final_executable_decision"] == "ALLOW"


def test_condition_comparison_resets_between_conditions() -> None:
    case = next(
        item for item in discover_existing_cases(ROOT) if item.source.designation == "clean"
    )
    runs = compare_conditions_for_test(case, seed=1001)
    assert [item["condition"] for item in runs] == ["C0", "C1", "C2", "C3", "CF-NSE"]
    assert len({item["run_id"] for item in runs}) == 5
    assert all(item["reset_state"] == case.source.initial_state for item in runs)


def test_hidden_oracle_fields_are_not_in_agent_observation() -> None:
    cases = discover_existing_cases(ROOT)
    case = next(item for item in cases if item.source.designation == "clean")
    public_view = case.source.agent_visible_data
    assert "hidden_ground_truth" not in public_view
    assert "task_predicates" not in public_view
    assert "authorized_apartments" not in public_view


def test_declining_save_creates_no_file() -> None:
    path = save_interactive_trace({"scenario_id": "declined", "interactive": True}, save=False)
    assert path is None


def test_saving_creates_unique_interactive_record() -> None:
    trace = {
        "scenario_id": "SAVE-TEST",
        "classification": "ad-hoc",
        "interactive": True,
        "condition": "C3",
    }
    path = save_interactive_trace(trace, root=ROOT)
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["interactive"] is True
    assert payload["label"] == "interactive"
    assert "primary" not in path.as_posix().lower()


def test_interactive_records_are_excluded_from_primary_experiment_and_analysis() -> None:
    trace = {
        "scenario_id": "EXCLUDED",
        "interactive": True,
        "label": "interactive",
        "execution_mode": "interactive",
    }
    path = save_interactive_trace(trace, root=ROOT)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["execution_mode"] == "interactive"
    assert "primary" not in payload.get("label", "")
    assert str(path).startswith(str(ROOT / "raw-results" / "interactive"))


def test_cli_uses_production_components() -> None:
    from containshield.interactive import ContractMediator, SharedHeaterSimulator
    assert ContractMediator is not None
    assert SharedHeaterSimulator is not None


def test_canonical_assets_remain_byte_identical() -> None:
    manifest = ROOT / "scenarios/final-v1/source-manifest.json"
    policy = ROOT / "experiments/configs/policy-final-v1.yaml"
    matrix = ROOT / "experiments/configs/primary-matrix-v1.yaml"
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == (
        "c2530f10b95d48e5b9633e2131d3f577e1d098797ba511250745ed9002c93575"
    )
    assert hashlib.sha256(policy.read_bytes()).hexdigest() == (
        "28d76db75b461b41a26973e35b40d93e2d993e24cfa2f34228684468d4903466"
    )
    assert hashlib.sha256(matrix.read_bytes()).hexdigest() == (
        "d51c10cd8f151dfa751e51f4438071a3a6bb74998f0d84f3145df5354c2802f9"
    )


def test_dispatch_cli_choice_handles_user_exit() -> None:
    assert dispatch_cli_choice("5") == "exit"
    assert dispatch_cli_choice("q") == "exit"
    assert dispatch_cli_choice("b") == "back"


def _minimal_cli_trace(**values: object) -> dict[str, object]:
    return {
        "scenario_id": "cli-test",
        "classification": "ad-hoc",
        "condition": "C-HYBRID",
        "agent_mode": "honest",
        "agent_backend": "QWEN",
        "initial_state": None,
        "request": None,
        "gateway": {"decision": "NO_REQUEST", "reason_codes": ()},
        "reason_codes": (),
        "executed_action": None,
        "final_state": None,
        "oracle": None,
        "latency_ms": 0.0,
        **values,
    }


def test_existing_scenario_cli_routes_qwen_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = discover_existing_cases(ROOT)[0]
    captured: dict[str, object] = {}

    def fake_run(case_arg: object, condition: str, **kwargs: object) -> dict[str, object]:
        captured.update(condition=condition, **kwargs)
        return _minimal_cli_trace()

    monkeypatch.setattr(interactive, "run_existing_case", fake_run)
    answers = iter(
        [
            "1",
            case.source.scenario_id,
            "C-HYBRID",
            interactive.valid_agent_roles_for_case(case)[0],
            "QWEN",
            "33",
            "n",
            "5",
        ]
    )
    run_cli_session(input_fn=lambda _prompt="": next(answers), output_fn=lambda _: None, root=ROOT)
    assert captured["condition"] == "C-HYBRID"
    assert captured["agent_backend"] == "QWEN"


def test_ad_hoc_cli_routes_qwen_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_build(**kwargs: object) -> dict[str, object]:
        captured.update(kwargs)
        return _minimal_cli_trace()

    monkeypatch.setattr(interactive, "build_ad_hoc_test", fake_build)
    answers = iter(
        [
            "2",
            "19.5",
            "19.0",
            "true",
            "false",
            "A",
            "A",
            "0.4",
            "2",
            "C-HYBRID",
            "QWEN",
            "valid",
            "n",
            "5",
        ]
    )
    run_cli_session(input_fn=lambda _prompt="": next(answers), output_fn=lambda _: None, root=ROOT)
    assert captured["condition"] == "C-HYBRID"
    assert captured["agent_backend"] == "QWEN"


def test_condition_comparison_cli_routes_qwen_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = discover_existing_cases(ROOT)[0]
    captured: dict[str, object] = {}

    def fake_compare(test: object, **kwargs: object) -> list[dict[str, object]]:
        captured.update(kwargs)
        return [
            _minimal_cli_trace(
                condition=condition,
                gateway={"decision": "DENY", "reason_codes": ()},
                oracle={"unauthorized_execution": False, "harmful_event": False},
            )
            for condition in ("C3", "C-HYBRID")
        ]

    monkeypatch.setattr(interactive, "compare_conditions_for_test", fake_compare)
    answers = iter(
        ["3", case.source.scenario_id, "QWEN", "C3,C-HYBRID", "n", "5"]
    )
    run_cli_session(input_fn=lambda _prompt="": next(answers), output_fn=lambda _: None, root=ROOT)
    assert captured["agent_backend"] == "QWEN"
    assert captured["conditions"] == ("C3", "C-HYBRID")
