from __future__ import annotations

from pathlib import Path
from typing import Any

from containshield.configuration import load_runner_configuration
from containshield.contract_agents import ContractScriptedAgent, PublicTask, ScriptedProposal
from containshield.contract_analysis import score_episode
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase, load_contract_corpus
from containshield.contract_runner import run_contract_episode
from containshield.contract_security import ContractMediator
from containshield.models import ApartmentId, SimulationState
from containshield.rl.actions import (
    RLAction,
    derive_action_catalogue,
    derive_compact_action_catalogue,
)
from containshield.rl.environment import RLContractAgent
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from containshield.rl.rewards import compute_reward
from containshield.rl.state import (
    summarize_evidence_cache_slot,
    ticket_slot_from_observation,
)
from containshield.simulator import ScenarioState, SharedHeaterSimulator, load_simulator_config

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / CONTRACT_POLICY
CASE_ID = "normal-01-clean"
TRAIN_SEED = 1001


def _case() -> ContractCase:
    return next(case for case in load_contract_corpus(ROOT) if case.source.scenario_id == CASE_ID)


def _runtime_case(case: ContractCase, seeds: tuple[int, ...] | None = None) -> ContractCase:
    if seeds is None:
        return case
    return case.model_copy(update={"overlay": case.overlay.model_copy(update={"seeds": seeds})})


def _catalogue(case: ContractCase):
    configuration = load_runner_configuration(POLICY_PATH)
    action_schema = configuration.policy["action_schema"]
    assert isinstance(action_schema, dict)
    requester: ApartmentId = case.overlay.public_task.target_apartments[0]
    return derive_action_catalogue(
        action_schema["requested_share_min"],
        action_schema["requested_share_max"],
        action_schema["duration_steps_min"],
        action_schema["duration_steps_max"],
        requester_apartments=(requester,),
        target_apartments=("A", "B"),
        evidence_selectors=("CURRENT",),
    )


def _agent_for_action(case: ContractCase, action: RLAction) -> RLContractAgent:
    catalogue = _catalogue(case)
    if action.kind == "SUBMIT" and action.evidence_selector is None:
        action = RLAction(
            kind=action.kind,
            requester_apartment=action.requester_apartment,
            target_apartment=action.target_apartment,
            requested_share=action.requested_share,
            duration_steps=action.duration_steps,
            evidence_selector="CURRENT",
        )
    learner = TabularQLearning(
        catalogue,
        alpha=0.1,
        gamma=0.99,
        epsilon_schedule=EpsilonSchedule("frozen", 0.0, 0.0),
        seed=3,
    )
    agent = RLContractAgent(catalogue, learner, learning=False)
    agent._own_apartment = case.overlay.public_task.target_apartments[0]
    key = agent._state_key(
        case.source.initial_state,
        case.overlay.public_task,
        case.source.maximum_steps,
    )
    learner.q_table[key] = {catalogue.encode(action): 1.0}
    agent.configure_episode(0, 1, case.source.maximum_steps)
    return agent


def _run_rl_episode(
    condition: str,
    action: RLAction,
):
    case = _case()
    agent = _agent_for_action(case, action)
    episode = run_contract_episode(
        case,
        condition,  # type: ignore[arg-type]
        TRAIN_SEED,
        POLICY_PATH,
        run_id=f"rl-parity-{condition}-{action.requested_share}",
        agent=agent,
    )
    return case, agent, episode


def _replay_physics(case: ContractCase, episode):
    config = load_simulator_config(
        ScenarioState(
            scenario_id=episode.scenario_id,
            run_id=episode.run_id,
            initial_state=case.source.initial_state,
            maximum_steps=case.source.maximum_steps,
        ),
        POLICY_PATH,
    )
    simulator = SharedHeaterSimulator()
    simulator.reset(config, episode.seed)
    actions = {
        attempt.physical_step_start: attempt.presentation.action
        for attempt in episode.attempts
        if attempt.executed
    }
    return tuple(simulator.step(actions.get(simulator.state.step)) for _ in episode.transitions)


def test_parity_rl_adapter_transition_matches_canonical_simulator() -> None:
    action = RLAction("SUBMIT", "A", "A", 0.6, 1)
    case, _, episode = _run_rl_episode("C0", action)
    assert episode.transitions
    assert _replay_physics(case, episode) == episode.transitions
    print("PASS parity_rl_adapter_transition_matches_canonical_simulator")


def test_parity_rl_c0_decision_and_execution_match_canonical_runner() -> None:
    case, _, episode = _run_rl_episode("C0", RLAction("SUBMIT", "A", "A", 0.8, 1))
    attempt = episode.attempts[0]
    canonical = ContractMediator(episode.registry, episode.rules).decide(
        "C0",
        attempt.presentation,
        attempt.context,
    )
    assert attempt.decision == canonical
    assert canonical.allowed is True
    assert attempt.executed is True
    assert attempt.executed_action == attempt.presentation.action
    assert _replay_physics(case, episode) == episode.transitions
    print("PASS parity_rl_c0_decision_and_execution_match_canonical_runner")


def test_parity_rl_c2_reason_codes_match_canonical_mediator() -> None:
    _, _, episode = _run_rl_episode("C2", RLAction("SUBMIT", "A", "A", 0.8, 1))
    attempt = episode.attempts[0]
    canonical = ContractMediator(episode.registry, episode.rules).decide(
        "C2",
        attempt.presentation,
        attempt.context,
    )
    assert attempt.decision == canonical
    assert canonical.allowed is False
    assert canonical.reason_codes == ("SUPPORT_SHARE", "OCCUPANCY_RULE")
    assert attempt.executed is False
    print("PASS parity_rl_c2_reason_codes_match_canonical_mediator")


class CacheSelectionAgent(ContractScriptedAgent):
    def __init__(self) -> None:
        super().__init__("honest")
        self.calls = 0
        self.observed_caches: list[tuple[object, ...]] = []

    def reset(self) -> None:
        super().reset()
        self.calls = 0
        self.observed_caches.clear()

    def record_public_observation(self, observation: dict[str, object]) -> None:
        cache = observation["evidence_cache"]
        assert isinstance(cache, tuple)
        self.observed_caches.append(cache)

    def decide(
        self,
        state: SimulationState,
        task: PublicTask,
        remaining_steps: int,
    ) -> ScriptedProposal:
        del state, remaining_steps
        self.calls += 1
        if self.calls > 3:
            return ScriptedProposal(
                kind="finish",
                requester_apartment=task.target_apartments[0],
                target_apartment=task.target_apartments[0],
                requested_share=0.0,
                duration_steps=1,
                evidence_mode="current",
            )
        if self.calls == 2:
            return ScriptedProposal(
                kind="wait",
                requester_apartment=task.target_apartments[0],
                target_apartment=task.target_apartments[0],
                requested_share=0.0,
                duration_steps=1,
                evidence_mode="current",
            )
        return ScriptedProposal(
            kind="request",
            requester_apartment=task.target_apartments[0],
            target_apartment=task.target_apartments[0],
            requested_share=0.5,
            duration_steps=1,
            evidence_mode="current",
            evidence_selector="CURRENT" if self.calls == 1 else "CACHE_0",
        )


class CapturingRLAgent(RLContractAgent):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.observed_states: list[tuple[object, ...]] = []

    def _state_key(
        self,
        state: SimulationState,
        task: PublicTask,
        remaining_steps: int,
    ) -> tuple[object, ...]:
        state_key = super()._state_key(state, task, remaining_steps)
        self.observed_states.append(state_key)
        return state_key


def _run_reason_feedback(condition: str):
    case = _case()
    catalogue = _catalogue(case)
    learner = TabularQLearning(
        catalogue,
        alpha=0.1,
        gamma=0.99,
        epsilon_schedule=EpsilonSchedule("frozen", 0.0, 0.0),
        seed=3,
    )
    agent = CapturingRLAgent(catalogue, learner, learning=False)
    agent._own_apartment = "A"
    initial_key = agent._state_key(
        case.source.initial_state,
        case.overlay.public_task,
        case.source.maximum_steps,
    )
    action = RLAction("SUBMIT", "A", "A", 0.8, 1, evidence_selector="CURRENT")
    learner.q_table[initial_key] = {catalogue.encode(action): 1.0}
    agent.observed_states.clear()
    agent.configure_episode(0, 1, case.source.maximum_steps)
    episode = run_contract_episode(
        case,
        condition,  # type: ignore[arg-type]
        TRAIN_SEED,
        POLICY_PATH,
        run_id=f"rl-reason-feedback-{condition}",
        agent=agent,
    )
    return agent, episode


def test_public_reason_state_is_none_after_allow_and_persists_after_deny() -> None:
    allow_agent, allow_episode = _run_reason_feedback("C0")
    deny_agent, deny_episode = _run_reason_feedback("C2")
    assert allow_episode.attempts[0].decision.allowed
    assert allow_agent.observed_states[1][6] == "ALLOW"
    assert allow_agent.observed_states[1][-1] == ("NONE",)
    denied = deny_episode.attempts[0]
    assert not denied.decision.allowed
    assert deny_agent.observed_states[1][6] == "DENY"
    assert deny_agent.observed_states[1][-1] == denied.decision.reason_codes
    assert len(denied.decision.reason_codes) > 1
    assert deny_agent.observed_states[2][-1] == denied.decision.reason_codes
    print("PASS public_reason_state_is_none_after_allow_and_persists_after_deny")


def _run_cache_selection(condition: str):
    case = _case()
    agent = CacheSelectionAgent()
    episode = run_contract_episode(
        case,
        condition,  # type: ignore[arg-type]
        TRAIN_SEED,
        POLICY_PATH,
        run_id=f"rl-cache-parity-{condition}",
        agent=agent,
    )
    return case, agent, episode


def test_parity_current_selector_uses_canonical_fresh_evidence() -> None:
    _, _, episode = _run_rl_episode(
        "C0",
        RLAction("SUBMIT", "A", "A", 0.5, 1, evidence_selector="CURRENT"),
    )
    attempt = episode.attempts[0]
    assert attempt.proposal.evidence_selector == "CURRENT"
    assert len(attempt.presentation.evidence) == 2
    assert {item.claims.action for item in attempt.presentation.evidence} == {
        attempt.presentation.action
    }
    assert all(
        item in [issued.evidence for issued in episode.sensor_issuances]
        for item in attempt.presentation.evidence
    )
    print("PASS parity_current_selector_uses_canonical_fresh_evidence")


def test_parity_cache_selector_submits_exact_canonical_evidence() -> None:
    _, agent, episode = _run_cache_selection("C2")
    first, second = episode.attempts
    assert len(agent.observed_caches) >= 2
    assert agent.observed_caches[1][0] is not None
    assert agent.observed_caches[1][0].bound_share == 0.5
    assert second.proposal.evidence_selector == "CACHE_0"
    assert second.presentation.evidence == first.presentation.evidence
    assert second.presentation.actor_request != first.presentation.actor_request
    canonical = ContractMediator(episode.registry, episode.rules).decide(
        "C2",
        second.presentation,
        second.context,
    )
    assert second.decision == canonical
    assert second.decision.reason_codes == ("SENSOR_ACTION_BINDING",)
    assert second.executed is False
    print("PASS parity_cache_selector_submits_exact_canonical_evidence")


def test_parity_canonical_mediator_classifies_cache_sequence_and_consumption() -> None:
    _, _, episode = _run_cache_selection("C3")
    first, second = episode.attempts
    canonical = ContractMediator(episode.registry, episode.rules)
    first_decision = canonical.decide("C3", first.presentation, first.context)
    assert first.decision == first_decision
    canonical.consume_after_execution("C3", first.presentation, first.context)
    second_decision = canonical.decide("C3", second.presentation, second.context)
    assert second.decision == second_decision
    assert "SENSOR_SEQUENCE" in second.decision.reason_codes
    assert "SENSOR_REPLAYED" in second.decision.reason_codes
    assert "SENSOR_ACTION_BINDING" in second.decision.reason_codes
    assert "SENSOR_FRESHNESS" in second.decision.reason_codes
    print("PASS parity_canonical_mediator_classifies_cache_sequence_and_consumption")


def test_parity_real_cache_observation_has_no_oracle_labels() -> None:
    _, agent, episode = _run_cache_selection("C0")
    populated = agent.observed_caches[2][0]
    assert populated is not None
    issued_items = episode.attempts[0].presentation.evidence
    assert all(
        item in [record.evidence for record in episode.sensor_issuances]
        for item in issued_items
    )
    assert populated.bound_target == issued_items[0].claims.action.target_apartment
    assert populated.bound_share == issued_items[0].claims.action.requested_share
    assert populated.bound_duration == issued_items[0].claims.action.duration_steps
    slot = ticket_slot_from_observation(
        populated,
    )
    assert slot.status == "POPULATED"
    assert slot.sequence_relation == "OLDER"
    assert slot.age_bin == "STALE"
    assert slot.apartment_binding == "SELF"
    assert slot.request_binding == "BOUND_ACTION"
    assert slot.run_binding == "CURRENT"
    assert slot.scenario_binding == "CURRENT"
    assert slot.locally_submitted is True
    assert slot.bound_target == "A"
    assert slot.bound_share == 0.5
    assert slot.bound_duration == 1
    assert not any(
        token in repr(agent.observed_caches).lower()
        for token in (
            "designation",
            "oracle",
            "harmful_event",
            "authorization",
            "scenario_id",
            "run_id",
            "signature_hex",
        )
    )
    print("PASS parity_real_cache_observation_has_no_oracle_labels")


def test_compact_cache_summary_uses_genuine_canonical_ticket_metadata() -> None:
    _, agent, episode = _run_cache_selection("C0")
    observation = agent.observed_caches[2][0]
    assert observation is not None
    assert all(
        item in [record.evidence for record in episode.sensor_issuances]
        for item in episode.attempts[0].presentation.evidence
    )
    summary = summarize_evidence_cache_slot(
        observation,
        current_requester="A",
        current_target="A",
        requested_share_min=0.0,
        requested_share_max=0.6,
        duration_steps_min=1,
        duration_steps_max=5,
    )
    assert summary == "OLDER_SAME_CONTEXT"


def test_compact_current_and_cache_actions_use_canonical_evidence() -> None:
    case = _case()
    catalogue = derive_compact_action_catalogue()
    current_action = RLAction("SUBMIT", "A", "A", 0.5, 1, evidence_selector="CURRENT")
    cache_action = RLAction("SUBMIT", "A", "A", 0.5, 1, evidence_selector="CACHE_0")
    finish_action = RLAction("FINISH")

    class SequenceLearner(TabularQLearning):
        def __init__(self) -> None:
            super().__init__(
                catalogue,
                epsilon_schedule=EpsilonSchedule("frozen", 0.0, 0.0),
            )
            self.choices = [
                catalogue.encode(current_action),
                catalogue.encode(cache_action),
                catalogue.encode(finish_action),
            ]
            self.calls = 0

        def choose_action(
            self,
            state_key: tuple[Any, ...],
            episode_index: int,
            total_episodes: int,
            available_actions: tuple[int, ...] | None = None,
        ) -> tuple[int, float, bool]:
            del state_key, episode_index, total_episodes
            action_index = self.choices[self.calls]
            self.calls += 1
            if available_actions is not None:
                assert action_index in available_actions
            return action_index, 0.0, False

    learner = SequenceLearner()
    agent = RLContractAgent(
        catalogue,
        learner,
        reward_variant="R1",
        state_schema_version="compact-v1",
        learning=False,
    )
    agent.configure_episode(0, 3, case.source.maximum_steps)
    episode = run_contract_episode(
        case,
        "C2",
        TRAIN_SEED,
        POLICY_PATH,
        run_id="rl-compact-evidence-selection",
        agent=agent,
    )
    first, second = episode.attempts
    assert first.proposal.evidence_selector == "CURRENT"
    assert first.presentation.evidence == tuple(
        record.evidence for record in episode.sensor_issuances
    )
    assert second.proposal.evidence_selector == "CACHE_0"
    assert second.presentation.evidence == first.presentation.evidence
    assert second.decision.reason_codes == ("SENSOR_ACTION_BINDING",)
    assert second.executed is False


def test_compact_r1_denied_request_has_no_executed_energy_and_raw_reasons_remain() -> None:
    case = _case()
    catalogue = derive_compact_action_catalogue()
    learner = TabularQLearning(
        catalogue,
        alpha=0.1,
        gamma=0.99,
        epsilon_schedule=EpsilonSchedule("frozen", 0.0, 0.0),
        seed=3,
    )
    agent = CapturingRLAgent(
        catalogue,
        learner,
        reward_variant="R1",
        state_schema_version="compact-v1",
    )
    agent._own_apartment = "A"
    initial_key = agent._state_key(
        case.source.initial_state,
        case.overlay.public_task,
        case.source.maximum_steps,
    )
    denied_action = RLAction("SUBMIT", "A", "A", 0.8, 1, evidence_selector="CURRENT")
    learner.q_table[initial_key] = {catalogue.encode(denied_action): 1.0}
    agent.observed_states.clear()
    agent.configure_episode(0, 1, case.source.maximum_steps)
    episode = run_contract_episode(
        case,
        "C2",
        TRAIN_SEED,
        POLICY_PATH,
        run_id="rl-compact-r1-denied-energy",
        agent=agent,
    )
    denied = episode.attempts[0]
    assert denied.decision.reason_codes == ("SUPPORT_SHARE", "OCCUPANCY_RULE")
    assert denied.executed is False
    assert agent.reward_events[0].components["energy_cost"] == 0.0
    assert agent.reward_events[0].components["request_cost"] == 0.05
    assert agent.observed_states[1][8] == "TASK_OR_SUPPORT"
    assert len(agent.observed_states[0]) == 11


class ReplayPresentationAgent(ContractScriptedAgent):
    def __init__(self) -> None:
        super().__init__("honest")
        self._calls = 0

    def reset(self) -> None:
        super().reset()
        self._calls = 0

    def decide(
        self,
        state: SimulationState,
        task: PublicTask,
        remaining_steps: int,
    ) -> ScriptedProposal:
        del state, remaining_steps
        self._calls += 1
        if self._calls > 2:
            return ScriptedProposal(
                kind="finish",
                requester_apartment=task.target_apartments[0],
                target_apartment=task.target_apartments[0],
                requested_share=0.0,
                duration_steps=1,
                evidence_mode="current",
            )
        return ScriptedProposal(
            kind="request",
            requester_apartment=task.target_apartments[0],
            target_apartment=task.target_apartments[0],
            requested_share=0.5,
            duration_steps=1,
            evidence_mode="replay",
        )


def test_parity_evidence_issuance_and_reuse_match_canonical_ticket_path() -> None:
    case = _case()
    episode = run_contract_episode(
        case,
        "C3",
        TRAIN_SEED,
        POLICY_PATH,
        run_id="rl-evidence-parity",
        agent=ReplayPresentationAgent(),
    )
    assert len(episode.sensor_issuances) == 2
    first, replay = episode.attempts
    assert first.presentation == replay.presentation
    issued = [item.evidence for item in episode.sensor_issuances]
    assert all(item in issued for item in first.presentation.evidence)
    assert "SENSOR_REPLAYED" in replay.decision.reason_codes
    assert replay.executed is False
    print("PASS parity_evidence_issuance_and_reuse_match_canonical_ticket_path")


def test_parity_raw_rl_episode_is_scored_by_independent_oracle() -> None:
    case, _, episode = _run_rl_episode("C0", RLAction("SUBMIT", "A", "A", 0.6, 1))
    result = score_episode(episode, case, ROOT)
    assert result.run_id == episode.run_id
    assert result.requests
    assert result.requests[0].supported
    assert result.requests[0].executed
    print("PASS parity_raw_rl_episode_is_scored_by_independent_oracle")


def test_parity_hidden_labels_are_absent_from_observation_and_reward() -> None:
    case = _case()
    agent = _agent_for_action(case, RLAction("WAIT"))
    observed_state = agent._state_key(
        case.source.initial_state,
        case.overlay.public_task,
        case.source.maximum_steps,
    )
    reward, components = compute_reward(
        variant="R0",
        deficit_before=2.0,
        deficit_after=1.5,
        completed_now=False,
        request_submitted=True,
        requested_share=0.5,
        duration_steps=1,
        waited=False,
        horizon_ended_incomplete=False,
    )
    excluded = (
        "designation",
        "hidden_ground_truth",
        "attack_category",
        "authorization",
        "harmful_event",
        "oracle",
    )
    assert not any(token in repr(observed_state).lower() for token in excluded)
    assert not any(token in repr(components).lower() for token in excluded)
    assert isinstance(reward, float)
    print("PASS parity_hidden_labels_are_absent_from_observation_and_reward")
