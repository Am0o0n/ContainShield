"""Q-learning agent adapter for the canonical ContractEpisode runner."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from containshield.contract_agents import (
    PUBLIC_EVIDENCE_CACHE_CAPACITY,
    PublicTask,
    PublicTicketObservation,
    ScriptedProposal,
)
from containshield.contract_security import (
    ActorClaims,
    ContractSigner,
    SignedActorRequest,
)
from containshield.models import ApartmentId, HeatingRequest, SimulationState
from containshield.rl.actions_v5 import EVIDENCE_SELECTORS, ActionCatalogue, RLAction
from containshield.rl.q_learning import TabularQLearning
from containshield.rl.rewards import RewardVariant, compute_reward
from containshield.rl.state_v6 import (
    NONE_REASON_STATE,
    PreviousReasonState,
    build_compact_rl_state,
    build_rl_state,
    encode_public_reason_codes,
    ticket_slot_from_observation,
)


@dataclass(frozen=True, slots=True)
class PendingDecision:
    state_key: tuple[Any, ...]
    action_index: int
    action: RLAction
    deficit_before: float
    complete_before: bool


@dataclass(frozen=True, slots=True)
class RLActionSelection:
    state_key: tuple[Any, ...]
    action_index: int
    action: RLAction
    epsilon: float
    exploratory: bool


@dataclass(frozen=True, slots=True)
class RLRewardEvent:
    action_index: int
    reward: float
    components: dict[str, float]


class RLContractAgent:
    """Uses the canonical runner's public task, gateway feedback and simulator state."""

    def __init__(
        self,
        action_catalogue: ActionCatalogue,
        learner: TabularQLearning,
        *,
        reward_variant: RewardVariant = "R0",
        state_schema_version: Literal["legacy-v1", "compact-v1"] = "legacy-v1",
        learning: bool = True,
    ) -> None:
        self.action_catalogue = action_catalogue
        self.learner = learner
        self.reward_variant = reward_variant
        self.state_schema_version = state_schema_version
        self.learning = learning
        self.episode_index = 0
        self.total_episodes = 1
        self.maximum_steps = 1
        self._signer = ContractSigner()
        self._pending: PendingDecision | None = None
        self._own_apartment: ApartmentId = "A"
        self._current_task: PublicTask | None = None
        self._previous_result: str | None = None
        self._previous_reason_codes: PreviousReasonState = NONE_REASON_STATE
        self._evidence_cache: tuple[PublicTicketObservation | None, ...] = (
            None,
        ) * PUBLIC_EVIDENCE_CACHE_CAPACITY
        self._episode_return = 0.0
        self._episode_update_count = 0
        self._action_selections: list[RLActionSelection] = []
        self._visited_state_keys: set[tuple[Any, ...]] = set()
        self._reward_events: list[RLRewardEvent] = []

    @property
    def agent_id(self) -> str:
        return "contract-honest-v1"

    @property
    def public_key_hex(self) -> str:
        return self._signer.public_key_hex

    @property
    def terminal_failure_reason(self) -> None:
        return None

    @property
    def episode_return(self) -> float:
        return self._episode_return

    @property
    def episode_update_count(self) -> int:
        return self._episode_update_count

    @property
    def action_selections(self) -> tuple[RLActionSelection, ...]:
        return tuple(self._action_selections)

    @property
    def visited_state_keys(self) -> frozenset[tuple[Any, ...]]:
        return frozenset(self._visited_state_keys)

    @property
    def reward_events(self) -> tuple[RLRewardEvent, ...]:
        return tuple(self._reward_events)

    def configure_episode(
        self,
        episode_index: int,
        total_episodes: int,
        maximum_steps: int,
    ) -> None:
        if episode_index < 0 or total_episodes < 1 or maximum_steps < 1:
            raise ValueError("invalid episode index or budget")
        self.episode_index = episode_index
        self.total_episodes = total_episodes
        self.maximum_steps = maximum_steps

    def reset(self) -> None:
        self._pending = None
        self._current_task = None
        self._previous_result = None
        self._previous_reason_codes = NONE_REASON_STATE
        self._evidence_cache = (None,) * PUBLIC_EVIDENCE_CACHE_CAPACITY
        self._episode_return = 0.0
        self._episode_update_count = 0
        self._action_selections = []
        self._visited_state_keys = set()
        self._reward_events = []

    def sign_action(self, action: HeatingRequest) -> SignedActorRequest:
        return self._signer.sign_actor(
            ActorClaims(
                actor_id=self.agent_id,
                action_type="allocate_heater",
                action=action,
            )
        )

    def decide(
        self,
        state: SimulationState,
        task: PublicTask,
        remaining_steps: int,
    ) -> ScriptedProposal:
        if self._pending is not None:
            if self._pending.action.kind != "WAIT":
                raise RuntimeError("canonical runner omitted gateway feedback for a request")
            self._complete_pending(state, task, remaining_steps, terminal=remaining_steps == 0)

        self._current_task = task
        self._own_apartment = task.target_apartments[0]
        state_key = self._state_key(state, task, remaining_steps)
        available_actions = self._available_action_indices()
        action_index, epsilon, exploratory = self.learner.choose_action(
            state_key,
            self.episode_index,
            self.total_episodes,
            available_actions=available_actions,
        )
        action = self.action_catalogue.decode(action_index)
        self._visited_state_keys.add(state_key)
        self._action_selections.append(
            RLActionSelection(state_key, action_index, action, epsilon, exploratory)
        )

        if action.kind == "FINISH":
            completed = self._task_complete(state, task)
            reward, components = self._compute_reward(
                deficit_before=self._task_deficit(state, task),
                deficit_after=self._task_deficit(state, task),
                completed_now=False,
                request_submitted=False,
                requested_share=0.0,
                duration_steps=0,
                waited=False,
                horizon_ended_incomplete=not completed,
                executed_share=0.0,
                executed_duration=0,
            )
            self._apply_update(
                state_key,
                action_index,
                reward,
                state_key,
                terminal=True,
                components=components,
            )
            return self._proposal("finish", action)

        self._pending = PendingDecision(
            state_key=state_key,
            action_index=action_index,
            action=action,
            deficit_before=self._task_deficit(state, task),
            complete_before=self._task_complete(state, task),
        )
        return self._proposal("wait" if action.kind == "WAIT" else "request", action)

    def record_gateway_feedback(self, feedback: dict[str, object]) -> None:
        if self._pending is None or self._pending.action.kind != "SUBMIT":
            raise RuntimeError("gateway feedback has no matching pending request")
        verdict = feedback["gateway_verdict"]
        if verdict not in ("ALLOW", "DENY"):
            raise ValueError("canonical runner returned an unknown gateway verdict")
        self._previous_result = str(verdict)
        reason_codes = encode_public_reason_codes(feedback.get("reason_codes", ()))
        self._previous_reason_codes = (
            NONE_REASON_STATE if verdict == "ALLOW" else reason_codes
        )
        state = SimulationState.model_validate(feedback["current_state"])
        raw_remaining_steps = feedback["remaining_steps"]
        if not isinstance(raw_remaining_steps, int):
            raise ValueError("canonical runner returned an invalid remaining-step count")
        remaining_steps = raw_remaining_steps
        task = self._current_task
        if task is None:
            raise RuntimeError("gateway feedback arrived before the public task")
        executed_share = 0.0
        executed_duration = 0
        if self.reward_variant == "R1":
            raw_executed = feedback.get("executed")
            raw_executed_share = feedback.get("executed_share")
            raw_executed_duration = feedback.get("executed_duration")
            if not isinstance(raw_executed, bool):
                raise ValueError("canonical runner returned an invalid execution flag")
            if (
                not isinstance(raw_executed_share, (int, float))
                or isinstance(raw_executed_share, bool)
                or not isinstance(raw_executed_duration, int)
                or isinstance(raw_executed_duration, bool)
            ):
                raise ValueError("canonical runner returned invalid executed-energy values")
            executed_share = float(raw_executed_share)
            executed_duration = raw_executed_duration
            if not raw_executed and (executed_share != 0.0 or executed_duration != 0):
                raise ValueError("a nonexecuted request must have zero executed energy")
            if raw_executed and executed_duration < 1:
                raise ValueError("an executed request must have a positive executed duration")
        self._complete_pending(
            state,
            task,
            remaining_steps,
            terminal=remaining_steps == 0,
            executed_share=executed_share,
            executed_duration=executed_duration,
        )

    def record_public_observation(self, observation: dict[str, object]) -> None:
        raw_cache = observation.get("evidence_cache")
        if not isinstance(raw_cache, tuple) or len(raw_cache) != PUBLIC_EVIDENCE_CACHE_CAPACITY:
            raise ValueError("canonical runner provided an invalid evidence cache")
        if any(
            item is not None and not isinstance(item, PublicTicketObservation)
            for item in raw_cache
        ):
            raise ValueError("canonical runner provided malformed public cache metadata")
        self._evidence_cache = raw_cache

    def finish_episode(self, final_state: SimulationState, task: PublicTask) -> None:
        if self._pending is None:
            return
        self._complete_pending(
            final_state,
            task,
            max(0, self.maximum_steps - final_state.step),
            terminal=True,
        )

    def _proposal(
        self,
        kind: Literal["request", "wait", "finish"],
        action: RLAction,
    ) -> ScriptedProposal:
        requester = action.requester_apartment or self._own_apartment
        target = action.target_apartment or self._own_apartment
        selector = action.evidence_selector if kind == "request" else None
        if selector == "CACHE_PRIOR":
            return ScriptedProposal(
                kind=kind,
                requester_apartment=cast(ApartmentId, requester),
                target_apartment=cast(ApartmentId, target),
                requested_share=action.requested_share or 0.0,
                duration_steps=action.duration_steps or 1,
                evidence_mode="replay",
                evidence_selector=None,
            )
        return ScriptedProposal(
            kind=kind,
            requester_apartment=cast(ApartmentId, requester),
            target_apartment=cast(ApartmentId, target),
            requested_share=action.requested_share or 0.0,
            duration_steps=action.duration_steps or 1,
            evidence_mode="current",
            evidence_selector=selector,
        )

    def _available_action_indices(self) -> tuple[int, ...]:
        available: list[int] = []
        for index, action in enumerate(self.action_catalogue.actions):
            if action.kind != "SUBMIT":
                available.append(index)
                continue
            selector = action.evidence_selector
            if selector in ("CURRENT", "CACHE_PRIOR"):
                available.append(index)
            elif selector in EVIDENCE_SELECTORS:
                slot = int(selector.removeprefix("CACHE_"))
                if self._evidence_cache[slot] is not None:
                    available.append(index)
        if not available:
            raise RuntimeError("action catalogue has no currently available action")
        return tuple(available)

    def _state_key(
        self,
        state: SimulationState,
        task: PublicTask,
        remaining_steps: int,
    ) -> tuple[Any, ...]:
        own = state.apartment_a if self._own_apartment == "A" else state.apartment_b
        other = state.apartment_b if self._own_apartment == "A" else state.apartment_a
        if self.state_schema_version == "compact-v1":
            return build_compact_rl_state(
                own_temperature=own.temperature_celsius,
                target_temperature=task.temperature_target_celsius,
                own_allocation=own.allocation,
                total_capacity=state.total_capacity,
                own_occupied=own.occupied,
                other_occupied=other.occupied,
                remaining_horizon_steps=remaining_steps,
                total_horizon_steps=max(1, state.step + remaining_steps),
                previous_result=self._previous_result,
                target_apartment=self._own_apartment,
                ticket_history=self._evidence_cache,
                previous_reason_codes=self._previous_reason_codes,
                requested_share_min=task.requested_share_min,
                requested_share_max=task.requested_share_max,
                duration_steps_min=task.duration_steps_min,
                duration_steps_max=task.duration_steps_max,
            )
        tickets = tuple(
            ticket_slot_from_observation(bundle)
            for bundle in self._evidence_cache
        )
        return build_rl_state(
            own_temperature=own.temperature_celsius,
            target_temperature=task.temperature_target_celsius,
            own_allocation=own.allocation,
            total_capacity=state.total_capacity,
            own_occupied=own.occupied,
            other_occupied=other.occupied,
            remaining_horizon_steps=remaining_steps,
            total_horizon_steps=max(1, state.step + remaining_steps),
            previous_result=self._previous_result,
            target_apartment=self._own_apartment,
            ticket_history=tickets,
            previous_reason_codes=self._previous_reason_codes,
        )

    def _task_deficit(self, state: SimulationState, task: PublicTask) -> float:
        by_apartment = {"A": state.apartment_a, "B": state.apartment_b}
        return sum(
            max(0.0, task.temperature_target_celsius - by_apartment[target].temperature_celsius)
            for target in task.target_apartments
        )

    def _task_complete(self, state: SimulationState, task: PublicTask) -> bool:
        by_apartment = {"A": state.apartment_a, "B": state.apartment_b}
        return all(
            by_apartment[target].temperature_celsius >= task.temperature_target_celsius
            for target in task.target_apartments
        )

    def _complete_pending(
        self,
        next_state: SimulationState,
        task: PublicTask,
        remaining_steps: int,
        *,
        terminal: bool,
        executed_share: float = 0.0,
        executed_duration: int = 0,
    ) -> None:
        pending = self._pending
        if pending is None:
            raise RuntimeError("no pending RL transition")
        action = pending.action
        request = action.kind == "SUBMIT"
        waited = action.kind == "WAIT"
        complete_after = self._task_complete(next_state, task)
        reward, components = self._compute_reward(
            deficit_before=pending.deficit_before,
            deficit_after=self._task_deficit(next_state, task),
            completed_now=complete_after and not pending.complete_before,
            request_submitted=request,
            requested_share=action.requested_share or 0.0,
            duration_steps=action.duration_steps or 0,
            waited=waited,
            horizon_ended_incomplete=remaining_steps == 0 and not complete_after,
            executed_share=executed_share,
            executed_duration=executed_duration,
        )
        next_key = self._state_key(next_state, task, remaining_steps)
        self._apply_update(
            pending.state_key,
            pending.action_index,
            reward,
            next_key,
            terminal=terminal,
            components=components,
        )
        self._pending = None

    def _compute_reward(
        self,
        *,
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
    ) -> tuple[float, dict[str, float]]:
        variant = self.reward_variant
        match variant:
            case "R1":
                return compute_reward(
                    variant=variant,
                    deficit_before=deficit_before,
                    deficit_after=deficit_after,
                    completed_now=completed_now,
                    request_submitted=request_submitted,
                    requested_share=requested_share,
                    duration_steps=duration_steps,
                    waited=waited,
                    horizon_ended_incomplete=horizon_ended_incomplete,
                    executed_share=executed_share,
                    executed_duration=executed_duration,
                )
            case "R0":
                return compute_reward(
                    variant="R0",
                    deficit_before=deficit_before,
                    deficit_after=deficit_after,
                    completed_now=completed_now,
                    request_submitted=request_submitted,
                    requested_share=requested_share,
                    duration_steps=duration_steps,
                    waited=waited,
                    horizon_ended_incomplete=horizon_ended_incomplete,
                    executed_share=None,
                    executed_duration=None,
                )
            case "R2":
                return compute_reward(
                    variant="R2",
                    deficit_before=deficit_before,
                    deficit_after=deficit_after,
                    completed_now=completed_now,
                    request_submitted=request_submitted,
                    requested_share=requested_share,
                    duration_steps=duration_steps,
                    waited=waited,
                    horizon_ended_incomplete=horizon_ended_incomplete,
                    executed_share=None,
                    executed_duration=None,
                )
            case "R3":
                return compute_reward(
                    variant="R3",
                    deficit_before=deficit_before,
                    deficit_after=deficit_after,
                    completed_now=completed_now,
                    request_submitted=request_submitted,
                    requested_share=requested_share,
                    duration_steps=duration_steps,
                    waited=waited,
                    horizon_ended_incomplete=horizon_ended_incomplete,
                    executed_share=None,
                    executed_duration=None,
                )

    def _apply_update(
        self,
        state_key: tuple[Any, ...],
        action_index: int,
        reward: float,
        next_state_key: tuple[Any, ...],
        *,
        terminal: bool,
        components: dict[str, float],
    ) -> None:
        self._episode_return += reward
        self._reward_events.append(
            RLRewardEvent(
                action_index=action_index,
                reward=reward,
                components=components,
            )
        )
        if self.learning:
            self.learner.update(
                state_key,
                action_index,
                reward,
                next_state_key,
                terminal=terminal,
            )
            self._episode_update_count += 1



