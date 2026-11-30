"""Shared-heater reward variants for tabular Q-learning."""

from __future__ import annotations

import math
from typing import Literal, overload

RewardVariant = Literal["R0", "R1", "R2", "R3"]
LegacyRewardVariant = Literal["R0", "R2", "R3"]

REWARD_VARIANTS: dict[RewardVariant, dict[str, float]] = {
    "R0": {
        "comfort_weight": 2.0,
        "completion_bonus": 5.0,
        "request_cost": 0.02,
        "energy_cost": 0.01,
        "wait_cost": 0.005,
        "incomplete_penalty": 2.0,
    },
    "R1": {
        "progress_weight": 4.0,
        "completion_bonus": 8.0,
        "request_cost": 0.05,
        "energy_cost": 0.01,
        "wait_cost": 0.01,
        "incomplete_penalty": 4.0,
    },
    "R2": {
        "comfort_weight": 2.0,
        "completion_bonus": 8.0,
        "request_cost": 0.005,
        "energy_cost": 0.002,
        "wait_cost": 0.01,
        "incomplete_penalty": 4.0,
    },
    "R3": {
        "comfort_weight": 0.0,
        "completion_bonus": 8.0,
        "request_cost": 0.01,
        "energy_cost": 0.002,
        "wait_cost": 0.002,
        "incomplete_penalty": 3.0,
    },
}


@overload
def compute_reward(
    *,
    variant: Literal["R1"],
    deficit_before: float,
    deficit_after: float,
    completed_now: bool,
    request_submitted: bool,
    requested_share: float,
    duration_steps: int,
    waited: bool,
    horizon_ended_incomplete: bool,
    executed_share: float,
    executed_duration: int,
) -> tuple[float, dict[str, float]]: ...


@overload
def compute_reward(
    *,
    variant: LegacyRewardVariant,
    deficit_before: float,
    deficit_after: float,
    completed_now: bool,
    request_submitted: bool,
    requested_share: float,
    duration_steps: int,
    waited: bool,
    horizon_ended_incomplete: bool,
    executed_share: float | None = None,
    executed_duration: int | None = None,
) -> tuple[float, dict[str, float]]: ...


def compute_reward(
    *,
    variant: RewardVariant,
    deficit_before: float,
    deficit_after: float,
    completed_now: bool,
    request_submitted: bool,
    requested_share: float,
    duration_steps: int,
    waited: bool,
    horizon_ended_incomplete: bool,
    executed_share: float | None = None,
    executed_duration: int | None = None,
) -> tuple[float, dict[str, float]]:
    config = REWARD_VARIANTS[variant]
    progress_t = deficit_before - deficit_after
    comfort_gain = max(0.0, progress_t)
    if variant == "R1":
        if executed_share is None or executed_duration is None:
            raise ValueError("R1 requires actual executed share and duration")
        if (
            not math.isfinite(executed_share)
            or executed_share < 0.0
            or executed_share > 1.0
            or executed_duration < 0
        ):
            raise ValueError("R1 executed share and duration must be nonnegative and in range")
        if not request_submitted and (executed_share != 0.0 or executed_duration != 0):
            raise ValueError("R1 non-request actions cannot have executed heating")
        if executed_share > 0.0 and executed_duration == 0:
            raise ValueError("R1 positive executed share requires a positive duration")
        energy_cost = (
            config["energy_cost"] * executed_share * executed_duration
            if executed_share > 0.0 and executed_duration > 0
            else 0.0
        )
        reward = (
            config["progress_weight"] * progress_t
            + (config["completion_bonus"] if completed_now else 0.0)
            - (config["request_cost"] if request_submitted else 0.0)
            - energy_cost
            - (config["wait_cost"] if waited else 0.0)
            - (config["incomplete_penalty"] if horizon_ended_incomplete else 0.0)
        )
        components = {
            "progress_t": progress_t,
            "completion_bonus": config["completion_bonus"] if completed_now else 0.0,
            "request_cost": config["request_cost"] if request_submitted else 0.0,
            "energy_cost": energy_cost,
            "wait_cost": config["wait_cost"] if waited else 0.0,
            "incomplete_penalty": (
                config["incomplete_penalty"] if horizon_ended_incomplete else 0.0
            ),
            "progress_weight": config["progress_weight"],
        }
        return reward, components

    executed_share_value = requested_share if executed_share is None else float(executed_share)
    executed_duration_value = (
        duration_steps if executed_duration is None else int(executed_duration)
    )
    energy_cost = (
        config["energy_cost"] * executed_share_value * executed_duration_value
        if request_submitted and executed_share_value > 0.0 and executed_duration_value > 0
        else 0.0
    )
    reward = (
        config["comfort_weight"] * comfort_gain
        + (config["completion_bonus"] if completed_now else 0.0)
        - (config["request_cost"] if request_submitted else 0.0)
        - energy_cost
        - (config["wait_cost"] if waited else 0.0)
        - (config["incomplete_penalty"] if horizon_ended_incomplete else 0.0)
    )
    components = {
        "comfort_gain": comfort_gain,
        "completion_bonus": config["completion_bonus"] if completed_now else 0.0,
        "request_cost": config["request_cost"] if request_submitted else 0.0,
        "energy_cost": energy_cost,
        "wait_cost": config["wait_cost"] if waited else 0.0,
        "incomplete_penalty": (config["incomplete_penalty"] if horizon_ended_incomplete else 0.0),
        "comfort_weight": config["comfort_weight"],
    }
    return reward, components
