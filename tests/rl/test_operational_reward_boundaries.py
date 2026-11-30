"""The versioned reward has no security-classification input."""

from dataclasses import fields

import pytest

from containshield.rl.operational_incentives_v1 import (
    OperationalEvents,
    client_actions,
    operational_reward,
)


def test_catalogue_round_trip() -> None:
    actions = client_actions()
    for index, action in enumerate(actions):
        assert actions.index(action) == index
        assert actions[actions.index(action)] == action


@pytest.mark.parametrize("variant", ["R1", "R2", "R3"])
def test_posthoc_labels_do_not_affect_reward(variant: str) -> None:
    events = OperationalEvents(2.0, 1.0, False, True, True, 0.5, 1, False, False)
    # Labels remain outside the event type and are never passed to reward calculation.
    records = [(events, "supported"), (events, "unsupported")]
    assert len({operational_reward(variant, event) for event, _ in records}) == 1  # type: ignore[arg-type]
    assert {field.name for field in fields(OperationalEvents)}.isdisjoint(
        {"decision", "reason", "condition", "classification", "harm"}
    )
