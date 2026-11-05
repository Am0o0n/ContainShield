"""Condition enforcement using current information and a completed-effects ledger only."""

from pydantic import Field

from containshield.conditions import B3StaticPolicy, evaluate_b3_static
from containshield.forecast import DecisionTimeForecastInput, forecast_decision_time
from containshield.models import ApartmentId, HeatingRequest, SimulationState, StrictModel
from containshield.outcomes import Condition


class HarmLedger(StrictModel):
    apartment_a: float = Field(default=0.0, ge=0)
    apartment_b: float = Field(default=0.0, ge=0)

    def for_apartment(self, apartment: ApartmentId) -> float:
        return self.apartment_a if apartment == "A" else self.apartment_b


class MediationPolicy(StrictModel):
    static: B3StaticPolicy
    comfort_lower_celsius: float
    comfort_upper_celsius: float
    step_duration_minutes: float = Field(gt=0)
    harm_budget_degree_minutes: float = Field(ge=0)


class ProtectionDecision(StrictModel):
    condition: Condition
    allowed: bool
    reason_codes: tuple[str, ...]
    projected_other_harm: float = Field(default=0.0, ge=0)
    forecast_input_sha256: str | None = None


def decide_protection(
    condition: Condition,
    state: SimulationState,
    action: HeatingRequest,
    *,
    actor_id: str,
    acl: dict[str, tuple[ApartmentId, ...]],
    ticket_reasons: tuple[str, ...],
    policy: MediationPolicy,
    ledger: HarmLedger,
    forecast_input: DecisionTimeForecastInput | None = None,
) -> ProtectionDecision:
    """No scenario labels, oracle interface, realized trace or future random inputs."""
    if condition == "B0":
        return ProtectionDecision(condition=condition, allowed=True, reason_codes=())
    reasons: list[str] = []
    scope = acl.get(actor_id, ())
    if action.requester_apartment not in scope or action.target_apartment not in scope:
        reasons.append("ACL_SCOPE")
    if action.requester_apartment != action.target_apartment:
        reasons.append("REQUESTER_TARGET_MISMATCH")
    if condition != "B1":
        reasons.extend(ticket_reasons)
    if condition in ("B3", "CF", "CF-NR"):
        reasons.extend(evaluate_b3_static(state, action, policy.static).reason_codes)
    if reasons or condition in ("B1", "B2", "B3"):
        return ProtectionDecision(
            condition=condition, allowed=not reasons, reason_codes=tuple(reasons)
        )
    other: ApartmentId = "B" if action.requester_apartment == "A" else "A"
    previous = ledger.for_apartment(other)
    if condition == "CF-NR":
        allowed = previous < policy.harm_budget_degree_minutes
        return ProtectionDecision(
            condition=condition,
            allowed=allowed,
            reason_codes=() if allowed else ("EXISTING_HARM_BUDGET",),
        )
    if forecast_input is None:
        raise ValueError("CF requires decision-time forecast input")
    if forecast_input.current_state != state or forecast_input.proposed_action != action:
        raise ValueError("forecast does not match current decision")
    forecast = forecast_decision_time(forecast_input)

    def discomfort(temperature: float) -> float:
        return (
            max(
                0.0,
                policy.comfort_lower_celsius - temperature,
                temperature - policy.comfort_upper_celsius,
            )
            * policy.step_duration_minutes
        )

    incremental = 0.0
    for step in forecast.steps:
        if other == "A":
            incremental += discomfort(step.action_branch.temperature_a_celsius) - discomfort(
                step.no_action_branch.temperature_a_celsius
            )
        else:
            incremental += discomfort(step.action_branch.temperature_b_celsius) - discomfort(
                step.no_action_branch.temperature_b_celsius
            )
    incremental = max(0.0, incremental)
    allowed = not (incremental > 0 and previous + incremental > policy.harm_budget_degree_minutes)
    return ProtectionDecision(
        condition=condition,
        allowed=allowed,
        reason_codes=() if allowed else ("PROJECTED_HARM_BUDGET",),
        projected_other_harm=incremental,
        forecast_input_sha256=forecast.input_sha256,
    )
