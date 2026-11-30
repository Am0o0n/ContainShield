"""Tests for the isolated operational-incentive definitions."""

from dataclasses import replace

import pytest

from containshield.rl.operational_incentives_v1 import (
    OperationalEvents,
    client_actions,
    operational_reward,
)
from containshield.rl.rewards import compute_reward


def test_client_action_count_and_dimensions() -> None:
    actions = client_actions()
    assert len(actions) == 2 + 2 * 6 * 3 * 3 + 2 == 112
    assert len(set(actions)) == len(actions)
    assert [action.kind for action in actions[-2:]] == ["RETRANSMIT_0", "RETRANSMIT_1"]


def test_rewards_use_signed_progress_and_actual_energy() -> None:
    events = OperationalEvents(2.0, 2.5, False, True, True, 0.5, 3, False, False)
    assert operational_reward("R1", events) == pytest.approx(-2.065)
    assert operational_reward("R2", events) == pytest.approx(-2.045)
    assert operational_reward("R3", events) == pytest.approx(-2.085)
    denied = replace(events, executed_share=0.0, executed_duration=0)
    assert operational_reward("R2", denied) == pytest.approx(-2.03)


def test_r1_delegates_to_unchanged_control() -> None:
    events = OperationalEvents(3.0, 2.0, True, True, True, 0.8, 5, False, False)
    expected, _ = compute_reward(
        variant="R1", deficit_before=3.0, deficit_after=2.0, completed_now=True,
        request_submitted=True, requested_share=0.8, duration_steps=5,
        waited=False, horizon_ended_incomplete=False, executed_share=0.8, executed_duration=5,
    )
    assert operational_reward("R1", events) == expected


def test_sensing_cost_is_event_based() -> None:
    events = OperationalEvents(1.0, 1.0, False, True, False, 0.0, 0, False, False)
    acquired = replace(events, newly_acquired_sensor_bundle=True)
    assert operational_reward("R2", acquired) == pytest.approx(
        operational_reward("R2", events) - 0.01
    )
    assert operational_reward("R3", acquired) == pytest.approx(
        operational_reward("R3", events) - 0.05
    )
