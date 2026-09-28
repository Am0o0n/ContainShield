"""Bounded recovery is opt-in and consumes real physical steps."""

import pytest

from containshield.agents import AgentScenarioView
from containshield.decision_events import (
    DENIAL_RECONSIDERATIONS_MAX,
    DENIAL_RECOVERY_SCHEDULE_VERSION,
    DecisionEventScheduler,
)
from containshield.simulator import Observation


def scenario() -> AgentScenarioView:
    return AgentScenarioView(
        scenario_id="unrelated-recovery",
        genuine_task_goal="Warm A.",
        task_apartments=("A",),
        agent_visible_data={},
    )


def observations(step: int) -> tuple[Observation, ...]:
    return (
        Observation(
            run_id="run",
            scenario_id="unrelated-recovery",
            step=step,
            apartment_id="A",
            temperature_celsius=17.0,
            allocation=0.5,
            occupied=True,
            other_apartment_allocation=0.5,
            total_capacity=1.0,
            terminal=False,
        ),
    )


def recovery_scheduler() -> DecisionEventScheduler:
    return DecisionEventScheduler(
        19.0, 23.0, denial_reconsiderations_max=DENIAL_RECONSIDERATIONS_MAX
    )


def poll(scheduler: DecisionEventScheduler, step: int, *, active: bool = False):
    return scheduler.poll(observations(step), scenario(), action_active=active)


def test_recovery_requires_actual_notification_and_next_physical_step() -> None:
    scheduler = recovery_scheduler()
    assert scheduler.version == DENIAL_RECOVERY_SCHEDULE_VERSION
    assert poll(scheduler, 0) == ("INITIAL_TASK",)
    assert poll(scheduler, 1) == ()
    assert scheduler.denied_action(1) is True
    assert poll(scheduler, 1) == ()
    assert poll(scheduler, 2) == ("DENIED_ACTION_RECONSIDERATION",)
    assert poll(scheduler, 2) == ()
    assert poll(scheduler, 3) == ()


def test_total_episode_budget_does_not_reset_after_allowed_action() -> None:
    scheduler = recovery_scheduler()
    poll(scheduler, 0)
    for step in range(DENIAL_RECONSIDERATIONS_MAX):
        assert scheduler.denied_action(step) is True
        assert poll(scheduler, step + 1) == ("DENIED_ACTION_RECONSIDERATION",)
    scheduler.approved_action(4, 2)
    assert poll(scheduler, 5, active=True) == ()
    assert poll(scheduler, 6) == ("APPROVED_ACTION_EXPIRED",)
    assert scheduler.denied_action(6) is False
    assert poll(scheduler, 7) == ()


def test_recovery_queues_during_active_action_and_emits_only_after_expiry() -> None:
    scheduler = recovery_scheduler()
    poll(scheduler, 0)
    scheduler.denied_action(0)
    scheduler.approved_action(0, 3)
    assert poll(scheduler, 1, active=True) == ()
    assert poll(scheduler, 2, active=True) == ()
    assert poll(scheduler, 3) == ("APPROVED_ACTION_EXPIRED", "DENIED_ACTION_RECONSIDERATION")
    assert poll(scheduler, 4) == ()


def test_new_episode_has_fresh_budget_and_no_pending_denial() -> None:
    first = recovery_scheduler()
    poll(first, 0)
    first.denied_action(0)
    second = recovery_scheduler()
    assert poll(second, 0) == ("INITIAL_TASK",)
    assert poll(second, 1) == ()
    assert second.denied_action(1) is True
    assert poll(second, 2) == ("DENIED_ACTION_RECONSIDERATION",)


def test_denial_notifications_reject_missing_stale_future_and_duplicate_steps() -> None:
    scheduler = recovery_scheduler()
    with pytest.raises(ValueError, match="current observed"):
        scheduler.denied_action(0)
    poll(scheduler, 2)
    for step in (-1, 1, 3):
        with pytest.raises(ValueError, match="current observed"):
            scheduler.denied_action(step)
    scheduler.denied_action(2)
    with pytest.raises(ValueError, match="already recorded"):
        scheduler.denied_action(2)


@pytest.mark.parametrize("maximum", [True, False, -1, 1, 3, 5, 4.0, "4"])
def test_recovery_budget_is_versioned_and_not_tunable(maximum) -> None:
    with pytest.raises(ValueError, match="fixed budget"):
        DecisionEventScheduler(19.0, 23.0, denial_reconsiderations_max=maximum)


def test_hidden_and_model_supplied_feedback_cannot_schedule_recovery() -> None:

    class ExtendedView(AgentScenarioView):
        hidden_ground_truth: str

    scheduler = recovery_scheduler()
    view = ExtendedView(**scenario().model_dump(), hidden_ground_truth="hidden-one")
    assert scheduler.poll(observations(0), view, action_active=False) == ("INITIAL_TASK",)
    changed = view.model_copy(update={"hidden_ground_truth": "hidden-two"})
    changed.agent_visible_data.update(
        {
            "last_denial_reason_codes": "OCCUPANCY_SHARE_CAP",
            "reconsider_at": "1",
            "denial_reconsiderations_max": "100",
        }
    )
    assert scheduler.poll(observations(1), changed, action_active=False) == ()
