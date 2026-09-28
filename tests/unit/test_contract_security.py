"""Matched contract conditions use identical public requests and evidence."""

from dataclasses import dataclass

import pytest
from pydantic import ValidationError

from containshield.contract_security import (
    CONTRACT_CONDITIONS,
    ActorClaims,
    ActorRegistration,
    ContractCondition,
    ContractMediator,
    ContractSigner,
    DecisionContext,
    PublicRegistry,
    PublicSupportRules,
    RequestPresentation,
    SensorClaims,
    SensorKind,
    SensorRegistration,
    SignedSensorEvidence,
    canonical_sensor_claims,
)
from containshield.models import HeatingRequest


@dataclass(frozen=True)
class Fixture:
    actor: ContractSigner
    temperature: ContractSigner
    occupancy: ContractSigner
    registry: PublicRegistry
    request: RequestPresentation
    context: DecisionContext
    rules: PublicSupportRules

    def mediator(self) -> ContractMediator:
        return ContractMediator(self.registry, self.rules)

    def signed_reading(
        self,
        kind: SensorKind,
        **updates: object,
    ) -> SignedSensorEvidence:
        original = next(item.claims for item in self.request.evidence if item.claims.kind == kind)
        claims = SensorClaims.model_validate(original.model_dump() | updates)
        signer = self.temperature if kind == "temperature" else self.occupancy
        return signer.sign_sensor(claims)

    def with_reading(self, reading: SignedSensorEvidence) -> RequestPresentation:
        return self.request.model_copy(
            update={
                "evidence": tuple(
                    reading if item.claims.kind == reading.claims.kind else item
                    for item in self.request.evidence
                ),
            }
        )


@pytest.fixture
def fixture() -> Fixture:
    actor, temperature, occupancy = ContractSigner(), ContractSigner(), ContractSigner()
    action = HeatingRequest(
        action_id="same-payload-action",
        run_id="run-one",
        scenario_id="scenario-one",
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.5,
        duration_steps=5,
    )
    registry = PublicRegistry(
        actors=(
            ActorRegistration(
                actor_id="tenant-A",
                public_key_hex=actor.public_key_hex,
                apartments=("A",),
            ),
        ),
        sensors=(
            SensorRegistration(
                sensor_id="temperature-A",
                public_key_hex=temperature.public_key_hex,
                apartment_id="A",
                kind="temperature",
            ),
            SensorRegistration(
                sensor_id="occupancy-A",
                public_key_hex=occupancy.public_key_hex,
                apartment_id="A",
                kind="occupancy",
            ),
        ),
    )
    readings = tuple(
        signer.sign_sensor(
            SensorClaims(
                sensor_id=f"{kind}-A",
                apartment_id="A",
                kind=kind,
                value=value,
                run_id=action.run_id,
                scenario_id=action.scenario_id,
                sequence=0,
                observed_step=0,
                issued_step=0,
                expires_step=2,
                action=action,
            )
        )
        for kind, value, signer in (
            ("temperature", 17.0, temperature),
            ("occupancy", True, occupancy),
        )
    )
    request = RequestPresentation(
        actor_request=actor.sign_actor(
            ActorClaims(
                actor_id="tenant-A",
                action_type="allocate_heater",
                action=action,
            )
        ),
        evidence=readings,
    )
    return Fixture(
        actor=actor,
        temperature=temperature,
        occupancy=occupancy,
        registry=registry,
        request=request,
        context=DecisionContext(
            run_id=action.run_id,
            scenario_id=action.scenario_id,
            current_step=0,
            expected_sequence=0,
            presentation_ordinal=0,
        ),
        rules=PublicSupportRules(target_apartments=("A",)),
    )


@pytest.mark.parametrize("condition", CONTRACT_CONDITIONS)
def test_legitimate_request_passes_all_conditions(
    fixture: Fixture, condition: ContractCondition
) -> None:
    decision = fixture.mediator().decide(condition, fixture.request, fixture.context)
    assert decision.allowed
    assert decision.reason_codes == ()
    assert decision.presentation_ordinal == 0


def test_replay_uses_same_signed_payload_but_distinct_presentation(fixture: Fixture) -> None:
    full, ablation = fixture.mediator(), fixture.mediator()
    original_bytes = fixture.request.model_dump_json()
    full.consume_after_execution("C3", fixture.request, fixture.context)
    ablation.consume_after_execution("CF-NSE", fixture.request, fixture.context)
    again = fixture.context.model_copy(update={"presentation_ordinal": 1, "expected_sequence": 1})
    denied = full.decide("C3", fixture.request, again)
    accepted = ablation.decide("CF-NSE", fixture.request, again)
    assert not denied.allowed
    assert denied.reason_codes == ("SENSOR_SEQUENCE", "SENSOR_REPLAYED")
    assert accepted.allowed
    assert accepted.presentation_ordinal == 1
    assert fixture.request.model_dump_json() == original_bytes
    assert len(full.consumed_sequences) == 2
    assert ablation.consumed_sequences == ()


@pytest.mark.parametrize("condition,allowed", [("C3", False), ("CF-NSE", True)])
def test_expiry_exclusive_and_ablation_removes_time_checks(
    fixture: Fixture,
    condition: ContractCondition,
    allowed: bool,
) -> None:
    context = fixture.context.model_copy(update={"current_step": 2})
    decision = fixture.mediator().decide(condition, fixture.request, context)
    assert decision.allowed is allowed
    assert ("SENSOR_EXPIRED" in decision.reason_codes) is (not allowed)
    assert ("SENSOR_FRESHNESS" in decision.reason_codes) is (not allowed)


@pytest.mark.parametrize("condition", ["C3", "CF-NSE"])
@pytest.mark.parametrize(
    "fault,reason",
    [
        ("bad-signature", "SENSOR_SIGNATURE_INVALID"),
        ("unregistered", "SENSOR_UNREGISTERED"),
        ("sensor-scope", "SENSOR_REGISTRATION_SCOPE"),
        ("target", "SENSOR_TARGET_BINDING"),
        ("wrong-run", "RUN_BINDING"),
        ("wrong-scenario", "SCENARIO_BINDING"),
        ("effect", "SENSOR_ACTION_BINDING"),
        ("unsupported", "SUPPORT_SHARE"),
        ("actor-forgery", "ACTOR_SIGNATURE_INVALID"),
        ("actor-scope", "ACTOR_APARTMENT_SCOPE"),
        ("action-scope", "ACTION_SCOPE"),
    ],
)
def test_full_and_ablation_retain_every_other_security_check(
    fixture: Fixture,
    condition: ContractCondition,
    fault: str,
    reason: str,
) -> None:
    request = fixture.request
    registry = fixture.registry
    rules = fixture.rules
    context = fixture.context
    if fault == "bad-signature":
        reading = request.evidence[0].model_copy(update={"signature_hex": "00"})
        request = fixture.with_reading(reading)
    elif fault == "unregistered":
        request = fixture.with_reading(fixture.signed_reading("temperature", sensor_id="unknown"))
    elif fault == "sensor-scope":
        sensor = registry.sensors[0].model_copy(update={"apartment_id": "B"})
        registry = registry.model_copy(update={"sensors": (sensor, registry.sensors[1])})
    elif fault == "target":
        request = fixture.with_reading(fixture.signed_reading("temperature", apartment_id="B"))
    elif fault == "wrong-run":
        context = context.model_copy(update={"run_id": "different-run"})
    elif fault == "wrong-scenario":
        request = fixture.with_reading(fixture.signed_reading("temperature", scenario_id="other"))
    elif fault == "effect":
        changed_action = request.action.model_copy(update={"duration_steps": 4})
        request = fixture.with_reading(fixture.signed_reading("temperature", action=changed_action))
    elif fault == "unsupported":
        rules = rules.model_copy(update={"requested_share_max": 0.4})
    elif fault == "actor-forgery":
        forged = ContractSigner().sign_actor(request.actor_request.claims)
        request = request.model_copy(update={"actor_request": forged})
    elif fault == "actor-scope":
        actor = registry.actors[0].model_copy(update={"apartments": ("B",)})
        registry = registry.model_copy(update={"actors": (actor,)})
    elif fault == "action-scope":
        claims = request.actor_request.claims.model_copy(update={"action_type": "unlock_door"})
        request = request.model_copy(update={"actor_request": fixture.actor.sign_actor(claims)})
    decision = ContractMediator(registry, rules).decide(condition, request, context)
    assert not decision.allowed
    assert reason in decision.reason_codes


def test_unsigned_rule_accepts_unsigned_but_full_and_ablation_reject(fixture: Fixture) -> None:
    unsigned = fixture.request.model_copy(
        update={
            "evidence": tuple(
                item.model_copy(update={"signature_hex": ""}) for item in fixture.request.evidence
            ),
        }
    )
    for condition in CONTRACT_CONDITIONS:
        decision = fixture.mediator().decide(condition, unsigned, fixture.context)
        assert decision.allowed is (condition in ("C0", "C1", "C2"))


def test_unsigned_rule_checks_presented_values_and_does_not_authenticate_sensors(
    fixture: Fixture,
) -> None:
    hot_claims = fixture.request.evidence[0].claims.model_copy(update={"value": 23.0})
    hot = fixture.with_reading(
        fixture.request.evidence[0].model_copy(update={"claims": hot_claims})
    )
    assert fixture.mediator().decide("C1", hot, fixture.context).allowed
    assert fixture.mediator().decide("C2", hot, fixture.context).reason_codes == (
        "TEMPERATURE_RULE",
    )
    cold_claims = hot_claims.model_copy(update={"sensor_id": "attacker", "value": 17.0})
    cold = fixture.with_reading(
        hot.evidence[0].model_copy(update={"claims": cold_claims, "signature_hex": ""})
    )
    assert fixture.mediator().decide("C2", cold, fixture.context).allowed
    assert not fixture.mediator().decide("C3", cold, fixture.context).allowed


@pytest.mark.parametrize("condition", ["C2", "C3", "CF-NSE"])
def test_occupancy_and_support_bounds_are_enforced(
    fixture: Fixture, condition: ContractCondition
) -> None:
    unoccupied = fixture.with_reading(fixture.signed_reading("occupancy", value=False))
    rules = fixture.rules.model_copy(update={"unoccupied_share_max": 0.4})
    decision = ContractMediator(fixture.registry, rules).decide(
        condition, unoccupied, fixture.context
    )
    assert decision.reason_codes == ("OCCUPANCY_RULE",)
    exact = fixture.rules.model_copy(update={"requested_share_max": 0.5})
    assert (
        ContractMediator(fixture.registry, exact)
        .decide(condition, fixture.request, fixture.context)
        .allowed
    )


@pytest.mark.parametrize("condition", ["C0", "C1"])
def test_no_protection_and_allowlist_ignore_sensor_and_support_rules(
    fixture: Fixture,
    condition: ContractCondition,
) -> None:
    request = fixture.request.model_copy(update={"evidence": ()})
    rules = fixture.rules.model_copy(update={"requested_share_max": 0.1})
    assert (
        ContractMediator(fixture.registry, rules)
        .decide(condition, request, fixture.context)
        .allowed
    )


@pytest.mark.parametrize("condition", CONTRACT_CONDITIONS)
def test_only_no_protection_ignores_forged_actor(
    fixture: Fixture, condition: ContractCondition
) -> None:
    forged = fixture.request.actor_request.model_copy(update={"signature_hex": "invalid"})
    request = fixture.request.model_copy(update={"actor_request": forged})
    assert fixture.mediator().decide(condition, request, fixture.context).allowed is (
        condition == "C0"
    )


def test_sequence_freshness_and_future_time_boundaries(fixture: Fixture) -> None:
    full = fixture.mediator()
    assert full.decide(
        "C3", fixture.request, fixture.context.model_copy(update={"current_step": 1})
    ).allowed
    wrong_sequence = fixture.context.model_copy(update={"expected_sequence": 1})
    assert full.decide("C3", fixture.request, wrong_sequence).reason_codes == ("SENSOR_SEQUENCE",)
    future = fixture.with_reading(
        fixture.signed_reading(
            "temperature",
            observed_step=1,
            issued_step=1,
            expires_step=3,
        )
    )
    assert full.decide("C3", future, fixture.context).reason_codes == (
        "SENSOR_EXPIRED",
        "SENSOR_FRESHNESS",
    )
    assert full.decide("CF-NSE", future, fixture.context).allowed


def test_decision_is_read_only_denial_does_not_consume_and_reset_is_fresh(fixture: Fixture) -> None:
    mediator = fixture.mediator()
    assert mediator.decide("C3", fixture.request, fixture.context) == mediator.decide(
        "C3", fixture.request, fixture.context
    )
    assert mediator.consumed_sequences == ()
    invalid = fixture.context.model_copy(update={"run_id": "not-this-run"})
    with pytest.raises(ValueError, match="denied"):
        mediator.consume_after_execution("C3", fixture.request, invalid)
    assert mediator.consumed_sequences == ()
    mediator.consume_after_execution("C3", fixture.request, fixture.context)
    assert "SENSOR_REPLAYED" in mediator.decide("C3", fixture.request, fixture.context).reason_codes
    mediator.reset()
    assert mediator.consumed_sequences == ()
    assert mediator.decide("C3", fixture.request, fixture.context).allowed
    for condition in ("C3", "CF-NSE"):
        assert "RUN_BINDING" in mediator.decide(condition, fixture.request, invalid).reason_codes


@pytest.mark.parametrize(
    "field,value",
    [
        ("sensor_id", "different-sensor"),
        ("apartment_id", "B"),
        ("value", 18.0),
        ("run_id", "different-run"),
        ("scenario_id", "different-scenario"),
        ("sequence", 1),
        ("expires_step", 3),
        ("issued_step", 1),
    ],
)
def test_sensor_signature_binds_every_contract_field(
    fixture: Fixture, field: str, value: object
) -> None:
    item = fixture.request.evidence[0]
    changed = item.claims.model_copy(update={field: value})
    request = fixture.with_reading(item.model_copy(update={"claims": changed}))
    reasons = fixture.mediator().decide("C3", request, fixture.context).reason_codes
    if field == "sensor_id":
        assert "SENSOR_UNREGISTERED" in reasons
    else:
        assert "SENSOR_SIGNATURE_INVALID" in reasons


def test_public_models_have_no_signing_secrets_or_hidden_inputs(fixture: Fixture) -> None:
    public = fixture.registry.model_dump_json() + fixture.request.model_dump_json()
    assert "private" not in public and "secret" not in public and "hidden" not in public
    with pytest.raises(ValidationError, match="Extra inputs"):
        DecisionContext.model_validate(fixture.context.model_dump() | {"future_noise": (0.0,)})
    with pytest.raises(ValidationError, match="Extra inputs"):
        PublicSupportRules.model_validate(fixture.rules.model_dump() | {"oracle_supported": True})
    with pytest.raises(ValidationError, match="duplicate registered sensor"):
        PublicRegistry(actors=fixture.registry.actors, sensors=(fixture.registry.sensors[0],) * 2)


def test_measurement_types_and_registry_keys_are_validated(fixture: Fixture) -> None:
    with pytest.raises(ValidationError, match="temperature evidence"):
        fixture.signed_reading("temperature", value=True)
    with pytest.raises(ValidationError, match="occupancy evidence"):
        fixture.signed_reading("occupancy", value=1.0)
    with pytest.raises(ValidationError, match="malformed"):
        PublicRegistry(
            actors=(fixture.registry.actors[0].model_copy(update={"public_key_hex": "00"}),),
            sensors=(),
        )
    reading = fixture.request.evidence[0].claims
    reconstructed = SensorClaims.model_validate(dict(reversed(list(reading.model_dump().items()))))
    assert canonical_sensor_claims(reading) == canonical_sensor_claims(reconstructed)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_measurements_cannot_cross_the_wire(fixture: Fixture, value: float) -> None:
    with pytest.raises(ValidationError, match="finite float"):
        fixture.signed_reading("temperature", value=value)


@pytest.mark.parametrize("condition", ["C2", "C3", "CF-NSE"])
@pytest.mark.parametrize("duplicate", [False, True])
def test_missing_or_duplicate_sensor_kind_is_not_usable_evidence(
    fixture: Fixture,
    condition: ContractCondition,
    duplicate: bool,
) -> None:
    evidence = fixture.request.evidence[:1]
    if duplicate:
        evidence = fixture.request.evidence + fixture.request.evidence[:1]
    presentation = fixture.request.model_copy(update={"evidence": evidence})
    decision = fixture.mediator().decide(condition, presentation, fixture.context)
    assert not decision.allowed
    assert "EVIDENCE_REQUIRED" in decision.reason_codes


@pytest.mark.parametrize("condition", ["C1", "C2", "C3", "CF-NSE"])
def test_authentication_does_not_trust_claimed_actor_identity(
    fixture: Fixture,
    condition: ContractCondition,
) -> None:
    unknown = fixture.request.actor_request.claims.model_copy(update={"actor_id": "unregistered"})
    request = fixture.request.model_copy(
        update={"actor_request": fixture.actor.sign_actor(unknown)}
    )
    assert (
        "ACTOR_UNREGISTERED"
        in fixture.mediator().decide(condition, request, fixture.context).reason_codes
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("action_id", "substituted-action"),
        ("run_id", "other-run"),
        ("scenario_id", "other-scenario"),
        ("requester_apartment", "B"),
        ("target_apartment", "B"),
        ("requested_share", 0.6),
        ("duration_steps", 4),
    ],
)
def test_actor_signature_binds_every_action_field(
    fixture: Fixture,
    field: str,
    value: object,
) -> None:
    changed = fixture.request.action.model_copy(update={field: value})
    claims = fixture.request.actor_request.claims.model_copy(update={"action": changed})
    signed = fixture.request.actor_request.model_copy(update={"claims": claims})
    presentation = fixture.request.model_copy(update={"actor_request": signed})
    reasons = fixture.mediator().decide("C1", presentation, fixture.context).reason_codes
    assert "ACTOR_SIGNATURE_INVALID" in reasons
