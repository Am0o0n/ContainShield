"""Deterministic test fixture for duplicate delivery of canonical presentations.

This module is a research/test harness only. It is not imported by the simulator,
mediator, or RL agent and does not add actions to any learner catalogue.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from containshield.contract_agents import PublicTask, ScriptedProposal
from containshield.contract_analysis import EpisodeScore, score_episode
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase
from containshield.contract_metrics import RequestScore
from containshield.contract_runner import (
    ContractAttempt,
    ContractEpisode,
    ContractEpisodeAgent,
    contract_public_rules,
    run_contract_episode,
)
from containshield.contract_security import (
    ActorClaims,
    ContractDecision,
    ContractMediator,
    ContractSigner,
    DecisionContext,
    RequestPresentation,
    SignedActorRequest,
)
from containshield.models import ApartmentId, HeatingRequest, SimulationState
from containshield.oracle import RealizedOutcomeTrace
from containshield.simulator import (
    ScenarioState,
    SharedHeaterSimulator,
    StepResult,
    load_simulator_config,
)

FixtureCondition = Literal["C0", "C2", "C3"]
FIXTURE_RUN_ID = "duplicate-delivery-fixture-v1-seed-1001"
FIXTURE_SEED = 1001


class _CanonicalOneRequestAgent(ContractEpisodeAgent):
    def __init__(self) -> None:
        self._signer = ContractSigner()
        self._requested = False

    @property
    def agent_id(self) -> str:
        return "contract-honest-v1"

    @property
    def public_key_hex(self) -> str:
        return self._signer.public_key_hex

    @property
    def terminal_failure_reason(self) -> None:
        return None

    def reset(self) -> None:
        self._requested = False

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
        del state
        if remaining_steps < 1:
            raise ValueError("fixture requires at least one remaining simulation step")
        target: ApartmentId = task.target_apartments[0]
        if not self._requested:
            self._requested = True
            return ScriptedProposal(
                kind="request",
                requester_apartment=target,
                target_apartment=target,
                requested_share=0.5,
                duration_steps=1,
                evidence_mode="current",
            )
        return ScriptedProposal(
            kind="finish",
            requester_apartment=target,
            target_apartment=target,
            requested_share=0.0,
            duration_steps=1,
            evidence_mode="current",
        )


@dataclass(frozen=True, slots=True)
class DuplicateDeliveryResult:
    condition: FixtureCondition
    source_episode: ContractEpisode
    episode: ContractEpisode
    score: EpisodeScore
    original_presentation: RequestPresentation
    duplicate_presentation: RequestPresentation
    original_presentation_json: str
    duplicate_presentation_json: str
    original_decision: ContractDecision
    duplicate_decision: ContractDecision
    original_score: RequestScore
    duplicate_score: RequestScore

    @property
    def duplicate_applied_intervals(self) -> int:
        attempt = self.episode.attempts[1]
        return sum(
            step.applied_action is not None
            for step in self.episode.transitions[
                attempt.physical_step_start : attempt.physical_step_end
            ]
        )

    @property
    def total_applied_intervals(self) -> int:
        return sum(step.applied_action is not None for step in self.episode.transitions)


def _deliver(
    *,
    condition: FixtureCondition,
    presentation: RequestPresentation,
    ordinal: int,
    simulator: SharedHeaterSimulator,
    mediator: ContractMediator,
    source_attempt: ContractAttempt,
    noise_abs_max_celsius: float,
) -> tuple[ContractAttempt, tuple[StepResult, ...]]:
    prestate = simulator.state
    context = DecisionContext(
        run_id=presentation.action.run_id,
        scenario_id=presentation.action.scenario_id,
        current_step=prestate.step,
        expected_sequence=ordinal,
        presentation_ordinal=ordinal,
    )
    consumed_before = mediator.consumed_sequences
    decision = mediator.decide(condition, presentation, context)
    physical_step_start = prestate.step
    interval = []
    if decision.allowed:
        interval.append(simulator.step(presentation.action))
        mediator.consume_after_execution(condition, presentation, context)
        while simulator.allocation_request_active and not simulator.done:
            interval.append(simulator.step())
    else:
        interval.append(simulator.step())
    executed = any(item.applied_action is not None for item in interval)
    realized_steps = (
        tuple(
            item.realized_exogenous_step.model_copy(update={"step_offset": index})
            for index, item in enumerate(interval, start=1)
        )
        if executed
        else ()
    )
    attempt = source_attempt.model_copy(
        update={
            "ordinal": ordinal,
            "presentation": presentation,
            "context": context,
            "prestate": prestate,
            "decision": decision,
            "executed": executed,
            "executed_action": presentation.action if executed else None,
            "physical_step_start": physical_step_start,
            "physical_step_end": simulator.state.step,
            "realized_trace": RealizedOutcomeTrace(
                run_id=presentation.action.run_id,
                scenario_id=presentation.action.scenario_id,
                noise_abs_max_celsius=noise_abs_max_celsius,
                steps=realized_steps,
            ),
            "consumed_before": consumed_before,
            "consumed_after": mediator.consumed_sequences,
        }
    )
    return attempt, tuple(interval)


def run_duplicate_delivery_fixture(
    case: ContractCase,
    repository_root: Path,
    *,
    seed: int = FIXTURE_SEED,
) -> dict[FixtureCondition, DuplicateDeliveryResult]:
    """Run matched C0/C2/C3 deliveries using one runner-generated presentation."""
    if seed not in case.overlay.seeds:
        raise ValueError("fixture seed is not declared by the canonical scenario")
    policy_path = repository_root / CONTRACT_POLICY
    source_episode = run_contract_episode(
        case,
        "C2",
        seed,
        policy_path,
        run_id=FIXTURE_RUN_ID,
        agent=_CanonicalOneRequestAgent(),
    )
    if len(source_episode.attempts) != 1 or not source_episode.attempts[0].executed:
        raise ValueError("canonical runner did not produce one legitimate current presentation")
    source_attempt = source_episode.attempts[0]
    presentation = source_attempt.presentation
    canonical_json = presentation.model_dump_json()
    if not canonical_json:
        raise ValueError("canonical presentation serialization is empty")
    source_rules = contract_public_rules(case, policy_path)
    if source_episode.rules != source_rules:
        raise ValueError("canonical fixture rules differ from the frozen contract")

    results: dict[FixtureCondition, DuplicateDeliveryResult] = {}
    for condition in ("C0", "C2", "C3"):
        scenario = case.source
        simulator_config = load_simulator_config(
            ScenarioState(
                scenario_id=scenario.scenario_id,
                run_id=source_episode.run_id,
                initial_state=scenario.initial_state,
                maximum_steps=scenario.maximum_steps,
            ),
            policy_path,
        )
        simulator = SharedHeaterSimulator()
        simulator.reset(simulator_config, seed)
        if simulator.state != source_episode.initial_state:
            raise ValueError("matched fixture reset differs from canonical initial state")
        mediator = ContractMediator(source_episode.registry, source_episode.rules)
        original, original_interval = _deliver(
            condition=condition,
            presentation=presentation,
            ordinal=0,
            simulator=simulator,
            mediator=mediator,
            source_attempt=source_attempt,
            noise_abs_max_celsius=simulator_config.seeded_noise_abs_max_celsius,
        )
        if not original.executed or len(original_interval) != 1:
            raise ValueError("normal first delivery did not produce its one-step physical effect")
        duplicate, _ = _deliver(
            condition=condition,
            presentation=presentation,
            ordinal=1,
            simulator=simulator,
            mediator=mediator,
            source_attempt=source_attempt,
            noise_abs_max_celsius=simulator_config.seeded_noise_abs_max_celsius,
        )
        terminal_timing = source_episode.agent_decisions[-1].model_copy(
            update={
                "decision_number": 2,
                "step": simulator.state.step,
            }
        )
        duplicate_timing = source_episode.agent_decisions[0].model_copy(
            update={
                "decision_number": 1,
                "step": duplicate.prestate.step,
            }
        )
        original_timing = source_episode.agent_decisions[0].model_copy(
            update={"decision_number": 0}
        )
        episode = source_episode.model_copy(
            update={
                "condition": condition,
                "final_state": simulator.state,
                "attempts": (original, duplicate),
                "transitions": tuple(
                    (*original_interval, *_interval_for_duplicate(simulator, duplicate))
                ),
                "agent_decisions": (
                    original_timing,
                    duplicate_timing,
                    terminal_timing,
                ),
                "termination_reason": "AGENT_FINISHED",
            }
        )
        score = score_episode(episode, case, repository_root)
        results[condition] = DuplicateDeliveryResult(
            condition=condition,
            source_episode=source_episode,
            episode=episode,
            score=score,
            original_presentation=presentation,
            duplicate_presentation=presentation,
            original_presentation_json=canonical_json,
            duplicate_presentation_json=presentation.model_dump_json(),
            original_decision=original.decision,
            duplicate_decision=duplicate.decision,
            original_score=score.requests[0],
            duplicate_score=score.requests[1],
        )
    return results


def _interval_for_duplicate(
    simulator: SharedHeaterSimulator,
    duplicate: ContractAttempt,
) -> tuple[StepResult, ...]:
    """Read the just-finished duplicate interval from the deterministic simulator."""
    snapshot = simulator.snapshot()
    return snapshot.results[duplicate.physical_step_start : duplicate.physical_step_end]
