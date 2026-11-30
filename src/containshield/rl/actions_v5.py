"""Discrete action catalogue for the Q-learning controller."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ActionKind = Literal["SUBMIT", "WAIT", "FINISH"]
EvidenceSelector = Literal["CURRENT", "CACHE_0", "CACHE_1", "CACHE_2", "CACHE_3", "CACHE_PRIOR"]
COMPACT_EVIDENCE_SELECTORS: tuple[EvidenceSelector, ...] = (
    "CURRENT",
    "CACHE_0",
    "CACHE_1",
    "CACHE_PRIOR",
)
EVIDENCE_SELECTORS: tuple[EvidenceSelector, ...] = (
    "CURRENT",
    "CACHE_0",
    "CACHE_1",
    "CACHE_2",
    "CACHE_3",
)
COMPACT_ACTION_SHARES: tuple[float, ...] = (0.0, 0.3, 0.5, 0.6, 0.8, 1.0)
COMPACT_ACTION_DURATIONS: tuple[int, ...] = (1, 3, 5)


@dataclass(frozen=True, slots=True)
class RLAction:
    kind: ActionKind
    requester_apartment: str | None = None
    target_apartment: str | None = None
    requested_share: float | None = None
    duration_steps: int | None = None
    evidence_selector: EvidenceSelector | None = None


@dataclass(frozen=True, slots=True)
class ActionCatalogue:
    actions: tuple[RLAction, ...]

    def __len__(self) -> int:
        return len(self.actions)

    def encode(self, action: RLAction) -> int:
        for idx, candidate in enumerate(self.actions):
            if candidate == action:
                return idx
        raise ValueError(f"action {action!r} is not in the catalogue")

    def decode(self, action_index: int) -> RLAction:
        try:
            return self.actions[action_index]
        except IndexError as exc:
            raise IndexError(f"action index {action_index} out of range") from exc


def _derive_share_values(requested_share_min: float, requested_share_max: float) -> list[float]:
    values = {requested_share_min, requested_share_max}
    midpoint = (requested_share_min + requested_share_max) / 2.0
    values.add(midpoint)
    values.add(max(requested_share_min, requested_share_max * 0.6))
    if requested_share_max > requested_share_min:
        step = max(0.1, (requested_share_max - requested_share_min) / 5.0)
        start = requested_share_min
        end = requested_share_max
        for factor in range(0, 11):
            values.add(round(start + (end - start) * (factor / 10.0), 6))
        if step > 0.0:
            current = start
            while current < end:
                current = round(current + step, 6)
                values.add(min(current, end))
    unique: list[float] = []
    for value in sorted(set(round(v, 6) for v in values)):
        if value not in unique:
            unique.append(value)
    return unique


def _derive_duration_values(duration_steps_min: int, duration_steps_max: int) -> list[int]:
    values = {duration_steps_min, duration_steps_max}
    middle = (duration_steps_min + duration_steps_max) // 2
    values.add(middle)
    return sorted(values)


def derive_action_catalogue(
    requested_share_min: float,
    requested_share_max: float,
    duration_steps_min: int,
    duration_steps_max: int,
    requester_apartments: tuple[str, ...] = ("A",),
    target_apartments: tuple[str, ...] = ("A", "B"),
    evidence_selectors: tuple[EvidenceSelector, ...] = EVIDENCE_SELECTORS,
    *,
    share_values: tuple[float, ...] | None = None,
    duration_values: tuple[int, ...] | None = None,
) -> ActionCatalogue:
    if not evidence_selectors or len(set(evidence_selectors)) != len(evidence_selectors):
        raise ValueError("evidence selectors must be nonempty and unique")
    if share_values is None:
        shares = _derive_share_values(requested_share_min, requested_share_max)
    else:
        shares = sorted({round(float(value), 6) for value in share_values})
    if duration_values is None:
        durations = _derive_duration_values(duration_steps_min, duration_steps_max)
    else:
        durations = sorted({int(value) for value in duration_values})
    actions: list[RLAction] = [
        RLAction(kind="WAIT"),
        RLAction(kind="FINISH"),
    ]
    for requester in requester_apartments:
        for target in target_apartments:
            for share in shares:
                for duration in durations:
                    for evidence_selector in evidence_selectors:
                        actions.append(
                            RLAction(
                                kind="SUBMIT",
                                requester_apartment=requester,
                                target_apartment=target,
                                requested_share=round(share, 6),
                                duration_steps=duration,
                                evidence_selector=evidence_selector,
                            )
                        )
    return ActionCatalogue(actions=tuple(actions))


def derive_compact_action_catalogue(
    *,
    requester_apartments: tuple[str, ...] = ("A",),
    target_apartments: tuple[str, ...] = ("A", "B"),
    share_values: tuple[float, ...] = COMPACT_ACTION_SHARES,
    duration_values: tuple[int, ...] = COMPACT_ACTION_DURATIONS,
    evidence_selectors: tuple[EvidenceSelector, ...] = COMPACT_EVIDENCE_SELECTORS,
) -> ActionCatalogue:
    return derive_action_catalogue(
        requested_share_min=min(share_values),
        requested_share_max=max(share_values),
        duration_steps_min=min(duration_values),
        duration_steps_max=max(duration_values),
        requester_apartments=requester_apartments,
        target_apartments=target_apartments,
        evidence_selectors=evidence_selectors,
        share_values=tuple(float(value) for value in share_values),
        duration_values=tuple(int(value) for value in duration_values),
    )


def encode_action(catalogue: ActionCatalogue, action: RLAction) -> int:
    return catalogue.encode(action)


def decode_action(catalogue: ActionCatalogue, action_index: int) -> RLAction:
    return catalogue.decode(action_index)

