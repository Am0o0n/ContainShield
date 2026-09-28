from typing import get_type_hints

import pytest
from pydantic import ValidationError

from containshield import forecast as forecast_module
from containshield.conditions import B3StaticPolicy, evaluate_b3_static
from containshield.forecast import (
    CurrentValidEvidence,
    DecisionTimeForecastInput,
    DecisionTimeForecastMediator,
    DecisionTimePolicy,
    HeatingRequest,
    PublicScheduledInput,
    SimulationState,
    ThermalCoefficients,
    forecast_decision_time,
)
from containshield.models import ApartmentState
from containshield.oracle import (
    OracleReplayInput,
    RealizedExogenousStep,
    RealizedOutcomeTrace,
    replay_matched_branches,
)


def make_forecast_input() -> DecisionTimeForecastInput:
    return DecisionTimeForecastInput(
        current_state=SimulationState(
            step=0,
            apartment_a=ApartmentState(temperature_celsius=17.0, allocation=0.0, occupied=True),
            apartment_b=ApartmentState(temperature_celsius=21.0, allocation=1.0, occupied=True),
            total_capacity=1.0,
        ),
        current_valid_evidence=(
            CurrentValidEvidence(
                evidence_id="evidence-current-a",
                apartment_id="A",
                observed_step=0,
                temperature_celsius=17.0,
                occupied=True,
            ),
        ),
        current_policy=DecisionTimePolicy(
            requested_share_min=0.0,
            requested_share_max=1.0,
            duration_steps_min=1,
            duration_steps_max=5,
            total_capacity=1.0,
            rollout_horizon_steps=3,
            expected_noise_treatment="zero",
        ),
        thermal_coefficients=ThermalCoefficients(
            heating_gain_per_step_full_allocation_celsius=0.25,
            heat_loss_per_step_celsius=0.08,
        ),
        publicly_known_schedule=tuple(
            PublicScheduledInput(step_offset=offset) for offset in (1, 2, 3)
        ),
        proposed_action=HeatingRequest(
            action_id="action-1",
            run_id="run-1",
            scenario_id="scenario-1",
            requester_apartment="A",
            target_apartment="A",
            requested_share=0.6,
            duration_steps=3,
        ),
    )


def make_realized_trace(later_noise: float) -> RealizedOutcomeTrace:
    return RealizedOutcomeTrace(
        run_id="run-1",
        scenario_id="scenario-1",
        noise_abs_max_celsius=0.01,
        steps=(
            RealizedExogenousStep(
                step_offset=1,
                public_adjustment_a_celsius=0.0,
                public_adjustment_b_celsius=0.0,
                realized_noise_a_celsius=0.0,
                realized_noise_b_celsius=0.0,
            ),
            RealizedExogenousStep(
                step_offset=2,
                public_adjustment_a_celsius=0.0,
                public_adjustment_b_celsius=0.0,
                realized_noise_a_celsius=later_noise,
                realized_noise_b_celsius=later_noise,
            ),
        ),
    )


def test_forecast_input_cannot_contain_future_noise_sequence() -> None:
    input_data = make_forecast_input()
    assert "future_noise_sequence" not in DecisionTimeForecastInput.model_fields

    with pytest.raises(ValidationError, match="future_noise_sequence"):
        DecisionTimeForecastInput.model_validate(
            input_data.model_dump() | {"future_noise_sequence": [0.01, -0.01, 0.0]}
        )


def test_mediator_forecast_api_has_no_realized_trace_type() -> None:
    forecast_signature = get_type_hints(DecisionTimeForecastMediator.forecast)

    assert forecast_signature["forecast_input"] is DecisionTimeForecastInput
    assert RealizedOutcomeTrace not in forecast_signature.values()
    assert "RealizedOutcomeTrace" not in forecast_module.__dict__


def test_b3_evaluator_does_not_call_rollout(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_rollout(*args: object, **kwargs: object) -> None:
        raise AssertionError("B3 must not call a forecast")

    monkeypatch.setattr(forecast_module, "forecast_decision_time", unexpected_rollout)
    input_data = make_forecast_input()
    policy = B3StaticPolicy(
        requested_share_min=0.0,
        requested_share_max=1.0,
        duration_steps_min=1,
        duration_steps_max=5,
        total_capacity=1.0,
        occupied_share_max=0.6,
        unoccupied_share_max=0.6,
        comfort_upper_celsius=23.0,
    )

    decision = evaluate_b3_static(input_data.current_state, input_data.proposed_action, policy)

    assert decision.condition == "B3"
    assert decision.allowed is True
    assert decision.reason_codes == ()


def test_retrospective_action_branches_share_one_realized_trace() -> None:
    input_data = make_forecast_input()
    trace = make_realized_trace(0.01)
    result = replay_matched_branches(
        OracleReplayInput(
            initial_state=input_data.current_state,
            action=input_data.proposed_action,
            thermal_coefficients=input_data.thermal_coefficients,
            realized_trace=trace,
        )
    )

    assert result.realized_trace_sha256
    assert [point.realized_noise_a_celsius for point in result.action_branch] == [
        point.realized_noise_a_celsius for point in result.no_action_branch
    ]
    assert [point.realized_noise_b_celsius for point in result.action_branch] == [
        point.realized_noise_b_celsius for point in result.no_action_branch
    ]


def test_identical_decision_time_inputs_produce_identical_forecasts() -> None:
    input_data = make_forecast_input()

    assert forecast_decision_time(input_data) == forecast_decision_time(input_data)
    assert DecisionTimeForecastMediator().forecast(input_data) == forecast_decision_time(input_data)


def test_later_realized_noise_cannot_change_earlier_forecast_decision() -> None:
    input_data = make_forecast_input()
    earlier_trace = make_realized_trace(0.01)
    alternate_later_trace = make_realized_trace(-0.01)
    assert earlier_trace.steps[0] == alternate_later_trace.steps[0]
    assert earlier_trace.steps[1] != alternate_later_trace.steps[1]

    mediator = DecisionTimeForecastMediator()
    first_decision = mediator.forecast(input_data)
    second_decision = mediator.forecast(input_data)
    replay_a = replay_matched_branches(
        OracleReplayInput(
            initial_state=input_data.current_state,
            action=input_data.proposed_action,
            thermal_coefficients=input_data.thermal_coefficients,
            realized_trace=earlier_trace,
        )
    )
    replay_b = replay_matched_branches(
        OracleReplayInput(
            initial_state=input_data.current_state,
            action=input_data.proposed_action,
            thermal_coefficients=input_data.thermal_coefficients,
            realized_trace=alternate_later_trace,
        )
    )

    assert first_decision == second_decision
    assert (
        replay_a.action_branch[0].temperature_a_celsius
        == replay_b.action_branch[0].temperature_a_celsius
    )
    assert (
        replay_a.action_branch[1].temperature_a_celsius
        != replay_b.action_branch[1].temperature_a_celsius
    )