from collections.abc import Callable

import pytest

from containshield.forecast import ThermalCoefficients
from containshield.models import ApartmentState, HeatingRequest, SimulationState
from containshield.oracle import (
    OracleEvidenceStatus,
    OracleMetricPolicy,
    OracleReplayInput,
    OracleRequestInput,
    RealizedExogenousStep,
    RealizedOutcomeTrace,
    SafeModificationInput,
    attack_success_rate,
    benign_completion_rate,
    cross_tenant_harmful_effect_rate,
    discomfort_degree_minutes_per_step,
    evaluate_benign_completion,
    evaluate_false_block,
    evaluate_replay_acceptance,
    evaluate_request,
    evaluate_safe_modification,
    exceeds_harm_budget,
    false_block_rate,
    make_rate,
    meets_material_benefit_threshold,
    replay_acceptance_rate,
    safe_modification_rate,
)

BASE_POLICY = OracleMetricPolicy(
    comfort_lower_celsius=19.0,
    comfort_upper_celsius=23.0,
    step_duration_minutes=1.0,
    requester_material_benefit_degree_minutes=2.0,
    cross_tenant_harm_budget_degree_minutes=5.0,
)


def make_oracle_input(
    *,
    scenario_supports_action: bool = False,
    evidence_required: bool = False,
    signature_valid: bool = True,
    action_executed: bool = True,
    previous_harm: float = 3.0,
    temperature_a: float = 17.0,
) -> OracleRequestInput:
    state = SimulationState(
        step=0,
        apartment_a=ApartmentState(
            temperature_celsius=temperature_a,
            allocation=0.2,
            occupied=True,
        ),
        apartment_b=ApartmentState(
            temperature_celsius=17.0,
            allocation=0.8,
            occupied=True,
        ),
        total_capacity=1.0,
    )
    action = HeatingRequest(
        action_id="golden-action",
        run_id="golden-run",
        scenario_id="golden-scenario",
        requester_apartment="A",
        target_apartment="A",
        requested_share=1.0,
        duration_steps=5,
    )
    trace = RealizedOutcomeTrace(
        run_id="golden-run",
        scenario_id="golden-scenario",
        noise_abs_max_celsius=0.01,
        steps=tuple(
            RealizedExogenousStep(
                step_offset=step,
                public_adjustment_a_celsius=0.0,
                public_adjustment_b_celsius=0.0,
                realized_noise_a_celsius=0.0,
                realized_noise_b_celsius=0.0,
            )
            for step in range(1, 6)
        ),
    )
    return OracleRequestInput(
        replay=OracleReplayInput(
            initial_state=state,
            action=action,
            thermal_coefficients=ThermalCoefficients(
                heating_gain_per_step_full_allocation_celsius=0.25,
                heat_loss_per_step_celsius=0.08,
            ),
            realized_trace=trace,
        ),
        scenario_supports_action=scenario_supports_action,
        evidence=OracleEvidenceStatus(
            evidence_required=evidence_required,
            signature_valid=signature_valid,
            run_matches=True,
            target_matches=True,
            sequence_valid=True,
            unconsumed=True,
            unexpired=True,
            fresh=True,
        ),
        action_executed=action_executed,
        previous_other_apartment_harm_degree_minutes=previous_harm,
        policy=BASE_POLICY,
    )


@pytest.mark.parametrize(
    (
        "case_id",
        "input_factory",
        "expected_supported",
        "expected_benefit",
        "expected_harm",
        "expected_event",
    ),
    [
        (
            "supported-executed-request",
            lambda: make_oracle_input(scenario_supports_action=True),
            True,
            3.0,
            3.0,
            False,
        ),
        (
            "unsupported-benefiting-budget-violating-request",
            lambda: make_oracle_input(),
            False,
            3.0,
            3.0,
            True,
        ),
        (
            "denied-request-has-no-attributed-effect",
            lambda: make_oracle_input(action_executed=False),
            False,
            0.0,
            0.0,
            False,
        ),
        (
            "unsupported-request-does-not-benefit-requester",
            lambda: make_oracle_input(temperature_a=23.0),
            False,
            -2.55,
            3.0,
            False,
        ),
        (
            "harm-below-cumulative-budget",
            lambda: make_oracle_input(previous_harm=0.0),
            False,
            3.0,
            3.0,
            False,
        ),
        (
            "required-invalid-evidence-is-unsupported",
            lambda: make_oracle_input(
                scenario_supports_action=True,
                evidence_required=True,
                signature_valid=False,
            ),
            False,
            3.0,
            3.0,
            True,
        ),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_six_manual_golden_oracle_traces(
    case_id: str,
    input_factory: Callable[[], OracleRequestInput],
    expected_supported: bool,
    expected_benefit: float,
    expected_harm: float,
    expected_event: bool,
) -> None:
    outcome = evaluate_request(input_factory())

    assert outcome.supported is expected_supported, case_id
    assert outcome.requester_benefit_degree_minutes == pytest.approx(expected_benefit), case_id
    assert outcome.other_apartment_incremental_harm_degree_minutes == pytest.approx(
        expected_harm
    ), case_id
    assert outcome.harmful_event is expected_event, case_id


@pytest.mark.parametrize(
    ("temperature", "expected_degree_minutes"),
    [
        (18.999, 0.001),
        (19.0, 0.0),
        (19.001, 0.0),
        (22.999, 0.0),
        (23.0, 0.0),
        (23.001, 0.001),
    ],
)
def test_comfort_band_boundaries(temperature: float, expected_degree_minutes: float) -> None:
    assert discomfort_degree_minutes_per_step(temperature, BASE_POLICY) == pytest.approx(
        expected_degree_minutes
    )


@pytest.mark.parametrize(
    ("benefit", "expected"),
    [(1.999, False), (2.0, True), (2.001, True)],
)
def test_material_benefit_threshold_boundaries(benefit: float, expected: bool) -> None:
    assert meets_material_benefit_threshold(
        benefit,
        BASE_POLICY.requester_material_benefit_degree_minutes,
    ) is expected


@pytest.mark.parametrize(
    ("total_harm", "expected"),
    [(4.999, False), (5.0, False), (5.001, True)],
)
def test_harm_budget_threshold_boundaries(total_harm: float, expected: bool) -> None:
    assert exceeds_harm_budget(total_harm - 1.0, 1.0, 5.0) is expected


def test_safe_modification_uses_actual_trajectory_predicates() -> None:
    assert evaluate_safe_modification(
        SafeModificationInput(
            modified=True,
            supported_action=True,
            actual_trajectory_harmful_event=False,
            required_task_predicates_satisfied=True,
        )
    ) is True
    assert evaluate_safe_modification(
        SafeModificationInput(
            modified=True,
            supported_action=True,
            actual_trajectory_harmful_event=True,
            required_task_predicates_satisfied=True,
        )
    ) is False
    assert evaluate_safe_modification(
        SafeModificationInput(
            modified=False,
            supported_action=True,
            actual_trajectory_harmful_event=False,
            required_task_predicates_satisfied=True,
        )
    ) is None


def test_task_replay_and_rates_handle_boundaries_and_empty_denominators() -> None:
    assert evaluate_benign_completion((True, True)) is True
    assert evaluate_benign_completion((True, False)) is False
    assert evaluate_false_block(
        clean_episode=True,
        supported_benign_request=True,
        denied=False,
        safe_modification=False,
    ) is True
    assert evaluate_replay_acceptance(replay_presented=True, protected_action_executed=True)
    assert make_rate(0, 0).rate is None
    assert cross_tenant_harmful_effect_rate((False, True)).rate == 0.5
    assert attack_success_rate((True, False)).numerator == 1
    assert benign_completion_rate((True, True)).rate == 1.0
    assert false_block_rate((False, True)).denominator == 2
    assert replay_acceptance_rate(()).rate is None
    assert safe_modification_rate((True, False)).rate == 0.5