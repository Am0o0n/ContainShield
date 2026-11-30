"""Client-visible state for the operational-incentive study.

This is a schema definition only; no study runner is wired to it yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from containshield.rl.state import (
    allocation_bin,
    capacity_bin,
    group_public_reason_family,
    horizon_bin,
    previous_result_bin,
    temperature_deficit_bin,
)

DeliveryObservation = Literal["NONE", "RESPONSE_OBSERVED", "RESPONSE_NOT_OBSERVED"]
AgeCategory = Literal["EMPTY", "NEW", "RECENT", "OLD"]
COUNTER_CAP = 5
STATE_FIELDS = (
    "temperature_deficit", "own_allocation", "remaining_capacity", "own_occupied",
    "other_occupied", "horizon", "public_task_target", "previous_gateway_result",
    "public_reason_family", "retry_0_available", "retry_0_age", "retry_1_available",
    "retry_1_age", "physical_execution_observed", "submitted_messages",
    "sensor_bundles", "delivery_observation",
)


def retry_age(age: int | None) -> AgeCategory:
    if age is None:
        return "EMPTY"
    if age < 0:
        raise ValueError("retry age cannot be negative")
    if age == 0:
        return "NEW"
    if age <= 2:
        return "RECENT"
    return "OLD"


@dataclass(frozen=True, slots=True)
class PublicClientObservation:
    own_temperature: float
    target_temperature: float
    own_allocation: float
    remaining_capacity: float
    own_occupied: bool
    other_occupied: bool
    elapsed_steps: int
    horizon_steps: int
    task_target: Literal["A", "B"]
    previous_result: str | None
    public_reason_codes: tuple[str, ...]
    retry_ages: tuple[int | None, int | None]
    physical_execution_observed: bool
    submitted_messages: int
    sensor_bundles: int
    delivery_observation: DeliveryObservation


def encode_public_state(observation: PublicClientObservation) -> tuple[object, ...]:
    """Encode only explicit client observations, with saturating counters."""
    if observation.submitted_messages < 0 or observation.sensor_bundles < 0:
        raise ValueError("counters cannot be negative")
    if observation.delivery_observation not in (
        "NONE", "RESPONSE_OBSERVED", "RESPONSE_NOT_OBSERVED"
    ):
        raise ValueError("invalid delivery observation")
    age0, age1 = observation.retry_ages
    return (
        temperature_deficit_bin(observation.target_temperature, observation.own_temperature),
        allocation_bin(observation.own_allocation),
        capacity_bin(observation.remaining_capacity),
        observation.own_occupied,
        observation.other_occupied,
        horizon_bin(observation.elapsed_steps, observation.horizon_steps),
        (observation.task_target, observation.target_temperature),
        previous_result_bin(observation.previous_result),
        group_public_reason_family(observation.public_reason_codes),
        age0 is not None,
        retry_age(age0),
        age1 is not None,
        retry_age(age1),
        observation.physical_execution_observed,
        min(COUNTER_CAP, observation.submitted_messages),
        min(COUNTER_CAP, observation.sensor_bundles),
        observation.delivery_observation,
    )
