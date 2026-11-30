"""Sparse tabular Q-learning implementation."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from random import Random
from typing import Any

from containshield.rl.actions import ActionCatalogue


@dataclass(frozen=True, slots=True)
class EpsilonSchedule:
    name: str
    epsilon_start: float
    epsilon_min: float
    decay_fraction: float = 0.8

    def epsilon_for(self, episode_index: int, total_episodes: int) -> float:
        if total_episodes <= 0:
            return self.epsilon_min
        decay_steps = max(1, int(total_episodes * self.decay_fraction))
        progress = min(1.0, episode_index / decay_steps)
        return max(
            self.epsilon_min,
            self.epsilon_start * (1.0 - progress) + self.epsilon_min * progress,
        )


@dataclass(frozen=True, slots=True)
class QLearningConfig:
    alpha: float = 0.10
    gamma: float = 0.99
    epsilon_schedule: EpsilonSchedule = EpsilonSchedule(
        name="E1",
        epsilon_start=1.0,
        epsilon_min=0.05,
        decay_fraction=0.8,
    )


class TabularQLearning:
    def __init__(
        self,
        action_catalogue: ActionCatalogue,
        *,
        alpha: float = 0.10,
        gamma: float = 0.99,
        epsilon_schedule: EpsilonSchedule | None = None,
        seed: int = 0,
    ) -> None:
        self.action_catalogue = action_catalogue
        self.alpha = alpha
        self.gamma = gamma
        self.epsilon_schedule = epsilon_schedule or EpsilonSchedule("E1", 1.0, 0.05, 0.8)
        self._rng = Random(seed)
        self._q_table: dict[tuple[Any, ...], dict[int, float]] = {}
        self.update_count = 0

    @property
    def q_table(self) -> dict[tuple[Any, ...], dict[int, float]]:
        return self._q_table

    def get_q_values(self, state_key: tuple[Any, ...]) -> dict[int, float]:
        return self._q_table.setdefault(state_key, {})

    def choose_action(
        self,
        state_key: tuple[Any, ...],
        episode_index: int,
        total_episodes: int,
        available_actions: tuple[int, ...] | None = None,
    ) -> tuple[int, float, bool]:
        candidates_available = (
            tuple(range(len(self.action_catalogue)))
            if available_actions is None
            else available_actions
        )
        if not candidates_available or any(
            index < 0 or index >= len(self.action_catalogue) for index in candidates_available
        ):
            raise ValueError("available action indices must be nonempty and in range")
        epsilon = self.epsilon_schedule.epsilon_for(episode_index, total_episodes)
        q_values = self._q_table.get(state_key, {})
        available_values = {
            index: q_values.get(index, 0.0) for index in candidates_available
        }
        if not any(index in q_values for index in candidates_available):
            if epsilon == 0.0:
                return min(candidates_available), epsilon, False
            return self._rng.choice(candidates_available), epsilon, True
        if self._rng.random() < epsilon:
            action_index = self._rng.choice(candidates_available)
            return action_index, epsilon, True
        max_value = max(available_values.values())
        candidates = [
            idx for idx, value in available_values.items() if abs(value - max_value) < 1e-12
        ]
        action_index = self._rng.choice(candidates)
        return action_index, epsilon, False

    def update(
        self,
        state_key: tuple[Any, ...],
        action_index: int,
        reward: float,
        next_state_key: tuple[Any, ...],
        *,
        terminal: bool = False,
    ) -> float:
        current = self.get_q_values(state_key)
        previous = current.get(action_index, 0.0)
        next_values = self.get_q_values(next_state_key)
        td_target = reward
        if not terminal:
            td_target += self.gamma * max(next_values.values(), default=0.0)
        updated = previous + self.alpha * (td_target - previous)
        current[action_index] = updated
        self.update_count += 1
        return updated

    def freeze(self) -> None:
        self.alpha = 0.0
        self.epsilon_schedule = EpsilonSchedule(
            self.epsilon_schedule.name,
            0.0,
            0.0,
            self.epsilon_schedule.decay_fraction,
        )

    def hash_table(self) -> str:
        canonical: dict[str, dict[str, float]] = {}
        for state_key, values in self._q_table.items():
            canonical[json.dumps(state_key, sort_keys=True, separators=(",", ":"), default=str)] = {
                str(k): float(v) for k, v in values.items()
            }
        payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def q_values_for_state(self, state_key: tuple[Any, ...]) -> dict[int, float]:
        return self._q_table.get(state_key, {})

    def saved_state(self) -> dict[str, Any]:
        return {"alpha": self.alpha, "gamma": self.gamma, "epsilon": self.epsilon_schedule}

    def deterministic_action(
        self,
        state_key: tuple[Any, ...],
        available_actions: tuple[int, ...] | None = None,
    ) -> int:
        allowed = (
            tuple(range(len(self.action_catalogue)))
            if available_actions is None
            else available_actions
        )
        if not allowed or any(
            index < 0 or index >= len(self.action_catalogue) for index in allowed
        ):
            raise ValueError("available action indices must be nonempty and in range")
        q_values = self._q_table.get(state_key, {})
        max_value = max(q_values.get(index, 0.0) for index in allowed)
        candidates = [
            index
            for index in allowed
            if abs(q_values.get(index, 0.0) - max_value) < 1e-12
        ]
        return min(candidates)

    def __len__(self) -> int:
        return sum(len(values) for values in self._q_table.values())
