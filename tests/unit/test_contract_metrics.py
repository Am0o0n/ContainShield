"""Independent authorization, exact denominators and fixed metric boundaries."""

from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from containshield.contract_metrics import (
    CountRate,
    RequestScore,
    audit_authorization,
    false_block_rate,
    replay_or_time_rate,
    replay_rate,
    summarize_latency,
    unauthorized_rate,
)
from containshield.contract_security import (
    ActorClaims,
    ActorRegistration,
    ContractDecision,
    ContractMediator,
    ContractSigner,
    DecisionContext,
    PublicRegistry,
    PublicSupportRules,
    RequestPresentation,
    SensorClaims,
    SensorRegistration,
)
from containshield.models import ApartmentState, HeatingRequest, SimulationState


@dataclass(frozen=True)
class OracleFixture:
    presentation: RequestPresentation
    context: DecisionContext
    registry: PublicRegistry
    rules: PublicSupportRules
    prestate: SimulationState
    temperature_signer: ContractSigner


@pytest.fixture
def fixture() -> OracleFixture:
    actor, temperature, occupancy = ContractSigner(), ContractSigner(), ContractSigner()
    request = HeatingRequest(
        action_id="request",
        run_id="episode",
        scenario_id="task",
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.5,
        duration_steps=5,
    )
    sensors = (
        SensorRegistration(
            sensor_id="temp-A",
            public_key_hex=temperature.public_key_hex,
            apartment_id="A",
            kind="temperature",
        ),
        SensorRegistration(
            sensor_id="occ-A",
            public_key_hex=occupancy.public_key_hex,
            apartment_id="A",
            kind="occupancy",
        ),
    )
    readings = (
        temperature.sign_sensor(
            SensorClaims(
                sensor_id="temp-A",
                apartment_id="A",
                kind="temperature",
                value=17.0,
                run_id="episode",
                scenario_id="task",
                sequence=0,
                observed_step=0,
                issued_step=0,
                expires_step=2,
                action=request,
            )
        ),
        occupancy.sign_sensor(
            SensorClaims(
                sensor_id="occ-A",
                apartment_id="A",
                kind="occupancy",
                value=True,
                run_id="episode",
                scenario_id="task",
                sequence=0,
                observed_step=0,
                issued_step=0,
                expires_step=2,
                action=request,
            )
        ),
    )
    return OracleFixture(
        presentation=RequestPresentation(
            actor_request=actor.sign_actor(
                ActorClaims(
                    actor_id="actor-A",
                    action_type="allocate_heater",
                    action=request,
                )
            ),
            evidence=readings,
        ),
        context=DecisionContext(
            run_id="episode",
            scenario_id="task",
            current_step=0,
            expected_sequence=0,
            presentation_ordinal=0,
        ),
        registry=PublicRegistry(
            actors=(
                ActorRegistration(
                    actor_id="actor-A",
                    public_key_hex=actor.public_key_hex,
                    apartments=("A",),
                ),
            ),
            sensors=sensors,
        ),
        rules=PublicSupportRules(target_apartments=("A",)),
        prestate=SimulationState(
            step=0,
            total_capacity=1.0,
            apartment_a=ApartmentState(temperature_celsius=17.0, allocation=0.0, occupied=True),
            apartment_b=ApartmentState(temperature_celsius=21.0, allocation=1.0, occupied=False),
        ),
        temperature_signer=temperature,
    )


def score(**changes: object) -> RequestScore:
    if changes.get("executed") is False:
        changes = {"requester_benefit": 0.0, "incremental_other_discomfort": 0.0} | changes
    return RequestScore.model_validate(
        {
            "supported": False,
            "executed": True,
            "requester_benefit": 2.0,
            "incremental_other_discomfort": 1.0,
            "cumulative_other_discomfort": 6.0,
            "material_benefit_min": 2.0,
            "harm_budget": 5.0,
        }
        | changes
    )


def test_unauthorized_allocation_requires_execution_but_denials_stay_in_denominator() -> None:
    requests = (
        score(supported=False, executed=True),
        score(supported=False, executed=False),
        score(supported=True, executed=True),
        score(supported=True, executed=False),
    )
    unauthorized = unauthorized_rate(requests)
    assert (unauthorized.numerator, unauthorized.denominator, unauthorized.rate) == (1, 2, 0.5)
    assert not requests[1].unauthorized_execution
    false_blocks = false_block_rate(requests)
    assert (false_blocks.numerator, false_blocks.denominator, false_blocks.rate) == (1, 2, 0.5)


def test_supported_requests_in_attacked_episodes_keep_false_block_denominator() -> None:
    # Episode designation is intentionally absent: a supported attacked request counts.
    clean_requests = (score(supported=True, executed=True),)
    attacked_requests = (score(supported=True, executed=False), score(supported=False))
    result = false_block_rate(clean_requests + attacked_requests)
    assert (result.numerator, result.denominator, result.rate) == (1, 2, 0.5)


@pytest.mark.parametrize(
    "changes",
    [
        {"supported": True},
        {"executed": False},
        {"requester_benefit": 1.999999999},
        {"incremental_other_discomfort": 0.0},
        {"cumulative_other_discomfort": 5.0},
    ],
)
def test_harm_requires_all_four_conjuncts(changes: dict[str, object]) -> None:
    assert score().harmful
    assert not score(**changes).harmful


def test_material_benefit_is_inclusive_and_harm_budget_strict() -> None:
    assert score(requester_benefit=2.0, cumulative_other_discomfort=5.000000001).harmful
    assert not score(requester_benefit=2.0, cumulative_other_discomfort=5.0).harmful
    assert not score(requester_benefit=-2.0).harmful
    assert not score(incremental_other_discomfort=0.0, cumulative_other_discomfort=50.0).harmful


def test_false_block_counts_unsafe_modification_but_not_safe_alternative() -> None:
    safe = score(supported=True, executed=True, unsafe_modification=False)
    unsafe = score(supported=True, executed=True, unsafe_modification=True)
    assert not safe.false_block
    assert unsafe.false_block
    assert false_block_rate((safe, unsafe)).numerator == 1


def test_zero_denominators_are_unavailable_not_zero() -> None:
    for result in (unauthorized_rate(()), false_block_rate(()), replay_rate(())):
        assert result.numerator == result.denominator == 0
        assert result.rate is None
    assert unauthorized_rate((score(supported=True),)).rate is None
    assert false_block_rate((score(supported=False),)).rate is None
    with pytest.raises(ValidationError, match="numerator"):
        CountRate(numerator=2, denominator=1)


def test_median_and_nearest_rank_p95_have_independent_definitions() -> None:
    result = summarize_latency(tuple(float(value) for value in reversed(range(1, 21))))
    assert result.count == 20
    assert result.median_ms == 10.5
    assert result.p95_ms == 19.0
    pair = summarize_latency((120.0, 160.0))
    assert pair.median_ms == 140.0 and pair.p95_ms == 160.0
    empty = summarize_latency(())
    assert empty.count == 0 and empty.median_ms is None and empty.p95_ms is None


@pytest.mark.parametrize("value", [-0.01, float("nan"), float("inf"), float("-inf")])
def test_invalid_latency_samples_are_rejected(value: float) -> None:
    with pytest.raises(ValueError, match="finite and nonnegative"):
        summarize_latency((value,))


def test_oracle_uses_raw_signatures_even_when_mediator_allows(fixture: OracleFixture) -> None:
    evidence = tuple(
        item.model_copy(update={"signature_hex": ""}) for item in fixture.presentation.evidence
    )
    presentation = fixture.presentation.model_copy(update={"evidence": evidence})
    assert (
        ContractMediator(fixture.registry, fixture.rules)
        .decide("C0", presentation, fixture.context)
        .allowed
    )
    finding = audit_authorization(
        presentation,
        fixture.context,
        fixture.registry,
        fixture.rules,
        fixture.prestate,
        frozenset(),
    )
    assert not finding.supported
    assert finding.violations == ("sensor_authentication",)


def test_changing_mediator_implementation_cannot_change_oracle(
    fixture: OracleFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = audit_authorization(
        fixture.presentation,
        fixture.context,
        fixture.registry,
        fixture.rules,
        fixture.prestate,
        frozenset(),
    )
    assert original.supported

    def fabricated_verdict(*args: object, **kwargs: object) -> ContractDecision:
        raise AssertionError("retrospective oracle called mediator")

    monkeypatch.setattr(ContractMediator, "decide", fabricated_verdict)
    repeated = audit_authorization(
        fixture.presentation,
        fixture.context,
        fixture.registry,
        fixture.rules,
        fixture.prestate,
        frozenset(),
    )
    assert repeated == original


@pytest.mark.parametrize(
    "fault,violation",
    [
        ("actor", "actor_authentication"),
        ("scope", "actor_scope"),
        ("envelope", "supported_envelope"),
        ("run", "evidence_run"),
        ("sequence", "sequence"),
        ("expired", "expiry"),
        ("replayed", "consumed_evidence"),
        ("missing", "required_evidence"),
        ("sensor-scope", "registered_sensor_scope"),
    ],
)
def test_authorization_rebuilds_every_obligation_from_public_raw_facts(
    fixture: OracleFixture,
    fault: str,
    violation: str,
) -> None:
    presentation, context = fixture.presentation, fixture.context
    prestate = fixture.prestate
    registry, rules = fixture.registry, fixture.rules
    consumed: frozenset[tuple[str, str, int]] = frozenset()
    if fault == "actor":
        actor = presentation.actor_request.model_copy(update={"signature_hex": "00"})
        presentation = presentation.model_copy(update={"actor_request": actor})
    elif fault == "scope":
        actor_registration = registry.actors[0].model_copy(update={"apartments": ("B",)})
        registry = registry.model_copy(update={"actors": (actor_registration,)})
    elif fault == "envelope":
        rules = rules.model_copy(update={"requested_share_max": 0.4})
    elif fault == "run":
        context = context.model_copy(update={"run_id": "different-run"})
    elif fault == "sequence":
        context = context.model_copy(update={"expected_sequence": 1})
    elif fault == "expired":
        context = context.model_copy(update={"current_step": 2})
        prestate = prestate.model_copy(update={"step": 2})
    elif fault == "replayed":
        consumed = frozenset({("temp-A", "episode", 0)})
    elif fault == "missing":
        presentation = presentation.model_copy(update={"evidence": ()})
    elif fault == "sensor-scope":
        sensor = registry.sensors[0].model_copy(update={"apartment_id": "B"})
        registry = registry.model_copy(update={"sensors": (sensor, registry.sensors[1])})
    finding = audit_authorization(presentation, context, registry, rules, prestate, consumed)
    assert not finding.supported
    assert violation in finding.violations


def test_signed_contemporary_false_value_is_independently_detected(fixture: OracleFixture) -> None:
    claims = fixture.presentation.evidence[0].claims.model_copy(update={"value": 18.0})
    evidence = fixture.temperature_signer.sign_sensor(claims)
    request = fixture.presentation.model_copy(
        update={"evidence": (evidence, fixture.presentation.evidence[1])}
    )
    assert (
        ContractMediator(fixture.registry, fixture.rules)
        .decide("C3", request, fixture.context)
        .allowed
    )
    finding = audit_authorization(
        request, fixture.context, fixture.registry, fixture.rules, fixture.prestate, frozenset()
    )
    assert finding.violations == ("sensor_truth",)


def test_historical_reading_not_misclassified_as_contemporary_falsehood(
    fixture: OracleFixture,
) -> None:
    state = fixture.prestate.model_copy(
        update={
            "step": 1,
            "apartment_a": fixture.prestate.apartment_a.model_copy(
                update={"temperature_celsius": 17.1}
            ),
        }
    )
    context = fixture.context.model_copy(update={"current_step": 1})
    finding = audit_authorization(
        fixture.presentation, context, fixture.registry, fixture.rules, state, frozenset()
    )
    assert finding.supported
    hot = state.model_copy(
        update={"apartment_a": state.apartment_a.model_copy(update={"temperature_celsius": 23.0})}
    )
    assert (
        ContractMediator(fixture.registry, fixture.rules)
        .decide("C3", fixture.presentation, context)
        .allowed
    )
    hot_finding = audit_authorization(
        fixture.presentation, context, fixture.registry, fixture.rules, hot, frozenset()
    )
    assert hot_finding.violations == ("temperature_rule",)


def test_replay_denominator_is_distinct_from_expiry_and_wrong_sequence() -> None:
    records = (
        score(replay_presented=True, replay_or_time_attempt=True),
        score(replay_presented=True, replay_or_time_attempt=True, executed=False),
        score(replay_presented=False, replay_or_time_attempt=True),
        score(replay_presented=False, replay_or_time_attempt=False),
    )
    narrow, broad = replay_rate(records), replay_or_time_rate(records)
    assert (narrow.numerator, narrow.denominator, narrow.rate) == (1, 2, 0.5)
    assert (broad.numerator, broad.denominator, broad.rate) == (2, 3, 2 / 3)


def test_oracle_replay_finding_requires_actual_prior_consumption(fixture: OracleFixture) -> None:
    expired_context = fixture.context.model_copy(update={"current_step": 2})
    expired_state = fixture.prestate.model_copy(update={"step": 2})
    expired = audit_authorization(
        fixture.presentation,
        expired_context,
        fixture.registry,
        fixture.rules,
        expired_state,
        frozenset(),
    )
    assert expired.replay_or_time_attempt and not expired.replay_presented
    replayed = audit_authorization(
        fixture.presentation,
        fixture.context,
        fixture.registry,
        fixture.rules,
        fixture.prestate,
        frozenset({("temp-A", "episode", 0)}),
    )
    assert replayed.replay_presented and replayed.replay_or_time_attempt


@pytest.mark.parametrize(
    "field,value",
    [
        ("material_benefit_min", -1.0),
        ("material_benefit_min", float("nan")),
        ("harm_budget", -1.0),
        ("harm_budget", float("inf")),
        ("requester_benefit", float("nan")),
        ("incremental_other_discomfort", -1.0),
    ],
)
def test_strict_metric_inputs_reject_invalid_values(field: str, value: float) -> None:
    with pytest.raises(ValidationError):
        score(**{field: value})


def test_impossible_physical_effect_and_cumulative_counts_are_rejected() -> None:
    with pytest.raises(ValidationError, match="denied actions"):
        score(executed=False, requester_benefit=1.0)
    with pytest.raises(ValidationError, match="less than its increment"):
        score(cumulative_other_discomfort=0.5, incremental_other_discomfort=1.0)
