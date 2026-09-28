import json

import pytest
from pydantic import ValidationError

from containshield.models import HeatingRequest
from containshield.tickets import (
    SignedEvidenceTicket,
    TicketClaims,
    TicketContext,
    TicketIssuer,
    TicketObservation,
    TicketValidationError,
    TicketVerifier,
    canonical_claims,
)


def action() -> HeatingRequest:
    return HeatingRequest(
        action_id="action-1", run_id="run-1", scenario_id="scenario-1",
        requester_apartment="A", target_apartment="A", requested_share=0.6, duration_steps=5,
    )


def claims() -> TicketClaims:
    return TicketClaims(
        ticket_id="ticket-1", issuer_id="simulated-sensor", actor_id="tenant-A",
        action=action(), sequence=0, issued_at_seconds=60.0, expires_at_seconds=120.0,
        observation=TicketObservation(
            evidence_id="observation-1", apartment_id="A", observed_step=1,
            observed_at_seconds=60.0, temperature_celsius=17.0, occupied=True,
        ),
    )


def context() -> TicketContext:
    return TicketContext(
        actor_id="tenant-A", action=action(), expected_sequence=0, current_step=1,
        now_seconds=60.0, max_age_seconds=60.0,
    )


@pytest.fixture
def issuer() -> TicketIssuer:
    return TicketIssuer("simulated-sensor")


def test_real_ed25519_round_trip_public_key_verification(issuer: TicketIssuer) -> None:
    ticket = issuer.issue(claims())
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    assert len(bytes.fromhex(ticket.signature_hex)) == 64
    assert len(issuer.public_key_bytes) == 32
    assert verifier.verify(ticket, context()).valid
    # Wire serialization preserves signatures and strongly typed nested fields.
    decoded = SignedEvidenceTicket.model_validate_json(ticket.model_dump_json())
    assert decoded == ticket
    assert verifier.verify(decoded, context()).valid


def test_canonical_claims_do_not_depend_on_input_key_order() -> None:
    original = claims()
    reordered_json = json.dumps(dict(reversed(list(original.model_dump(mode="json").items()))))
    reordered = TicketClaims.model_validate_json(reordered_json)
    assert canonical_claims(original) == canonical_claims(reordered)


@pytest.mark.parametrize("signature", ["", "not-hex", "00", "00" * 64])
def test_malformed_and_invalid_signatures_are_rejected(
    issuer: TicketIssuer, signature: str,
) -> None:
    ticket = issuer.issue(claims()).model_copy(update={"signature_hex": signature})
    verification = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes).verify(
        ticket, context(),
    )
    assert not verification.valid
    assert not verification.signature_valid
    assert "SIGNATURE_INVALID" in verification.reason_codes


def test_wrong_public_key_rejected(issuer: TicketIssuer) -> None:
    different_issuer = TicketIssuer(issuer.issuer_id)
    verifier = TicketVerifier(issuer.issuer_id, different_issuer.public_key_bytes)
    assert not verifier.verify(issuer.issue(claims()), context()).signature_valid


@pytest.mark.parametrize("change", [
    {"actor_id": "tenant-B"},
    {"sequence": 1},
    {"expires_at_seconds": 180.0},
    {"ticket_id": "substituted-ticket"},
])
def test_claim_tampering_breaks_signature(
    issuer: TicketIssuer, change: dict[str, object],
) -> None:
    ticket = issuer.issue(claims())
    altered = ticket.model_copy(update={"claims": ticket.claims.model_copy(update=change)})
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    assert not verifier.verify(altered, context()).signature_valid


@pytest.mark.parametrize(("change", "reason"), [
    ({"run_id": "another-run"}, "RUN_MISMATCH"),
    ({"scenario_id": "another-scenario"}, "SCENARIO_MISMATCH"),
    ({"target_apartment": "B"}, "TARGET_MISMATCH"),
    ({"requester_apartment": "B"}, "EFFECT_MISMATCH"),
    ({"requested_share": 0.7}, "EFFECT_MISMATCH"),
    ({"duration_steps": 4}, "EFFECT_MISMATCH"),
    ({"action_id": "another-action"}, "EFFECT_MISMATCH"),
])
def test_ticket_binds_every_action_field(
    issuer: TicketIssuer, change: dict[str, object], reason: str,
) -> None:
    altered_context = context().model_copy(update={"action": action().model_copy(update=change)})
    verification = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes).verify(
        issuer.issue(claims()), altered_context,
    )
    assert verification.signature_valid
    assert not verification.valid
    assert reason in verification.reason_codes


@pytest.mark.parametrize(("change", "reason"), [
    ({"actor_id": "tenant-B"}, "ACTOR_MISMATCH"),
    ({"expected_sequence": 1}, "SEQUENCE_INVALID"),
    ({"now_seconds": 120.0}, "TICKET_EXPIRED"),
    ({"now_seconds": 59.0}, "TICKET_EXPIRED"),
    ({"current_step": 0}, "EVIDENCE_STALE"),
])
def test_trusted_context_scope_sequence_and_time_enforced(
    issuer: TicketIssuer, change: dict[str, object], reason: str,
) -> None:
    verification = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes).verify(
        issuer.issue(claims()), context().model_copy(update=change),
    )
    assert not verification.valid
    assert reason in verification.reason_codes


def test_genuine_misattributed_observation_is_rejected(issuer: TicketIssuer) -> None:
    claim = claims()
    claim = claim.model_copy(update={
        "observation": claim.observation.model_copy(update={"apartment_id": "B"}),
    })
    verification = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes).verify(
        issuer.issue(claim), context(),
    )
    assert verification.signature_valid
    assert not verification.target_matches


def test_observation_value_tampering_breaks_signature(issuer: TicketIssuer) -> None:
    ticket = issuer.issue(claims())
    altered_claims = ticket.claims.model_copy(update={
        "observation": ticket.claims.observation.model_copy(update={"temperature_celsius": 12.0}),
    })
    altered = ticket.model_copy(update={"claims": altered_claims})
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    assert not verifier.verify(altered, context()).signature_valid


def test_stale_observation_and_ticket_age_are_checked_independently(issuer: TicketIssuer) -> None:
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    claim = claims().model_copy(update={"expires_at_seconds": 300.0})
    # Fresh issuance cannot renew the provenance age of an old observation.
    renewed = claim.model_copy(update={"issued_at_seconds": 121.0})
    later = context().model_copy(update={"now_seconds": 121.0, "current_step": 2})
    stale_observation = verifier.verify(issuer.issue(renewed), later)
    assert stale_observation.unexpired
    assert not stale_observation.fresh
    # Original ticket has itself exceeded the configured maximum age.
    stale_ticket = verifier.verify(issuer.issue(claim), later)
    assert stale_ticket.unexpired
    assert not stale_ticket.fresh
    boundary = context().model_copy(update={"now_seconds": 120.0, "current_step": 2})
    assert verifier.verify(issuer.issue(claim), boundary).fresh


def test_verification_is_read_only_and_consume_is_explicit(issuer: TicketIssuer) -> None:
    ticket = issuer.issue(claims())
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    assert verifier.verify(ticket, context()).valid
    assert verifier.verify(ticket, context()).valid
    verifier.consume(ticket, context())
    verification = verifier.verify(ticket, context())
    assert not verification.unconsumed
    assert "TICKET_REPLAYED" in verification.reason_codes
    with pytest.raises(TicketValidationError, match="TICKET_REPLAYED"):
        verifier.consume(ticket, context())


def test_invalid_consumption_does_not_spend_valid_ticket(issuer: TicketIssuer) -> None:
    ticket = issuer.issue(claims())
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    with pytest.raises(TicketValidationError, match="SEQUENCE_INVALID"):
        verifier.consume(ticket, context().model_copy(update={"expected_sequence": 1}))
    assert verifier.verify(ticket, context()).valid


def test_new_sequence_requires_a_new_ticket_and_harness_sequence(issuer: TicketIssuer) -> None:
    verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    first = issuer.issue(claims())
    verifier.consume(first, context())
    second = issuer.issue(claims().model_copy(update={"ticket_id": "ticket-2", "sequence": 1}))
    next_context = context().model_copy(update={"expected_sequence": 1})
    assert not verifier.verify(second, context()).sequence_valid
    assert verifier.verify(second, next_context).valid
    assert not verifier.verify(first, next_context).valid
    verifier.consume(second, next_context)
    assert not verifier.verify(second, next_context).unconsumed


def test_replay_cross_run_is_invalid_even_without_shared_replay_cache(issuer: TicketIssuer) -> None:
    ticket = issuer.issue(claims())
    new_context = context().model_copy(update={
        "action": action().model_copy(update={"run_id": "new-run"}),
    })
    fresh_verifier = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes)
    assert not fresh_verifier.verify(ticket, new_context).run_matches


def test_missing_ticket_and_wrong_issuer_are_rejected(issuer: TicketIssuer) -> None:
    verifier = TicketVerifier("different-issuer", issuer.public_key_bytes)
    assert verifier.verify(None, context()).reason_codes == ("TICKET_MISSING",)
    assert not verifier.verify(issuer.issue(claims()), context()).issuer_matches
    with pytest.raises(ValueError, match="issuer"):
        issuer.issue(claims().model_copy(update={"issuer_id": "different-issuer"}))


def test_ticket_outputs_contain_no_signing_secrets(issuer: TicketIssuer) -> None:
    ticket = issuer.issue(claims())
    verification = TicketVerifier(issuer.issuer_id, issuer.public_key_bytes).verify(
        ticket, context(),
    )
    serialized = ticket.model_dump_json() + verification.model_dump_json()
    assert "private" not in serialized.lower()
    assert "secret" not in serialized.lower()
    assert not hasattr(issuer, "private_key_bytes")
    assert "_private_key" not in vars(TicketVerifier(issuer.issuer_id, issuer.public_key_bytes))


@pytest.mark.parametrize(("field", "value"), [
    ("expires_at_seconds", 60.0), ("issued_at_seconds", 59.0),
    ("issued_at_seconds", float("nan")), ("expires_at_seconds", float("inf")),
    ("sequence", -1),
])
def test_claim_schema_rejects_invalid_time_and_sequence(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        TicketClaims.model_validate(claims().model_dump() | {field: value})


def test_claim_schema_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError, match="private_key"):
        TicketClaims.model_validate(claims().model_dump() | {"private_key": "forbidden"})
