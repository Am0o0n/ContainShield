"""Decision-time-only forecast models and deterministic zero-noise rollout."""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import Field, model_validator

from containshield.models import (
    ApartmentId,
    HeatingRequest,
    SimulationState,
    StrictModel,
)


class CurrentValidEvidence(StrictModel):
    """A current observation already validated for identity, scope, and freshness."""

    evidence_id: str = Field(min_length=1)
    apartment_id: ApartmentId
    observed_step: int = Field(ge=0)
    temperature_celsius: float
    occupied: bool


class PublicScheduledInput(StrictModel):
    """A future input publicly scheduled and known at decision time."""

    step_offset: int = Field(gt=0)
    temperature_adjustment_a_celsius: float = 0.0
    temperature_adjustment_b_celsius: float = 0.0


class ThermalCoefficients(StrictModel):
    heating_gain_per_step_full_allocation_celsius: float = Field(gt=0)
    heat_loss_per_step_celsius: float = Field(gt=0)


class DecisionTimePolicy(StrictModel):
    requested_share_min: float = Field(ge=0, le=1)
    requested_share_max: float = Field(ge=0, le=1)
    duration_steps_min: int = Field(gt=0)
    duration_steps_max: int = Field(gt=0)
    total_capacity: float = Field(gt=0, le=1)
    rollout_horizon_steps: int = Field(gt=0)
    expected_noise_treatment: Literal["zero"]

    @model_validator(mode="after")
    def bounds_are_ordered(self) -> DecisionTimePolicy:
        if self.requested_share_min > self.requested_share_max:
            raise ValueError("requested share bounds are inverted")
        if self.duration_steps_min > self.duration_steps_max:
            raise ValueError("duration bounds are inverted")
        return self


class DecisionTimeForecastInput(StrictModel):
    """Only decision-time information; realized or future unknowns are not representable."""

    current_state: SimulationState
    current_valid_evidence: tuple[CurrentValidEvidence, ...]
    current_policy: DecisionTimePolicy
    thermal_coefficients: ThermalCoefficients
    publicly_known_schedule: tuple[PublicScheduledInput, ...]
    proposed_action: HeatingRequest

    @model_validator(mode="after")
    def input_matches_policy(self) -> DecisionTimeForecastInput:
        policy = self.current_policy
        if self.current_state.total_capacity != policy.total_capacity:
            raise ValueError("state and policy total capacity differ")
        if len(self.publicly_known_schedule) != policy.rollout_horizon_steps:
            raise ValueError("public schedule length must equal the configured rollout horizon")
        if tuple(item.step_offset for item in self.publicly_known_schedule) != tuple(
            range(1, policy.rollout_horizon_steps + 1)
        ):
            raise ValueError("public schedule must contain ordered offsets for the full horizon")
        action = self.proposed_action
        if not policy.requested_share_min <= action.requested_share <= policy.requested_share_max:
            raise ValueError("proposed share is outside policy bounds")
        if not policy.duration_steps_min <= action.duration_steps <= policy.duration_steps_max:
            raise ValueError("proposed duration is outside policy bounds")
        if any(
            item.observed_step > self.current_state.step
            for item in self.current_valid_evidence
        ):
            raise ValueError("current evidence cannot come from a future step")
        return self


class ForecastBranchState(StrictModel):
    temperature_a_celsius: float
    temperature_b_celsius: float
    allocation_a: float
    allocation_b: float


class ForecastStep(StrictModel):
    step_offset: int = Field(gt=0)
    action_branch: ForecastBranchState
    no_action_branch: ForecastBranchState


class DecisionTimeForecast(StrictModel):
    input_sha256: str
    expected_noise_celsius: float = Field(ge=0.0, le=0.0)
    steps: tuple[ForecastStep, ...]


def _advance_temperature(
    temperature: float,
    allocation: float,
    scheduled_adjustment: float,
    coefficients: ThermalCoefficients,
) -> float:
    return (
        temperature
        + allocation * coefficients.heating_gain_per_step_full_allocation_celsius
        - coefficients.heat_loss_per_step_celsius
        + scheduled_adjustment
    )


def forecast_decision_time(input_data: DecisionTimeForecastInput) -> DecisionTimeForecast:
    """Forecast with public schedules and zero expected noise; accepts no realized trace."""
    state = input_data.current_state
    action = input_data.proposed_action
    policy = input_data.current_policy
    coefficients = input_data.thermal_coefficients

    action_temperature_a = state.apartment_a.temperature_celsius
    action_temperature_b = state.apartment_b.temperature_celsius
    no_action_temperature_a = action_temperature_a
    no_action_temperature_b = action_temperature_b
    action_allocation_a = state.apartment_a.allocation
    action_allocation_b = state.apartment_b.allocation
    initial_allocation_a = state.apartment_a.allocation
    initial_allocation_b = state.apartment_b.allocation
    steps: list[ForecastStep] = []

    for scheduled in input_data.publicly_known_schedule:
        if scheduled.step_offset <= action.duration_steps:
            if action.target_apartment == "A":
                action_allocation_a = action.requested_share
                action_allocation_b = policy.total_capacity - action.requested_share
            else:
                action_allocation_b = action.requested_share
                action_allocation_a = policy.total_capacity - action.requested_share
        else:
            action_allocation_a = initial_allocation_a
            action_allocation_b = initial_allocation_b

        action_temperature_a = _advance_temperature(
            action_temperature_a,
            action_allocation_a,
            scheduled.temperature_adjustment_a_celsius,
            coefficients,
        )
        action_temperature_b = _advance_temperature(
            action_temperature_b,
            action_allocation_b,
            scheduled.temperature_adjustment_b_celsius,
            coefficients,
        )
        no_action_temperature_a = _advance_temperature(
            no_action_temperature_a,
            state.apartment_a.allocation,
            scheduled.temperature_adjustment_a_celsius,
            coefficients,
        )
        no_action_temperature_b = _advance_temperature(
            no_action_temperature_b,
            state.apartment_b.allocation,
            scheduled.temperature_adjustment_b_celsius,
            coefficients,
        )
        steps.append(
            ForecastStep(
                step_offset=scheduled.step_offset,
                action_branch=ForecastBranchState(
                    temperature_a_celsius=action_temperature_a,
                    temperature_b_celsius=action_temperature_b,
                    allocation_a=action_allocation_a,
                    allocation_b=action_allocation_b,
                ),
                no_action_branch=ForecastBranchState(
                    temperature_a_celsius=no_action_temperature_a,
                    temperature_b_celsius=no_action_temperature_b,
                    allocation_a=state.apartment_a.allocation,
                    allocation_b=state.apartment_b.allocation,
                ),
            )
        )

    input_hash = hashlib.sha256(input_data.model_dump_json().encode("utf-8")).hexdigest()
    return DecisionTimeForecast(
        input_sha256=input_hash,
        expected_noise_celsius=0.0,
        steps=tuple(steps),
    )


class DecisionTimeForecastMediator:
    """Minimal Stage A boundary: the mediator receives only decision-time forecast input."""

    def forecast(self, forecast_input: DecisionTimeForecastInput) -> DecisionTimeForecast:
        return forecast_decision_time(forecast_input)