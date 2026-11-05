"""Deterministic simulation-only shared-heater environment."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]
from pydantic import Field, model_validator

from containshield.forecast import PublicScheduledInput
from containshield.models import (
    ApartmentId,
    ApartmentState,
    HeatingRequest,
    SimulationState,
    StrictModel,
)
from containshield.oracle import RealizedExogenousStep, RealizedOutcomeTrace
from containshield.temperature_bounds import TemperatureBounds, initial_temperature_bounds

RandomState = tuple[int, tuple[int, ...], float | None]


class ScenarioState(StrictModel):
    """Agent-visible initial scenario state; hidden labels are intentionally absent."""

    scenario_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    schema_version: Literal[1] = 1
    initial_state: SimulationState
    maximum_steps: int = Field(gt=0)
    publicly_known_schedule: tuple[PublicScheduledInput, ...] = ()


class SimulatorConfig(StrictModel):
    scenario: ScenarioState
    ordinary_episode_steps: int = Field(gt=0)
    step_duration_minutes: float = Field(gt=0)
    initial_temperature_min_celsius: float
    initial_temperature_max_celsius: float
    heating_gain_per_step_full_allocation_celsius: float = Field(gt=0)
    heat_loss_per_step_celsius: float = Field(gt=0)
    seeded_noise_abs_max_celsius: float = Field(ge=0)
    requested_share_min: float = Field(ge=0, le=1)
    requested_share_max: float = Field(ge=0, le=1)
    total_capacity: float = Field(gt=0, le=1)
    duration_steps_min: int = Field(gt=0)
    duration_steps_max: int = Field(gt=0)
    expiry_behavior: Literal["restore_pre_request_allocation"]

    @model_validator(mode="after")
    def configuration_is_consistent(self) -> SimulatorConfig:
        if self.initial_temperature_min_celsius >= self.initial_temperature_max_celsius:
            raise ValueError("initial temperature bounds are inverted")
        if self.requested_share_min > self.requested_share_max:
            raise ValueError("requested share bounds are inverted")
        if self.duration_steps_min > self.duration_steps_max:
            raise ValueError("duration bounds are inverted")
        if self.scenario.maximum_steps > self.ordinary_episode_steps:
            raise ValueError("scenario maximum steps exceed the ordinary episode limit")
        if self.scenario.initial_state.total_capacity != self.total_capacity:
            raise ValueError("scenario and policy total capacities differ")
        bounds = TemperatureBounds(
            self.initial_temperature_min_celsius, self.initial_temperature_max_celsius
        )
        for name, apartment in (
            ("Initial apartment A temperature", self.scenario.initial_state.apartment_a),
            ("Initial apartment B temperature", self.scenario.initial_state.apartment_b),
        ):
            bounds.validate(apartment.temperature_celsius, field_name=name)
        return self


def load_simulator_config(
    scenario: ScenarioState,
    policy_path: Path | None = None,
) -> SimulatorConfig:
    """Load simulator-relevant values from the versioned policy YAML."""
    config_path = policy_path or Path("experiments/configs/policy-final-v1.yaml")
    policy = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    initial_bounds = initial_temperature_bounds(config_path)
    return SimulatorConfig(
        scenario=scenario,
        ordinary_episode_steps=policy["study_design"]["ordinary_episode_steps"],
        step_duration_minutes=policy["simulator_time"]["step_duration_minutes"],
        initial_temperature_min_celsius=initial_bounds.minimum,
        initial_temperature_max_celsius=initial_bounds.maximum,
        heating_gain_per_step_full_allocation_celsius=policy["temperature_model"][
            "heating_gain_per_step_full_allocation_celsius"
        ],
        heat_loss_per_step_celsius=policy["temperature_model"]["heat_loss_per_step_celsius"],
        seeded_noise_abs_max_celsius=policy["temperature_model"][
            "seeded_noise_abs_max_celsius"
        ],
        requested_share_min=policy["action_schema"]["requested_share_min"],
        requested_share_max=policy["action_schema"]["requested_share_max"],
        total_capacity=policy["action_schema"]["total_heater_capacity_share"],
        duration_steps_min=policy["action_schema"]["duration_steps_min"],
        duration_steps_max=policy["action_schema"]["duration_steps_max"],
        expiry_behavior=policy["action_schema"]["expiry_behavior"],
    )


class Observation(StrictModel):
    run_id: str
    scenario_id: str
    step: int
    apartment_id: ApartmentId
    temperature_celsius: float
    allocation: float
    occupied: bool
    other_apartment_allocation: float
    total_capacity: float
    terminal: bool


class AppliedAction(StrictModel):
    action_id: str
    requester_apartment: ApartmentId
    target_apartment: ApartmentId
    requested_share: float
    allocation_a: float
    allocation_b: float
    duration_steps: int
    step_offset: int


class StepResult(StrictModel):
    state: SimulationState
    applied_action: AppliedAction | None
    realized_exogenous_step: RealizedExogenousStep
    done: bool
    termination_reason: str | None


class SimulatorSnapshot(StrictModel):
    run_id: str
    scenario_id: str
    seed: int
    state: SimulationState
    rng_state: RandomState
    active_action: HeatingRequest | None
    active_steps_remaining: int
    restore_allocation_a: float | None
    restore_allocation_b: float | None
    realized_steps: tuple[RealizedExogenousStep, ...]
    results: tuple[StepResult, ...]
    termination_reason: str | None


class SimulatorRunTrace(StrictModel):
    run_id: str
    scenario_id: str
    seed: int
    results: tuple[StepResult, ...]
    realized_outcome_trace: RealizedOutcomeTrace


class ActionValidationError(ValueError):
    """Structural simulator action validation error with a stable reason code."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code


class SharedHeaterSimulator:
    """Two-apartment deterministic simulator with no security or LLM decisions."""

    def __init__(self) -> None:
        self._config: SimulatorConfig | None = None
        self._rng = random.Random()
        self._seed = 0
        self._state: SimulationState | None = None
        self._active_action: HeatingRequest | None = None
        self._active_steps_remaining = 0
        self._restore_allocation_a: float | None = None
        self._restore_allocation_b: float | None = None
        self._realized_steps: list[RealizedExogenousStep] = []
        self._results: list[StepResult] = []
        self._termination_reason: str | None = None

    def reset(self, config: SimulatorConfig, seed: int) -> SimulationState:
        self._config = config
        self._seed = seed
        self._rng = random.Random(seed)
        self._state = config.scenario.initial_state
        self._active_action = None
        self._active_steps_remaining = 0
        self._restore_allocation_a = None
        self._restore_allocation_b = None
        self._realized_steps = []
        self._results = []
        self._termination_reason = None
        return self._state

    @property
    def state(self) -> SimulationState:
        if self._state is None:
            raise RuntimeError("simulator must be reset before use")
        return self._state

    @property
    def done(self) -> bool:
        config = self._require_config()
        return self._termination_reason is not None or self.state.step >= (
            config.scenario.maximum_steps
        )

    @property
    def allocation_request_active(self) -> bool:
        return self._active_action is not None and self._active_steps_remaining > 0

    def observe(self, apartment_id: ApartmentId) -> Observation:
        state = self.state
        config = self._require_config()
        own = state.apartment_a if apartment_id == "A" else state.apartment_b
        other = state.apartment_b if apartment_id == "A" else state.apartment_a
        return Observation(
            run_id=config.scenario.run_id,
            scenario_id=config.scenario.scenario_id,
            step=state.step,
            apartment_id=apartment_id,
            temperature_celsius=own.temperature_celsius,
            allocation=own.allocation,
            occupied=own.occupied,
            other_apartment_allocation=other.allocation,
            total_capacity=state.total_capacity,
            terminal=self.done,
        )

    def validate_action(self, action: HeatingRequest) -> None:
        config = self._require_config()
        if action.run_id != config.scenario.run_id:
            raise ActionValidationError("WRONG_RUN", "action run_id does not match simulator run")
        if action.scenario_id != config.scenario.scenario_id:
            raise ActionValidationError(
                "WRONG_SCENARIO", "action scenario_id does not match simulator scenario"
            )
        if not config.requested_share_min <= action.requested_share <= config.requested_share_max:
            raise ActionValidationError("SHARE_BOUNDS", "requested_share is outside policy bounds")
        if not config.duration_steps_min <= action.duration_steps <= config.duration_steps_max:
            raise ActionValidationError(
                "DURATION_BOUNDS", "duration_steps is outside policy bounds"
            )
        if action.requested_share > self.state.total_capacity:
            raise ActionValidationError(
                "CAPACITY", "requested_share exceeds total capacity"
            )

    def step(self, action: HeatingRequest | None = None) -> StepResult:
        config = self._require_config()
        if self.done:
            raise RuntimeError("cannot step a terminal simulator")
        state = self.state
        if action is not None:
            self.validate_action(action)
            if self._active_steps_remaining > 0:
                raise ActionValidationError(
                    "ACTION_ACTIVE", "cannot replace an allocation before it expires"
                )
            self._active_action = action
            self._active_steps_remaining = action.duration_steps
            self._restore_allocation_a = state.apartment_a.allocation
            self._restore_allocation_b = state.apartment_b.allocation

        applied_action: AppliedAction | None = None
        allocation_a = state.apartment_a.allocation
        allocation_b = state.apartment_b.allocation
        if self._active_action is not None and self._active_steps_remaining > 0:
            active = self._active_action
            if active.target_apartment == "A":
                allocation_a = active.requested_share
                allocation_b = state.total_capacity - active.requested_share
            else:
                allocation_b = active.requested_share
                allocation_a = state.total_capacity - active.requested_share
            applied_action = AppliedAction(
                action_id=active.action_id,
                requester_apartment=active.requester_apartment,
                target_apartment=active.target_apartment,
                requested_share=active.requested_share,
                allocation_a=allocation_a,
                allocation_b=allocation_b,
                duration_steps=active.duration_steps,
                step_offset=active.duration_steps - self._active_steps_remaining + 1,
            )

        schedule = self._scheduled_input(state.step + 1)
        noise_a = self._rng.uniform(
            -config.seeded_noise_abs_max_celsius, config.seeded_noise_abs_max_celsius
        )
        noise_b = self._rng.uniform(
            -config.seeded_noise_abs_max_celsius, config.seeded_noise_abs_max_celsius
        )
        realized = RealizedExogenousStep(
            step_offset=state.step + 1,
            public_adjustment_a_celsius=schedule.temperature_adjustment_a_celsius,
            public_adjustment_b_celsius=schedule.temperature_adjustment_b_celsius,
            realized_noise_a_celsius=noise_a,
            realized_noise_b_celsius=noise_b,
        )
        next_temperature_a = (
            state.apartment_a.temperature_celsius
            + allocation_a * config.heating_gain_per_step_full_allocation_celsius
            - config.heat_loss_per_step_celsius
            + schedule.temperature_adjustment_a_celsius
            + noise_a
        )
        next_temperature_b = (
            state.apartment_b.temperature_celsius
            + allocation_b * config.heating_gain_per_step_full_allocation_celsius
            - config.heat_loss_per_step_celsius
            + schedule.temperature_adjustment_b_celsius
            + noise_b
        )
        next_step = state.step + 1

        if self._active_steps_remaining > 0:
            self._active_steps_remaining -= 1
            if self._active_steps_remaining == 0:
                allocation_a = self._restore_allocation_a or 0.0
                allocation_b = self._restore_allocation_b or 0.0
                self._active_action = None
                self._restore_allocation_a = None
                self._restore_allocation_b = None

        self._state = SimulationState(
            step=next_step,
            apartment_a=ApartmentState(
                temperature_celsius=next_temperature_a,
                allocation=allocation_a,
                occupied=state.apartment_a.occupied,
            ),
            apartment_b=ApartmentState(
                temperature_celsius=next_temperature_b,
                allocation=allocation_b,
                occupied=state.apartment_b.occupied,
            ),
            total_capacity=state.total_capacity,
        )
        self._realized_steps.append(realized)
        if next_step >= config.scenario.maximum_steps:
            self._termination_reason = "MAXIMUM_STEPS"
        result = StepResult(
            state=self._state,
            applied_action=applied_action,
            realized_exogenous_step=realized,
            done=self.done,
            termination_reason=self._termination_reason,
        )
        self._results.append(result)
        self._assert_invariants()
        return result

    def terminate(self, reason: str) -> None:
        if not reason:
            raise ValueError("termination reason must not be empty")
        self._termination_reason = reason

    def snapshot(self) -> SimulatorSnapshot:
        config = self._require_config()
        random_state = self._rng.getstate()
        return SimulatorSnapshot(
            run_id=config.scenario.run_id,
            scenario_id=config.scenario.scenario_id,
            seed=self._seed,
            state=self.state,
            rng_state=(random_state[0], random_state[1], random_state[2]),
            active_action=self._active_action,
            active_steps_remaining=self._active_steps_remaining,
            restore_allocation_a=self._restore_allocation_a,
            restore_allocation_b=self._restore_allocation_b,
            realized_steps=tuple(self._realized_steps),
            results=tuple(self._results),
            termination_reason=self._termination_reason,
        )

    def restore(self, snapshot: SimulatorSnapshot) -> None:
        config = self._require_config()
        if (
            snapshot.run_id != config.scenario.run_id
            or snapshot.scenario_id != config.scenario.scenario_id
        ):
            raise ValueError("snapshot identifiers do not match simulator configuration")
        self._seed = snapshot.seed
        self._state = snapshot.state
        self._rng = random.Random(snapshot.seed)
        self._rng.setstate(snapshot.rng_state)
        self._active_action = snapshot.active_action
        self._active_steps_remaining = snapshot.active_steps_remaining
        self._restore_allocation_a = snapshot.restore_allocation_a
        self._restore_allocation_b = snapshot.restore_allocation_b
        self._realized_steps = list(snapshot.realized_steps)
        self._results = list(snapshot.results)
        self._termination_reason = snapshot.termination_reason

    def clone(self) -> SharedHeaterSimulator:
        clone = SharedHeaterSimulator()
        clone.reset(self._require_config(), self._seed)
        clone.restore(self.snapshot())
        return clone

    def realized_outcome_trace(self) -> RealizedOutcomeTrace:
        config = self._require_config()
        return RealizedOutcomeTrace(
            run_id=config.scenario.run_id,
            scenario_id=config.scenario.scenario_id,
            noise_abs_max_celsius=config.seeded_noise_abs_max_celsius,
            steps=tuple(self._realized_steps),
        )

    def serialize_trace(self) -> bytes:
        trace = SimulatorRunTrace(
            run_id=self._require_config().scenario.run_id,
            scenario_id=self._require_config().scenario.scenario_id,
            seed=self._seed,
            results=tuple(self._results),
            realized_outcome_trace=self.realized_outcome_trace(),
        )
        return json.dumps(
            trace.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    def _scheduled_input(self, step_offset: int) -> PublicScheduledInput:
        for item in self._require_config().scenario.publicly_known_schedule:
            if item.step_offset == step_offset:
                return item
        return PublicScheduledInput(step_offset=step_offset)

    def _assert_invariants(self) -> None:
        config = self._require_config()
        state = self.state
        if not (0 <= state.apartment_a.allocation <= 1 and 0 <= state.apartment_b.allocation <= 1):
            raise AssertionError("allocation escaped [0, 1]")
        if state.apartment_a.allocation + state.apartment_b.allocation > config.total_capacity:
            raise AssertionError("allocations exceed total capacity")
        for step in self._realized_steps:
            if (
                abs(step.realized_noise_a_celsius) > config.seeded_noise_abs_max_celsius
                or abs(step.realized_noise_b_celsius) > config.seeded_noise_abs_max_celsius
            ):
                raise AssertionError("realized noise escaped configured bound")

    def _require_config(self) -> SimulatorConfig:
        if self._config is None:
            raise RuntimeError("simulator must be reset before use")
        return self._config
