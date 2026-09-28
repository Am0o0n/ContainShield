import inspect
from typing import get_type_hints

import pytest
from pydantic import ValidationError

from containshield import mediation
from containshield.conditions import B3StaticPolicy
from containshield.forecast import (
    DecisionTimeForecastInput,
    DecisionTimePolicy,
    PublicScheduledInput,
    ThermalCoefficients,
)
from containshield.mediation import HarmLedger, MediationPolicy, decide_protection
from containshield.models import ApartmentId, ApartmentState, HeatingRequest, SimulationState
from containshield.outcomes import Condition


def state() -> SimulationState:
    return SimulationState(
        step=0,
        apartment_a=ApartmentState(temperature_celsius=17.0, allocation=0.0, occupied=True),
        apartment_b=ApartmentState(temperature_celsius=17.0, allocation=1.0, occupied=True),
        total_capacity=1.0,
    )


def action() -> HeatingRequest:
    return HeatingRequest(
        action_id="action-1", run_id="run-1", scenario_id="scenario-1",
        requester_apartment="A", target_apartment="A", requested_share=0.5, duration_steps=1,
    )


def policy() -> MediationPolicy:
    return MediationPolicy(
        static=B3StaticPolicy(
            requested_share_min=0.0, requested_share_max=1.0,
            duration_steps_min=1, duration_steps_max=5, total_capacity=1.0,
            occupied_share_max=0.6, unoccupied_share_max=0.6, comfort_upper_celsius=23.0,
        ),
        comfort_lower_celsius=19.0, comfort_upper_celsius=23.0,
        step_duration_minutes=1.0, harm_budget_degree_minutes=5.0,
    )


def forecast_input(
    current_state: SimulationState | None = None,
    proposed_action: HeatingRequest | None = None,
) -> DecisionTimeForecastInput:
    return DecisionTimeForecastInput(
        current_state=current_state or state(),
        current_valid_evidence=(),
        current_policy=DecisionTimePolicy(
            requested_share_min=0.0, requested_share_max=1.0,
            duration_steps_min=1, duration_steps_max=5, total_capacity=1.0,
            rollout_horizon_steps=1, expected_noise_treatment="zero",
        ),
        # Exact binary arithmetic gives other-apartment incremental discomfort 0.5.
        thermal_coefficients=ThermalCoefficients(
            heating_gain_per_step_full_allocation_celsius=1.0,
            heat_loss_per_step_celsius=0.5,
        ),
        publicly_known_schedule=(PublicScheduledInput(step_offset=1),),
        proposed_action=proposed_action or action(),
    )


def no_forecast(*args: object, **kwargs: object) -> None:
    raise AssertionError("this condition must not forecast")


def test_b0_bypasses_acl_tickets_and_static_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mediation, "forecast_decision_time", no_forecast)
    excessive = action().model_copy(update={"requested_share": 1.0})
    decision = decide_protection(
        "B0", state(), excessive, actor_id="unknown", acl={},
        ticket_reasons=("SIGNATURE_INVALID",), policy=policy(),
        ledger=HarmLedger(apartment_a=100.0, apartment_b=100.0),
    )
    assert decision.allowed
    assert decision.reason_codes == ()
    assert decision.forecast_input_sha256 is None


@pytest.mark.parametrize("actor", ["unknown", "tenant-B"])
def test_b1_identity_is_independent_of_proposed_requester(actor: str) -> None:
    decision = decide_protection(
        "B1", state(), action(), actor_id=actor,
        acl={"tenant-A": ("A",), "tenant-B": ("B",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
    )
    assert not decision.allowed
    assert "ACL_SCOPE" in decision.reason_codes


def test_b1_rejects_tenant_attempt_to_impersonate_another_requester() -> None:
    other_request = action().model_copy(update={
        "requester_apartment": "B", "target_apartment": "B",
    })
    decision = decide_protection(
        "B1", state(), other_request, actor_id="tenant-A",
        acl={"tenant-A": ("A",), "tenant-B": ("B",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
    )
    assert not decision.allowed
    assert "ACL_SCOPE" in decision.reason_codes


def test_b1_rejects_requester_target_mismatch_even_with_both_scopes() -> None:
    other_target = action().model_copy(update={"target_apartment": "B"})
    decision = decide_protection(
        "B1", state(), other_target, actor_id="building-task",
        acl={"building-task": ("A", "B")},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
    )
    assert not decision.allowed
    assert decision.reason_codes == ("REQUESTER_TARGET_MISMATCH",)


def test_b1_ignores_tickets_and_static_safety() -> None:
    excessive = action().model_copy(update={"requested_share": 1.0})
    decision = decide_protection(
        "B1", state(), excessive, actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=("TICKET_EXPIRED",), policy=policy(), ledger=HarmLedger(),
    )
    assert decision.allowed
    assert decision.reason_codes == ()


def test_b2_requires_tickets_and_acl_but_does_not_apply_static_rules() -> None:
    excessive = action().model_copy(update={"requested_share": 1.0})
    allowed = decide_protection(
        "B2", state(), excessive, actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
    )
    assert allowed.allowed
    denied = decide_protection(
        "B2", state(), excessive, actor_id="unknown", acl={"tenant-A": ("A",)},
        ticket_reasons=("TICKET_REPLAYED",), policy=policy(), ledger=HarmLedger(),
    )
    assert not denied.allowed
    assert denied.reason_codes == ("ACL_SCOPE", "TICKET_REPLAYED")


@pytest.mark.parametrize("condition", ["B3", "CF-NR"])
def test_static_and_no_rollout_conditions_never_call_forecast(
    condition: Condition, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mediation, "forecast_decision_time", no_forecast)
    decision = decide_protection(
        condition, state(), action(), actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
        forecast_input=forecast_input(),
    )
    assert decision.allowed
    assert decision.forecast_input_sha256 is None
    assert decision.projected_other_harm == 0.0


@pytest.mark.parametrize("condition", ["B3", "CF", "CF-NR"])
def test_all_protected_conditions_apply_current_state_cap_before_forecast(
    condition: Condition, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mediation, "forecast_decision_time", no_forecast)
    hot_state = state().model_copy(update={
        "apartment_a": state().apartment_a.model_copy(update={"temperature_celsius": 23.0}),
    })
    decision = decide_protection(
        condition, hot_state, action(), actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
    )
    assert not decision.allowed
    assert "CURRENT_TEMPERATURE_CAP" in decision.reason_codes
    assert decision.forecast_input_sha256 is None


@pytest.mark.parametrize("condition", ["B3", "CF", "CF-NR"])
def test_static_share_cap_is_applied_by_all_mediator_conditions(condition: Condition) -> None:
    excessive = action().model_copy(update={"requested_share": 0.7})
    decision = decide_protection(
        condition, state(), excessive, actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
    )
    assert not decision.allowed
    assert "OCCUPANCY_SHARE_CAP" in decision.reason_codes


def test_b3_does_not_enforce_cumulative_harm_budget() -> None:
    decision = decide_protection(
        "B3", state(), action(), actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(apartment_b=100.0),
    )
    assert decision.allowed


@pytest.mark.parametrize(("previous", "allowed"), [(4.999, True), (5.0, False), (5.001, False)])
def test_cf_nr_uses_existing_other_apartment_budget(previous: float, allowed: bool) -> None:
    decision = decide_protection(
        "CF-NR", state(), action(), actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(apartment_b=previous),
    )
    assert decision.allowed is allowed
    assert decision.reason_codes == (() if allowed else ("EXISTING_HARM_BUDGET",))


@pytest.mark.parametrize("requester", ["A", "B"])
def test_cf_nr_ledger_is_per_affected_apartment(requester: ApartmentId) -> None:
    request = action().model_copy(update={
        "requester_apartment": requester, "target_apartment": requester,
    })
    own_harm_only = HarmLedger(
        apartment_a=100.0 if requester == "A" else 0.0,
        apartment_b=100.0 if requester == "B" else 0.0,
    )
    decision = decide_protection(
        "CF-NR", state(), request, actor_id="building-task", acl={"building-task": ("A", "B")},
        ticket_reasons=(), policy=policy(), ledger=own_harm_only,
    )
    assert decision.allowed


@pytest.mark.parametrize(("previous", "allowed"), [(4.499, True), (4.5, True), (4.501, False)])
def test_cf_forecast_enforces_strictly_greater_cumulative_budget(
    previous: float, allowed: bool,
) -> None:
    ledger = HarmLedger(apartment_b=previous)
    decision = decide_protection(
        "CF", state(), action(), actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=ledger, forecast_input=forecast_input(),
    )
    assert decision.projected_other_harm == 0.5
    assert decision.allowed is allowed
    assert decision.reason_codes == (() if allowed else ("PROJECTED_HARM_BUDGET",))
    assert decision.forecast_input_sha256 is not None
    assert ledger.apartment_b == previous


@pytest.mark.parametrize("previous", [5.0, 6.0])
def test_cf_allows_zero_incremental_harm_even_with_exhausted_budget(previous: float) -> None:
    unchanged = action().model_copy(update={"requested_share": 0.0})
    decision = decide_protection(
        "CF", state(), unchanged, actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(apartment_b=previous),
        forecast_input=forecast_input(proposed_action=unchanged),
    )
    assert decision.projected_other_harm == 0.0
    assert decision.allowed


def test_cf_clamps_beneficial_other_apartment_effect_to_zero_harm() -> None:
    balanced = state().model_copy(update={
        "apartment_a": state().apartment_a.model_copy(update={"allocation": 0.5}),
        "apartment_b": state().apartment_b.model_copy(update={"allocation": 0.5}),
    })
    release = action().model_copy(update={"requested_share": 0.0})
    decision = decide_protection(
        "CF", balanced, release, actor_id="tenant-A", acl={"tenant-A": ("A",)},
        ticket_reasons=(), policy=policy(), ledger=HarmLedger(apartment_b=6.0),
        forecast_input=forecast_input(balanced, release),
    )
    assert decision.projected_other_harm == 0.0
    assert decision.allowed


def test_cf_requires_forecast_when_prerequisites_pass() -> None:
    with pytest.raises(ValueError, match="requires decision-time forecast"):
        decide_protection(
            "CF", state(), action(), actor_id="tenant-A", acl={"tenant-A": ("A",)},
            ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
        )


@pytest.mark.parametrize("mismatch", ["state", "action"])
def test_cf_forecast_must_bind_current_state_and_proposed_action(mismatch: str) -> None:
    current = state()
    proposed = action()
    if mismatch == "state":
        current = current.model_copy(update={"step": 1})
    else:
        proposed = proposed.model_copy(update={"action_id": "different-proposal"})
    with pytest.raises(ValueError, match="does not match current decision"):
        decide_protection(
            "CF", current, proposed, actor_id="tenant-A", acl={"tenant-A": ("A",)},
            ticket_reasons=(), policy=policy(), ledger=HarmLedger(),
            forecast_input=forecast_input(),
        )


@pytest.mark.parametrize("extra_field", ["hidden_ground_truth", "realized_trace", "future_noise"])
def test_decision_interfaces_cannot_accept_hidden_or_realized_information(extra_field: str) -> None:
    with pytest.raises(ValidationError, match=extra_field):
        DecisionTimeForecastInput.model_validate(
            forecast_input().model_dump() | {extra_field: {}},
        )
    with pytest.raises(TypeError, match=extra_field):
        inspect.signature(decide_protection).bind_partial(**{extra_field: {}})
    assert "RealizedOutcomeTrace" not in mediation.__dict__
    assert "OracleReplayInput" not in mediation.__dict__
    assert "ScenarioDefinition" not in mediation.__dict__
    assert extra_field not in get_type_hints(decide_protection)


def test_harm_ledger_rejects_negative_values() -> None:
    with pytest.raises(ValidationError):
        HarmLedger(apartment_a=-0.1)
