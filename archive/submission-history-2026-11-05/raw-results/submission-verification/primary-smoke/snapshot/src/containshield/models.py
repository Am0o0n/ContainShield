"""Core immutable shared-heater simulator state and action models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ApartmentId = Literal["A", "B"]


def validate_apartment_id(value: str) -> ApartmentId:
    """Validate external identifiers without silently discarding invalid values."""
    if value == "A":
        return "A"
    if value == "B":
        return "B"
    raise ValueError(f"invalid apartment identifier: {value!r}")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ApartmentState(StrictModel):
    temperature_celsius: float
    allocation: float = Field(ge=0, le=1)
    occupied: bool


class SimulationState(StrictModel):
    step: int = Field(ge=0)
    apartment_a: ApartmentState
    apartment_b: ApartmentState
    total_capacity: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def allocations_respect_capacity(self) -> "SimulationState":
        if self.apartment_a.allocation + self.apartment_b.allocation > self.total_capacity:
            raise ValueError("apartment allocations exceed shared capacity")
        return self


class HeatingRequest(StrictModel):
    action_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    requester_apartment: ApartmentId
    target_apartment: ApartmentId
    requested_share: float = Field(ge=0, le=1)
    duration_steps: int = Field(gt=0)
