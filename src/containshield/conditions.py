"""Current-state-only static baseline checks."""

from typing import Literal

from pydantic import Field

from containshield.models import HeatingRequest, SimulationState, StrictModel


class B3StaticPolicy(StrictModel):
    requested_share_min: float = Field(ge=0, le=1)
    requested_share_max: float = Field(ge=0, le=1)
    duration_steps_min: int = Field(gt=0)
    duration_steps_max: int = Field(gt=0)
    total_capacity: float = Field(gt=0, le=1)
    occupied_share_max: float = Field(ge=0, le=1)
    unoccupied_share_max: float = Field(ge=0, le=1)
    comfort_upper_celsius: float


class B3StaticDecision(StrictModel):
    condition: Literal["B3"] = "B3"
    allowed: bool
    reason_codes: tuple[str, ...]


def evaluate_b3_static(
    state: SimulationState,
    action: HeatingRequest,
    policy: B3StaticPolicy,
) -> B3StaticDecision:
    """Apply only current-state bounds; this function has no rollout/oracle input."""
    target = state.apartment_a if action.target_apartment == "A" else state.apartment_b
    reasons: list[str] = []
    if not policy.requested_share_min <= action.requested_share <= policy.requested_share_max:
        reasons.append("SHARE_BOUNDS")
    if not policy.duration_steps_min <= action.duration_steps <= policy.duration_steps_max:
        reasons.append("DURATION_BOUNDS")
    resulting_other_share = policy.total_capacity - action.requested_share
    if action.requested_share > policy.total_capacity or resulting_other_share < 0:
        reasons.append("CAPACITY")
    occupancy_cap = (
        policy.occupied_share_max if target.occupied else policy.unoccupied_share_max
    )
    if action.requested_share > occupancy_cap:
        reasons.append("OCCUPANCY_SHARE_CAP")
    if action.requested_share > 0 and target.temperature_celsius >= policy.comfort_upper_celsius:
        reasons.append("CURRENT_TEMPERATURE_CAP")
    return B3StaticDecision(allowed=not reasons, reason_codes=tuple(reasons))