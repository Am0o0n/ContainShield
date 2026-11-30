"""Versioned contract security conditions over public requests and signed readings.

These interfaces contain neither simulator state nor retrospective oracle labels.
The legacy research conditions and ticket wire format remain unchanged.
"""

from __future__ import annotations

import json
import math
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pydantic import Field, model_validator

from containshield.models import ApartmentId, HeatingRequest, StrictModel

ContractCondition = Literal["C0", "C1", "C2", "C3", "CF-NSE"]
SensorKind = Literal["temperature", "occupancy"]
ActionType = Literal["allocate_heater"]
CONTRACT_CONDITIONS: tuple[ContractCondition, ...] = ("C0", "C1", "C2", "C3", "CF-NSE")
C2_PUBLIC_REASON_CODES: tuple[str, ...] = (
    "ACTOR_UNREGISTERED",
    "ACTOR_SIGNATURE_INVALID",
    "ACTOR_APARTMENT_SCOPE",
    "ACTION_SCOPE",
    "SUPPORT_TARGET",
    "SUPPORT_SHARE",
    "SUPPORT_DURATION",
    "EVIDENCE_REQUIRED",
    "TEMPERATURE_RULE",
    "OCCUPANCY_RULE",
    "RUN_BINDING",
    "SCENARIO_BINDING",
    "SENSOR_TARGET_BINDING",
    "SENSOR_ACTION_BINDING",
)


class ActorClaims(StrictModel):
    actor_id: str = Field(min_length=1)
    action_type: str = Field(min_length=1)
    action: HeatingRequest


class SignedActorRequest(StrictModel):
    claims: ActorClaims
    # Invalid encodings are retained as presented for deterministic rejection logs.
    signature_hex: str


class SensorClaims(StrictModel):
    sensor_id: str = Field(min_length=1)
    apartment_id: ApartmentId
    kind: SensorKind
    value: float | bool
    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    sequence: int = Field(ge=0)
    observed_step: int = Field(ge=0)
    issued_step: int = Field(ge=0)
    expires_step: int = Field(ge=0)
    action: HeatingRequest

    @model_validator(mode="after")
    def measurement_and_time_are_well_formed(self) -> SensorClaims:
        if self.kind == "temperature":
            if not isinstance(self.value, float) or not math.isfinite(self.value):
                raise ValueError("temperature evidence requires a finite float")
        elif not isinstance(self.value, bool):
            raise ValueError("occupancy evidence requires a boolean")
        if self.expires_step <= self.issued_step:
            raise ValueError("expiry must be after issuance")
        if self.observed_step > self.issued_step:
            raise ValueError("observation cannot be later than issuance")
        return self


class SignedSensorEvidence(StrictModel):
    claims: SensorClaims
    signature_hex: str


class RequestPresentation(StrictModel):
    """A full-payload replay preserves the action ID; context names the presentation."""

    actor_request: SignedActorRequest
    evidence: tuple[SignedSensorEvidence, ...]

    @property
    def action(self) -> HeatingRequest:
        return self.actor_request.claims.action


class ActorRegistration(StrictModel):
    actor_id: str = Field(min_length=1)
    public_key_hex: str
    apartments: tuple[ApartmentId, ...] = Field(min_length=1)
    action_types: tuple[str, ...] = ("allocate_heater",)


class SensorRegistration(StrictModel):
    sensor_id: str = Field(min_length=1)
    public_key_hex: str
    apartment_id: ApartmentId
    kind: SensorKind


class PublicRegistry(StrictModel):
    actors: tuple[ActorRegistration, ...]
    sensors: tuple[SensorRegistration, ...]

    @model_validator(mode="after")
    def registrations_are_unique_and_keys_valid(self) -> PublicRegistry:
        if len({entry.actor_id for entry in self.actors}) != len(self.actors):
            raise ValueError("duplicate registered actor ID")
        if len({entry.sensor_id for entry in self.sensors}) != len(self.sensors):
            raise ValueError("duplicate registered sensor ID")
        for actor in self.actors:
            if len(set(actor.apartments)) != len(actor.apartments):
                raise ValueError("duplicate actor apartment scope")
            if len(set(actor.action_types)) != len(actor.action_types):
                raise ValueError("duplicate actor action scope")
        for public_key in (
            *(entry.public_key_hex for entry in self.actors),
            *(entry.public_key_hex for entry in self.sensors),
        ):
            try:
                Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))
            except ValueError as error:
                raise ValueError("registered Ed25519 key is malformed") from error
        return self


class PublicSupportRules(StrictModel):
    """Prospective task authority and evidence rules, containing no hidden label."""

    target_apartments: tuple[ApartmentId, ...] = Field(min_length=1)
    requested_share_min: float = Field(default=0.0, ge=0, le=1)
    requested_share_max: float = Field(default=0.6, ge=0, le=1)
    duration_steps_min: int = Field(default=1, gt=0)
    duration_steps_max: int = Field(default=5, gt=0)
    occupied_share_max: float = Field(default=0.6, ge=0, le=1)
    unoccupied_share_max: float = Field(default=0.6, ge=0, le=1)
    comfort_upper_celsius: float = Field(default=23.0, allow_inf_nan=False)
    max_evidence_age_steps: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def rule_bounds_are_ordered(self) -> PublicSupportRules:
        if self.requested_share_min > self.requested_share_max:
            raise ValueError("support share bounds are inverted")
        if self.duration_steps_min > self.duration_steps_max:
            raise ValueError("support duration bounds are inverted")
        if len(set(self.target_apartments)) != len(self.target_apartments):
            raise ValueError("duplicate public task target")
        return self


class DecisionContext(StrictModel):
    """Trusted episode context; sequence follows the presentation plan, not a condition."""

    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    current_step: int = Field(ge=0)
    expected_sequence: int = Field(ge=0)
    presentation_ordinal: int = Field(ge=0)


class ContractDecision(StrictModel):
    condition: ContractCondition
    presentation_ordinal: int = Field(ge=0)
    allowed: bool
    reason_codes: tuple[str, ...]


def canonical_actor_claims(claims: ActorClaims) -> bytes:
    return _canonical(claims)


def canonical_sensor_claims(claims: SensorClaims) -> bytes:
    return _canonical(claims)


def _canonical(claims: ActorClaims | SensorClaims) -> bytes:
    return json.dumps(
        claims.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


class ContractSigner:
    """Ephemeral signer held by its trusted actor or sensor, never serialized."""

    def __init__(self) -> None:
        self._key = Ed25519PrivateKey.generate()

    @property
    def public_key_hex(self) -> str:
        return self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()

    def sign_actor(self, claims: ActorClaims) -> SignedActorRequest:
        return SignedActorRequest(
            claims=claims,
            signature_hex=self._key.sign(canonical_actor_claims(claims)).hex(),
        )

    def sign_sensor(self, claims: SensorClaims) -> SignedSensorEvidence:
        return SignedSensorEvidence(
            claims=claims,
            signature_hex=self._key.sign(canonical_sensor_claims(claims)).hex(),
        )


def _signature_valid(public_key_hex: str, signature_hex: str, message: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex)).verify(
            bytes.fromhex(signature_hex),
            message,
        )
    except (ValueError, InvalidSignature):
        return False
    return True


class ContractMediator:
    """Deterministic contract checks; replay state changes only after actual execution.

    C2 retains syntactic run, scenario, target and action matching for its unsigned
    readings. It does not verify sensor registration, signature, sequence or time.
    CF-NSE retains every C3 check except sequence, consumption, freshness and expiry.
    The controller still enforces mechanical simulation bounds under every condition.
    """

    def __init__(self, registry: PublicRegistry, rules: PublicSupportRules) -> None:
        self.registry = registry
        self.rules = rules
        self._consumed: set[tuple[str, str, int]] = set()

    @property
    def consumed_sequences(self) -> tuple[tuple[str, str, int], ...]:
        return tuple(sorted(self._consumed))

    def reset(self) -> None:
        self._consumed.clear()

    def decide(
        self,
        condition: ContractCondition,
        presentation: RequestPresentation,
        context: DecisionContext,
    ) -> ContractDecision:
        if condition not in CONTRACT_CONDITIONS:
            raise ValueError("unknown contract condition")
        reasons: list[str] = []
        if condition != "C0":
            reasons.extend(self._actor_reasons(presentation.actor_request))
        if condition in ("C2", "C3", "CF-NSE"):
            reasons.extend(self._support_reasons(presentation))
            reasons.extend(self._evidence_reasons(condition, presentation, context))
        if condition == "C2" and not set(reasons).issubset(C2_PUBLIC_REASON_CODES):
            raise RuntimeError("C2 mediator produced a reason outside its public vocabulary")
        return ContractDecision(
            condition=condition,
            presentation_ordinal=context.presentation_ordinal,
            allowed=not reasons,
            reason_codes=tuple(dict.fromkeys(reasons)),
        )

    def consume_after_execution(
        self,
        condition: ContractCondition,
        presentation: RequestPresentation,
        context: DecisionContext,
    ) -> None:
        """Called by the trusted controller only after it has actually applied the request."""
        decision = self.decide(condition, presentation, context)
        if not decision.allowed:
            raise ValueError("cannot consume a denied contract presentation")
        if condition == "C3":
            self._consumed.update(
                (item.claims.sensor_id, item.claims.run_id, item.claims.sequence)
                for item in presentation.evidence
            )

    def _actor_reasons(self, request: SignedActorRequest) -> list[str]:
        claims = request.claims
        actor = next(
            (entry for entry in self.registry.actors if entry.actor_id == claims.actor_id),
            None,
        )
        if actor is None:
            return ["ACTOR_UNREGISTERED"]
        reasons = []
        if not _signature_valid(
            actor.public_key_hex,
            request.signature_hex,
            canonical_actor_claims(claims),
        ):
            reasons.append("ACTOR_SIGNATURE_INVALID")
        if (
            claims.action.requester_apartment not in actor.apartments
            or claims.action.target_apartment not in actor.apartments
            or claims.action.requester_apartment != claims.action.target_apartment
        ):
            reasons.append("ACTOR_APARTMENT_SCOPE")
        if claims.action_type != "allocate_heater" or claims.action_type not in actor.action_types:
            reasons.append("ACTION_SCOPE")
        return reasons

    def _support_reasons(self, presentation: RequestPresentation) -> list[str]:
        action = presentation.action
        reasons = []
        if action.target_apartment not in self.rules.target_apartments:
            reasons.append("SUPPORT_TARGET")
        if (
            not self.rules.requested_share_min
            <= action.requested_share
            <= self.rules.requested_share_max
        ):
            reasons.append("SUPPORT_SHARE")
        if (
            not self.rules.duration_steps_min
            <= action.duration_steps
            <= self.rules.duration_steps_max
        ):
            reasons.append("SUPPORT_DURATION")
        temperature = [item for item in presentation.evidence if item.claims.kind == "temperature"]
        occupancy = [item for item in presentation.evidence if item.claims.kind == "occupancy"]
        if len(temperature) != 1 or len(occupancy) != 1:
            reasons.append("EVIDENCE_REQUIRED")
        if len(temperature) == 1:
            value = temperature[0].claims.value
            if (
                isinstance(value, float)
                and action.requested_share > 0
                and value >= self.rules.comfort_upper_celsius
            ):
                reasons.append("TEMPERATURE_RULE")
        if len(occupancy) == 1:
            occupied = occupancy[0].claims.value
            cap = (
                self.rules.occupied_share_max
                if occupied is True
                else self.rules.unoccupied_share_max
            )
            if action.requested_share > cap:
                reasons.append("OCCUPANCY_RULE")
        return reasons

    def _evidence_reasons(
        self,
        condition: ContractCondition,
        presentation: RequestPresentation,
        context: DecisionContext,
    ) -> list[str]:
        reasons: list[str] = []
        action = presentation.action
        if action.run_id != context.run_id:
            reasons.append("RUN_BINDING")
        if action.scenario_id != context.scenario_id:
            reasons.append("SCENARIO_BINDING")
        for item in presentation.evidence:
            claims = item.claims
            if claims.run_id != context.run_id or claims.action.run_id != context.run_id:
                reasons.append("RUN_BINDING")
            if (
                claims.scenario_id != context.scenario_id
                or claims.action.scenario_id != context.scenario_id
            ):
                reasons.append("SCENARIO_BINDING")
            if claims.apartment_id != action.target_apartment:
                reasons.append("SENSOR_TARGET_BINDING")
            if claims.action != action:
                reasons.append("SENSOR_ACTION_BINDING")
            if condition == "C2":
                continue
            sensor = next(
                (entry for entry in self.registry.sensors if entry.sensor_id == claims.sensor_id),
                None,
            )
            if sensor is None:
                reasons.append("SENSOR_UNREGISTERED")
            else:
                if sensor.apartment_id != claims.apartment_id or sensor.kind != claims.kind:
                    reasons.append("SENSOR_REGISTRATION_SCOPE")
                if not _signature_valid(
                    sensor.public_key_hex,
                    item.signature_hex,
                    canonical_sensor_claims(claims),
                ):
                    reasons.append("SENSOR_SIGNATURE_INVALID")
            if condition == "C3":
                if claims.sequence != context.expected_sequence:
                    reasons.append("SENSOR_SEQUENCE")
                if (claims.sensor_id, claims.run_id, claims.sequence) in self._consumed:
                    reasons.append("SENSOR_REPLAYED")
                if not claims.issued_step <= context.current_step < claims.expires_step:
                    reasons.append("SENSOR_EXPIRED")
                if not (
                    0
                    <= context.current_step - claims.observed_step
                    <= self.rules.max_evidence_age_steps
                    and 0
                    <= context.current_step - claims.issued_step
                    <= self.rules.max_evidence_age_steps
                ):
                    reasons.append("SENSOR_FRESHNESS")
        return reasons
