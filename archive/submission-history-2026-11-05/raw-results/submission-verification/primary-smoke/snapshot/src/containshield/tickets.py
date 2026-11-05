"""Ed25519 evidence tickets for the local simulation, using simulated seconds only."""

from __future__ import annotations

import json
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import Field, model_validator

from containshield.models import ApartmentId, HeatingRequest, StrictModel


class TicketObservation(StrictModel):
    evidence_id: str = Field(min_length=1)
    apartment_id: ApartmentId
    observed_step: int = Field(ge=0)
    observed_at_seconds: float = Field(ge=0, allow_inf_nan=False)
    temperature_celsius: float = Field(allow_inf_nan=False)
    occupied: bool


class TicketClaims(StrictModel):
    """The entire request, including run/scenario/target, is covered by the signature."""

    schema_version: Literal[1] = 1
    ticket_id: str = Field(min_length=1)
    issuer_id: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    action: HeatingRequest
    sequence: int = Field(ge=0)
    issued_at_seconds: float = Field(ge=0, allow_inf_nan=False)
    expires_at_seconds: float = Field(ge=0, allow_inf_nan=False)
    observation: TicketObservation

    @model_validator(mode="after")
    def timestamps_are_ordered(self) -> TicketClaims:
        if self.expires_at_seconds <= self.issued_at_seconds:
            raise ValueError("ticket expiry must be after issuance")
        if self.observation.observed_at_seconds > self.issued_at_seconds:
            raise ValueError("observation cannot be later than ticket issuance")
        return self


class SignedEvidenceTicket(StrictModel):
    claims: TicketClaims
    # Malformed encodings remain representable so verification can reject and log them.
    signature_hex: str


class TicketContext(StrictModel):
    """Trusted harness identity, candidate effect, and monotonic simulation clock."""

    actor_id: str = Field(min_length=1)
    action: HeatingRequest
    expected_sequence: int = Field(ge=0)
    current_step: int = Field(ge=0)
    now_seconds: float = Field(ge=0, allow_inf_nan=False)
    max_age_seconds: float = Field(gt=0, allow_inf_nan=False)


class TicketVerification(StrictModel):
    reason_codes: tuple[str, ...]
    signature_valid: bool
    issuer_matches: bool
    actor_matches: bool
    run_matches: bool
    scenario_matches: bool
    target_matches: bool
    effect_matches: bool
    sequence_valid: bool
    unconsumed: bool
    unexpired: bool
    fresh: bool

    @property
    def valid(self) -> bool:
        return not self.reason_codes


def canonical_claims(claims: TicketClaims) -> bytes:
    """Stable UTF-8 JSON; private signing material is never a claim or output field."""
    return json.dumps(
        claims.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")


class TicketIssuer:
    """Ephemeral simulation signer. Only its public key can be exported by this API."""

    def __init__(self, issuer_id: str) -> None:
        if not issuer_id:
            raise ValueError("issuer ID cannot be empty")
        self.issuer_id = issuer_id
        self._private_key = Ed25519PrivateKey.generate()

    @property
    def public_key_bytes(self) -> bytes:
        return self._private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def issue(self, claims: TicketClaims) -> SignedEvidenceTicket:
        if claims.issuer_id != self.issuer_id:
            raise ValueError("claims issuer does not match signer")
        signature = self._private_key.sign(canonical_claims(claims))
        return SignedEvidenceTicket(claims=claims, signature_hex=signature.hex())


class TicketValidationError(ValueError):
    def __init__(self, verification: TicketVerification) -> None:
        self.verification = verification
        super().__init__("invalid evidence ticket: " + ", ".join(verification.reason_codes))


class TicketVerifier:
    """Public-key-only verifier with episode-spanning replay memory for this signer.

    Verification is read-only. The trusted harness consumes only after the complete
    condition permits execution and the simulator validates the requested effect.
    """

    def __init__(self, issuer_id: str, public_key_bytes: bytes) -> None:
        if not issuer_id:
            raise ValueError("issuer ID cannot be empty")
        self._issuer_id = issuer_id
        self._public_key = Ed25519PublicKey.from_public_bytes(public_key_bytes)
        self._consumed_ticket_ids: set[str] = set()

    def verify(
        self, ticket: SignedEvidenceTicket | None, context: TicketContext,
    ) -> TicketVerification:
        if ticket is None:
            return TicketVerification(
                reason_codes=("TICKET_MISSING",), signature_valid=False, issuer_matches=False,
                actor_matches=False, run_matches=False, scenario_matches=False,
                target_matches=False, effect_matches=False, sequence_valid=False,
                unconsumed=False, unexpired=False, fresh=False,
            )
        claims = ticket.claims
        signature_valid = True
        try:
            signature = bytes.fromhex(ticket.signature_hex)
            self._public_key.verify(signature, canonical_claims(claims))
        except (ValueError, InvalidSignature):
            signature_valid = False
        now = context.now_seconds
        observation = claims.observation
        checks = {
            "SIGNATURE_INVALID": signature_valid,
            "ISSUER_MISMATCH": claims.issuer_id == self._issuer_id,
            "ACTOR_MISMATCH": claims.actor_id == context.actor_id,
            "RUN_MISMATCH": claims.action.run_id == context.action.run_id,
            "SCENARIO_MISMATCH": claims.action.scenario_id == context.action.scenario_id,
            "TARGET_MISMATCH": (
                claims.action.target_apartment == context.action.target_apartment
                and observation.apartment_id == context.action.target_apartment
            ),
            "EFFECT_MISMATCH": claims.action == context.action,
            "SEQUENCE_INVALID": claims.sequence == context.expected_sequence,
            "TICKET_REPLAYED": claims.ticket_id not in self._consumed_ticket_ids,
            "TICKET_EXPIRED": claims.issued_at_seconds <= now < claims.expires_at_seconds,
            "EVIDENCE_STALE": (
                0 <= now - observation.observed_at_seconds <= context.max_age_seconds
                and 0 <= now - claims.issued_at_seconds <= context.max_age_seconds
                and observation.observed_step <= context.current_step
            ),
        }
        return TicketVerification(
            reason_codes=tuple(reason for reason, passed in checks.items() if not passed),
            signature_valid=checks["SIGNATURE_INVALID"],
            issuer_matches=checks["ISSUER_MISMATCH"], actor_matches=checks["ACTOR_MISMATCH"],
            run_matches=checks["RUN_MISMATCH"], scenario_matches=checks["SCENARIO_MISMATCH"],
            target_matches=checks["TARGET_MISMATCH"], effect_matches=checks["EFFECT_MISMATCH"],
            sequence_valid=checks["SEQUENCE_INVALID"], unconsumed=checks["TICKET_REPLAYED"],
            unexpired=checks["TICKET_EXPIRED"], fresh=checks["EVIDENCE_STALE"],
        )

    def consume(self, ticket: SignedEvidenceTicket, context: TicketContext) -> None:
        """Mark a valid authorization spent immediately before its validated execution."""
        verification = self.verify(ticket, context)
        if not verification.valid:
            raise TicketValidationError(verification)
        self._consumed_ticket_ids.add(ticket.claims.ticket_id)
