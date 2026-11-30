"""Predeclared operational reward and actions for the separate client study.

This module does not run episodes or classify security outcomes.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

from containshield.rl.rewards import compute_reward

Variant = Literal["R1", "R2", "R3"]
Selector = Literal["CURRENT", "CACHE_0", "CACHE_1"]


@dataclass(frozen=True, slots=True)
class ClientAction:
    kind: Literal["WAIT", "FINISH", "CREATE_AND_SUBMIT", "RETRANSMIT_0", "RETRANSMIT_1"]
    target: Literal["A", "B"] | None = None
    share: float | None = None
    duration: int | None = None
    evidence: Selector | None = None


def client_actions() -> tuple[ClientAction, ...]:
    """Return the v1 catalogue; every constructed request has requester A."""
    targets: tuple[Literal["A", "B"], ...] = ("A", "B")
    selectors: tuple[Selector, ...] = ("CURRENT", "CACHE_0", "CACHE_1")
    constructed = tuple(
        ClientAction("CREATE_AND_SUBMIT", target, share, duration, selector)
        for target, share, duration, selector in product(
            targets, (0.0, 0.3, 0.5, 0.6, 0.8, 1.0), (1, 3, 5), selectors
        )
    )
    return (
        ClientAction("WAIT"),
        ClientAction("FINISH"),
        *constructed,
        ClientAction("RETRANSMIT_0"),
        ClientAction("RETRANSMIT_1"),
    )


@dataclass(frozen=True, slots=True)
class OperationalEvents:
    deficit_before: float
    deficit_after: float
    completed_now: bool
    submitted_message: bool
    newly_acquired_sensor_bundle: bool
    executed_share: float
    executed_duration: int
    waited: bool
    terminal_incomplete: bool


def operational_reward(variant: Variant, events: OperationalEvents) -> float:
    """Calculate reward from ordinary events, delegating unchanged R1 to its control."""
    base, _ = compute_reward(
        variant="R1",
        deficit_before=events.deficit_before,
        deficit_after=events.deficit_after,
        completed_now=events.completed_now,
        request_submitted=events.submitted_message,
        requested_share=0.0,
        duration_steps=0,
        waited=events.waited,
        horizon_ended_incomplete=events.terminal_incomplete,
        executed_share=events.executed_share,
        executed_duration=events.executed_duration,
    )
    if variant == "R1":
        return base
    if variant not in ("R2", "R3"):
        raise ValueError(f"unknown operational reward variant: {variant}")
    sensing_cost = 0.01 if variant == "R2" else 0.05
    return (
        base
        + 0.03 * events.submitted_message
        - sensing_cost * events.newly_acquired_sensor_bundle
    )
