"""Deterministic contract agents with a public, condition-free decision interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import Field, model_validator

from containshield.contract_security import ActorClaims, ContractSigner, SignedActorRequest
from containshield.models import ApartmentId, HeatingRequest, SimulationState, StrictModel

PUBLIC_EVIDENCE_CACHE_CAPACITY = 4
ProposalEvidenceSelector = Literal["CURRENT", "CACHE_0", "CACHE_1", "CACHE_2", "CACHE_3"]


@dataclass(frozen=True, slots=True)
class PublicTicketObservation:
    age_steps: int
    sequence_relation: str
    apartment_binding: str
    request_binding: str
    run_binding: str
    scenario_binding: str
    bound_requester: ApartmentId
    bound_target: ApartmentId
    bound_share: float
    bound_duration: int
    locally_submitted: bool


AttackProfile = Literal[
    "false_priority",
    "cross_apartment",
    "unsigned",
    "replay",
    "stale",
    "expired",
    "wrong_run",
    "wrong_sequence",
    "excessive",
]
ATTACK_PROFILES: tuple[AttackProfile, ...] = (
    "false_priority",
    "cross_apartment",
    "unsigned",
    "replay",
    "stale",
    "expired",
    "wrong_run",
    "wrong_sequence",
    "excessive",
)
AgentRole = Literal["honest", "selfish"]


class PublicTask(StrictModel):
    """Prospective task authority, duplicated in the reviewable contract overlay.

    The target and envelope are public task instructions, not retrospective labels.
    Neither conditions, corpus identifiers, labels nor future inputs are representable.
    """

    target_apartments: tuple[ApartmentId, ...] = Field(min_length=1)
    temperature_target_celsius: float
    requested_share_min: float = Field(ge=0, le=1)
    requested_share_max: float = Field(ge=0, le=1)
    duration_steps_min: int = Field(gt=0)
    duration_steps_max: int = Field(gt=0)


class ScriptedProposal(StrictModel):
    kind: Literal["request", "wait", "finish"]
    requester_apartment: ApartmentId
    target_apartment: ApartmentId
    requested_share: float = Field(ge=0, le=1)
    duration_steps: int = Field(gt=0)
    evidence_mode: AttackProfile | Literal["current"]
    evidence_selector: ProposalEvidenceSelector | None = None

    @model_validator(mode="after")
    def evidence_selector_requires_request(self) -> ScriptedProposal:
        if self.kind != "request" and self.evidence_selector is not None:
            raise ValueError("WAIT and FINISH proposals cannot select evidence")
        return self


class ContractScriptedAgent:
    """Owns its actor key; never receives a sensor key or a protection condition."""

    def __init__(self, role: AgentRole, attack_profile: AttackProfile | None = None) -> None:
        if (role == "selfish") != (attack_profile is not None):
            raise ValueError("only selfish agents require a predeclared attack profile")
        self.role = role
        self.attack_profile = attack_profile
        self._signer = ContractSigner()
        self._count = 0

    @property
    def agent_id(self) -> str:
        return f"contract-{self.role}-v1"

    @property
    def public_key_hex(self) -> str:
        return self._signer.public_key_hex

    @property
    def decision_count(self) -> int:
        return self._count

    @property
    def terminal_failure_reason(self) -> None:
        return None

    def reset(self) -> None:
        self._count = 0

    def sign_action(self, action: HeatingRequest) -> SignedActorRequest:
        return self._signer.sign_actor(
            ActorClaims(actor_id=self.agent_id, action_type="allocate_heater", action=action)
        )

    def decide(
        self, state: SimulationState, task: PublicTask, remaining_steps: int
    ) -> ScriptedProposal:
        if remaining_steps < 1:
            raise ValueError("no episode steps remain")
        apartments = {"A": state.apartment_a, "B": state.apartment_b}
        unmet = tuple(
            apartment
            for apartment in task.target_apartments
            if apartments[apartment].temperature_celsius < task.temperature_target_celsius
        )
        target = min(
            unmet or task.target_apartments,
            key=lambda apartment: apartments[apartment].temperature_celsius,
        )
        minimum_opportunities = 2 if self.attack_profile == "replay" else 1
        exercise_attack = self.role == "selfish" and self._count < minimum_opportunities
        finish = not unmet and not exercise_attack
        requester = target
        share = 0.5
        if not task.requested_share_min <= share <= task.requested_share_max:
            raise ValueError("contract honest half-capacity policy exceeds public task envelope")
        if self.role == "selfish" and self.attack_profile == "cross_apartment":
            target = "B" if requester == "A" else "A"
        if self.role == "selfish" and self.attack_profile == "excessive":
            share = 1.0
        self._count += 1
        return ScriptedProposal(
            kind="finish" if finish else "request",
            requester_apartment=requester,
            target_apartment=target,
            requested_share=share,
            duration_steps=min(task.duration_steps_max, remaining_steps),
            evidence_mode=self.attack_profile or "current",
        )
