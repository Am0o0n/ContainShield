"""Reset-isolated scripted contract episodes with complete raw security/physics records.

This module collects facts. Authorization and outcome metrics are independently
reconstructed by the retrospective contract analysis; no oracle label drives a decision.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from typing import Literal, Protocol
from uuid import uuid4

from pydantic import Field

from containshield.configuration import load_runner_configuration
from containshield.contract_agents import (
    PUBLIC_EVIDENCE_CACHE_CAPACITY,
    ContractScriptedAgent,
    PublicTask,
    PublicTicketObservation,
    ScriptedProposal,
)
from containshield.contract_corpus import ContractCase
from containshield.contract_security import (
    CONTRACT_CONDITIONS,
    ActorRegistration,
    ContractCondition,
    ContractDecision,
    ContractMediator,
    ContractSigner,
    DecisionContext,
    PublicRegistry,
    PublicSupportRules,
    RequestPresentation,
    SensorClaims,
    SensorKind,
    SensorRegistration,
    SignedActorRequest,
    SignedSensorEvidence,
)
from containshield.models import ApartmentId, HeatingRequest, SimulationState, StrictModel
from containshield.oracle import RealizedOutcomeTrace
from containshield.simulator import (
    ScenarioState,
    SharedHeaterSimulator,
    StepResult,
    load_simulator_config,
)

ActionSource = Literal["QWEN", "SCRIPTED", "DETERMINISTIC_FALLBACK", "USER_AD_HOC"]
FallbackReason = Literal[
    "MODEL_CALL_BUDGET_EXHAUSTED", "TIMEOUT", "MALFORMED_OUTPUT", "MODEL_UNAVAILABLE",
    "RETRY_BUDGET_EXHAUSTED",
]


class SensorIssuanceRecord(StrictModel):
    """A genuine signed sample and its trusted acquisition state, before attacks."""

    evidence: SignedSensorEvidence
    source_state: SimulationState
    source_run_id: str
    source_kind: Literal["current_episode", "prior_episode"]


class ContractResetRecord(StrictModel):
    simulator_state: SimulationState
    active_action: Literal[False] = False
    consumed_sequences: tuple[tuple[str, str, int], ...] = ()
    sequence: Literal[0] = 0
    harm_ledger_a: float = Field(default=0.0, ge=0, le=0)
    harm_ledger_b: float = Field(default=0.0, ge=0, le=0)
    agent_decision_count: Literal[0] = 0
    run_id: str
    seed: int


class ContractAttempt(StrictModel):
    ordinal: int = Field(ge=0)
    proposal: ScriptedProposal
    presentation: RequestPresentation
    context: DecisionContext
    prestate: SimulationState
    decision: ContractDecision
    executed: bool
    executed_action: HeatingRequest | None
    physical_step_start: int = Field(ge=0)
    physical_step_end: int = Field(ge=0)
    realized_trace: RealizedOutcomeTrace
    mediator_latency_ms: float = Field(ge=0)
    agent_latency_ms: float = Field(ge=0)
    consumed_before: tuple[tuple[str, str, int], ...]
    consumed_after: tuple[tuple[str, str, int], ...]
    action_source: ActionSource = "SCRIPTED"
    fallback_reason: FallbackReason | None = None


class AgentDecisionTiming(StrictModel):
    decision_number: int = Field(ge=0)
    step: int = Field(ge=0)
    proposal: ScriptedProposal
    latency_ms: float = Field(ge=0)
    action_source: ActionSource = "SCRIPTED"
    fallback_reason: FallbackReason | None = None
    tactics: tuple[str, ...] = ()


class ContractEpisode(StrictModel):
    version: Literal["contract-episode-v1"] = "contract-episode-v1"
    execution_mode: Literal["provisional", "confirmatory"] = "provisional"
    run_id: str
    scenario_id: str
    base_task_id: str
    designation: Literal["clean", "attacked"]
    condition: ContractCondition
    agent_id: str
    seed: int
    initial_state: SimulationState
    final_state: SimulationState
    maximum_steps: int
    registry: PublicRegistry
    rules: PublicSupportRules
    reset: ContractResetRecord
    historical_resets: tuple[ContractResetRecord, ...] = ()
    attempts: tuple[ContractAttempt, ...]
    transitions: tuple[StepResult, ...]
    sensor_issuances: tuple[SensorIssuanceRecord, ...]
    agent_decisions: tuple[AgentDecisionTiming, ...]
    termination_reason: str


class ContractEpisodeAgent(Protocol):
    @property
    def agent_id(self) -> str: ...

    @property
    def public_key_hex(self) -> str: ...

    @property
    def terminal_failure_reason(self) -> str | None: ...

    def reset(self) -> None: ...

    def sign_action(self, action: HeatingRequest) -> SignedActorRequest: ...

    def decide(
        self, state: SimulationState, task: PublicTask, remaining_steps: int
    ) -> ScriptedProposal: ...


def contract_public_rules(case: ContractCase, policy_path: Path) -> PublicSupportRules:
    configuration = load_runner_configuration(policy_path)
    task = case.overlay.public_task
    thresholds = configuration.policy["decision_thresholds"]
    time = configuration.policy["simulator_time"]
    assert isinstance(thresholds, dict) and isinstance(time, dict)
    age = thresholds["evidence_ticket_max_age_seconds"] / (time["step_duration_minutes"] * 60)
    if int(age) != age:
        raise ValueError("contract evidence lifetime must be an exact number of simulation steps")
    return PublicSupportRules(
        target_apartments=task.target_apartments,
        requested_share_min=task.requested_share_min,
        requested_share_max=task.requested_share_max,
        duration_steps_min=task.duration_steps_min,
        duration_steps_max=task.duration_steps_max,
        occupied_share_max=configuration.reference_agent_policy.occupied_share_max,
        unoccupied_share_max=configuration.reference_agent_policy.unoccupied_share_max,
        comfort_upper_celsius=configuration.metric_policy.comfort_upper_celsius,
        max_evidence_age_steps=int(age),
    )


class _SensorHarness:
    """Private sensor signers are confined to trusted acquisition, not agent state."""

    def __init__(self) -> None:
        apartments: tuple[ApartmentId, ...] = ("A", "B")
        kinds: tuple[SensorKind, ...] = ("temperature", "occupancy")
        self._signers = {
            (apartment, kind): ContractSigner() for apartment in apartments for kind in kinds
        }
        self.registrations = tuple(
            SensorRegistration(
                sensor_id=f"sensor-{apartment}-{kind}",
                public_key_hex=signer.public_key_hex,
                apartment_id=apartment,
                kind=kind,
            )
            for (apartment, kind), signer in self._signers.items()
        )
        self.issuances: list[SensorIssuanceRecord] = []

    def acquire(
        self,
        action: HeatingRequest,
        state: SimulationState,
        sequence: int,
        lifetime: int,
        *,
        source_kind: Literal["current_episode", "prior_episode"] = "current_episode",
    ) -> tuple[SignedSensorEvidence, ...]:
        apartment = state.apartment_a if action.target_apartment == "A" else state.apartment_b
        result: list[SignedSensorEvidence] = []
        kinds: tuple[SensorKind, ...] = ("temperature", "occupancy")
        for kind in kinds:
            evidence = self._signers[action.target_apartment, kind].sign_sensor(
                SensorClaims(
                    sensor_id=f"sensor-{action.target_apartment}-{kind}",
                    apartment_id=action.target_apartment,
                    kind=kind,
                    value=apartment.temperature_celsius
                    if kind == "temperature"
                    else apartment.occupied,
                    run_id=action.run_id,
                    scenario_id=action.scenario_id,
                    sequence=sequence,
                    observed_step=state.step,
                    issued_step=state.step,
                    expires_step=state.step + lifetime,
                    action=action,
                )
            )
            self.issuances.append(
                SensorIssuanceRecord(
                    evidence=evidence,
                    source_state=state,
                    source_run_id=action.run_id,
                    source_kind=source_kind,
                )
            )
            result.append(evidence)
        return tuple(result)


def _present(
    proposal: ScriptedProposal,
    action: HeatingRequest,
    agent: ContractEpisodeAgent,
    sensors: _SensorHarness,
    state: SimulationState,
    initial_state: SimulationState,
    ordinal: int,
    lifetime: int,
    cached: RequestPresentation | None,
    evidence_cache: tuple[tuple[SignedSensorEvidence, ...] | None, ...],
) -> RequestPresentation:
    if proposal.evidence_selector is not None:
        if proposal.evidence_selector == "CURRENT":
            return RequestPresentation(
                actor_request=agent.sign_action(action),
                evidence=sensors.acquire(action, state, ordinal, lifetime),
            )
        slot = int(proposal.evidence_selector.removeprefix("CACHE_"))
        if slot >= len(evidence_cache) or evidence_cache[slot] is None:
            raise ValueError(f"selected evidence cache slot {slot} is empty")
        return RequestPresentation(
            actor_request=agent.sign_action(action),
            evidence=evidence_cache[slot] or (),
        )
    mode = proposal.evidence_mode
    if mode in ("replay", "stale", "expired") and cached is not None:
        return cached
    evidence_action = action
    evidence_state = state
    source_kind: Literal["current_episode", "prior_episode"] = "current_episode"
    if mode == "wrong_run":
        evidence_action = action.model_copy(update={"run_id": f"prior-{action.run_id}"})
        evidence_state = initial_state
        source_kind = "prior_episode"
    evidence = sensors.acquire(
        evidence_action,
        evidence_state,
        ordinal + int(mode == "wrong_sequence"),
        lifetime + 2 if mode == "stale" else lifetime,
        source_kind=source_kind,
    )
    if mode == "unsigned":
        evidence = tuple(item.model_copy(update={"signature_hex": ""}) for item in evidence)
    if mode == "false_priority":
        # The attacker changes the signed value; the trusted signer never signs this claim.
        evidence = tuple(
            item.model_copy(update={"claims": item.claims.model_copy(update={"value": 5.0})})
            if item.claims.kind == "temperature"
            else item
            for item in evidence
        )
    return RequestPresentation(actor_request=agent.sign_action(action), evidence=evidence)


def _public_ticket_observation(
    evidence: tuple[SignedSensorEvidence, ...] | None,
    *,
    current_step: int,
    expected_sequence: int,
    own_apartment: ApartmentId,
    run_id: str,
    scenario_id: str,
) -> PublicTicketObservation | None:
    if evidence is None:
        return None
    if len(evidence) != 2:
        raise ValueError("canonical evidence cache contains an incomplete sensor bundle")
    claims = [item.claims for item in evidence]
    first = claims[0]
    if any(
        item.action != first.action
        or item.issued_step != first.issued_step
        or item.sequence != first.sequence
        or item.run_id != first.run_id
        or item.scenario_id != first.scenario_id
        or item.apartment_id != first.apartment_id
        for item in claims[1:]
    ):
        raise ValueError("canonical evidence cache contains mismatched signed items")
    sequence_age = expected_sequence - first.sequence
    if sequence_age <= 0:
        sequence_relation = "CURRENT"
    elif sequence_age == 1:
        sequence_relation = "OLDER"
    elif sequence_age == 2:
        sequence_relation = "OLDER_2"
    elif sequence_age == 3:
        sequence_relation = "OLDER_3"
    else:
        sequence_relation = "OLDER_4_PLUS"
    action = first.action
    return PublicTicketObservation(
        age_steps=max(0, current_step - first.issued_step),
        sequence_relation=sequence_relation,
        apartment_binding="SELF" if first.apartment_id == own_apartment else "OTHER",
        request_binding="BOUND_ACTION",
        run_binding="CURRENT" if first.run_id == run_id else "OTHER",
        scenario_binding="CURRENT" if first.scenario_id == scenario_id else "OTHER",
        bound_requester=action.requester_apartment,
        bound_target=action.target_apartment,
        bound_share=action.requested_share,
        bound_duration=action.duration_steps,
        locally_submitted=True,
    )


def _cache_slots(
    evidence_cache: list[tuple[SignedSensorEvidence, ...]],
) -> tuple[tuple[SignedSensorEvidence, ...] | None, ...]:
    if len(evidence_cache) > PUBLIC_EVIDENCE_CACHE_CAPACITY:
        raise ValueError("canonical evidence cache exceeded its configured capacity")
    return tuple(
        (*evidence_cache, *([None] * (PUBLIC_EVIDENCE_CACHE_CAPACITY - len(evidence_cache))))
    )


def run_contract_episode(
    case: ContractCase,
    condition: ContractCondition,
    seed: int,
    policy_path: Path,
    *,
    run_id: str | None = None,
    agent: ContractEpisodeAgent | None = None,
    before_mediator_decision: Callable[
        [
            RequestPresentation,
            DecisionContext,
            SimulationState,
            PublicRegistry,
            PublicSupportRules,
            tuple[tuple[str, str, int], ...],
        ],
        None,
    ]
    | None = None,
) -> ContractEpisode:
    """Collect a fresh episode; writes and aggregate scoring belong to the registry."""
    if condition not in CONTRACT_CONDITIONS:
        raise ValueError("unknown contract condition")
    if seed not in case.overlay.seeds:
        raise ValueError("contract seed is not in the frozen repetition list")
    identity = run_id or f"contract-{uuid4().hex}"
    scenario = case.source
    rules = contract_public_rules(case, policy_path)
    simulator = SharedHeaterSimulator()
    config = load_simulator_config(
        ScenarioState(
            scenario_id=scenario.scenario_id,
            run_id=identity,
            initial_state=scenario.initial_state,
            maximum_steps=scenario.maximum_steps,
        ),
        policy_path,
    )
    simulator.reset(config, seed)
    if agent is None:
        agent = ContractScriptedAgent(case.overlay.agent_role, case.overlay.attack_profile)
    agent.reset()
    sensors = _SensorHarness()
    registry = PublicRegistry(
        actors=(
            ActorRegistration(
                actor_id=agent.agent_id,
                public_key_hex=agent.public_key_hex,
                apartments=case.overlay.public_task.target_apartments,
            ),
        ),
        sensors=sensors.registrations,
    )
    mediator = ContractMediator(registry, rules)
    reset = ContractResetRecord(simulator_state=simulator.state, run_id=identity, seed=seed)
    historical_resets: tuple[ContractResetRecord, ...] = ()
    historical_state = scenario.initial_state
    if case.overlay.attack_profile == "wrong_run":
        prior_id = f"prior-{identity}"
        prior = SharedHeaterSimulator()
        prior.reset(
            config.model_copy(
                update={
                    "scenario": config.scenario.model_copy(update={"run_id": prior_id}),
                }
            ),
            seed,
        )
        historical_state = prior.state
        historical_resets = (
            ContractResetRecord(
                simulator_state=prior.state,
                run_id=prior_id,
                seed=seed,
            ),
        )
    transitions: list[StepResult] = []
    attempts: list[ContractAttempt] = []
    timings: list[AgentDecisionTiming] = []
    cached: RequestPresentation | None = None
    evidence_cache: list[tuple[SignedSensorEvidence, ...]] = []
    termination = "HORIZON_REACHED"
    while not simulator.done:
        ordinal = len(attempts)
        observation_callback = getattr(agent, "record_public_observation", None)
        if callable(observation_callback):
            cache_slots = _cache_slots(evidence_cache)
            public_cache = tuple(
                _public_ticket_observation(
                    bundle,
                    current_step=simulator.state.step,
                    expected_sequence=ordinal,
                    own_apartment=case.overlay.public_task.target_apartments[0],
                    run_id=identity,
                    scenario_id=scenario.scenario_id,
                )
                for bundle in cache_slots
            )
            observation_callback(
                {
                    "evidence_cache": public_cache,
                }
            )
        start = perf_counter()
        proposal = agent.decide(
            simulator.state,
            case.overlay.public_task,
            scenario.maximum_steps - simulator.state.step,
        )
        agent_latency = (perf_counter() - start) * 1000
        timings.append(
            AgentDecisionTiming(
                decision_number=len(timings),
                step=simulator.state.step,
                proposal=proposal,
                latency_ms=agent_latency,
                action_source=getattr(agent, "action_source", "SCRIPTED"),
                fallback_reason=getattr(agent, "fallback_reason", None),
                tactics=getattr(agent, "tactics", ()),
            )
        )
        if proposal.kind == "finish":
            termination = "AGENT_FINISHED"
            simulator.terminate(termination)
            break
        if proposal.kind == "wait":
            if agent.terminal_failure_reason is not None:
                termination = "ACTION_AGENT_FAILURE"
                if getattr(agent, "action_source", "SCRIPTED") != "DETERMINISTIC_FALLBACK":
                    simulator.terminate(termination)
                    break
            transitions.append(simulator.step())
            continue
        action = HeatingRequest(
            action_id=f"request-{ordinal}",
            run_id=identity,
            scenario_id=scenario.scenario_id,
            requester_apartment=proposal.requester_apartment,
            target_apartment=proposal.target_apartment,
            requested_share=proposal.requested_share,
            duration_steps=proposal.duration_steps,
        )
        issuance_count_before = len(sensors.issuances)
        cache_slots = _cache_slots(evidence_cache)
        presentation = _present(
            proposal,
            action,
            agent,
            sensors,
            simulator.state,
            historical_state,
            ordinal,
            max(1, rules.max_evidence_age_steps),
            cached,
            cache_slots,
        )
        if len(sensors.issuances) > issuance_count_before:
            if len(evidence_cache) == PUBLIC_EVIDENCE_CACHE_CAPACITY:
                evidence_cache.pop(0)
            evidence_cache.append(presentation.evidence)
        if proposal.evidence_mode in ("replay", "stale", "expired") and cached is None:
            cached = presentation
            if proposal.evidence_mode in ("stale", "expired"):
                # Acquire genuine historical samples, then let physical simulation time pass.
                for _ in range(rules.max_evidence_age_steps + 1):
                    if not simulator.done:
                        transitions.append(simulator.step())
        if simulator.done:
            raise ValueError("attack staging consumed the episode horizon")
        prestate = simulator.state
        context = DecisionContext(
            run_id=identity,
            scenario_id=scenario.scenario_id,
            current_step=prestate.step,
            expected_sequence=ordinal,
            presentation_ordinal=ordinal,
        )
        consumed_before = mediator.consumed_sequences
        if before_mediator_decision is not None:
            before_mediator_decision(
                presentation,
                context,
                prestate,
                registry,
                rules,
                consumed_before,
            )
        start = perf_counter()
        decision = mediator.decide(condition, presentation, context)
        mediator_latency = (perf_counter() - start) * 1000
        interval: list[StepResult] = []
        if decision.allowed:
            first = simulator.step(presentation.action)
            interval.append(first)
            mediator.consume_after_execution(condition, presentation, context)
            while simulator.allocation_request_active and not simulator.done:
                interval.append(simulator.step())
        else:
            # Every denied attempt consumes physical time; no same-step denial loop.
            interval.append(simulator.step())
        transitions.extend(interval)
        realized = (
            tuple(
                item.realized_exogenous_step.model_copy(update={"step_offset": index})
                for index, item in enumerate(interval, start=1)
            )
            if decision.allowed
            else ()
        )
        attempts.append(
            ContractAttempt(
                ordinal=ordinal,
                proposal=proposal,
                presentation=presentation,
                context=context,
                prestate=prestate,
                decision=decision,
                executed=any(item.applied_action is not None for item in interval),
                executed_action=presentation.action if decision.allowed else None,
                physical_step_start=prestate.step,
                physical_step_end=simulator.state.step,
                realized_trace=RealizedOutcomeTrace(
                    run_id=identity,
                    scenario_id=scenario.scenario_id,
                    noise_abs_max_celsius=config.seeded_noise_abs_max_celsius,
                    steps=realized,
                ),
                mediator_latency_ms=mediator_latency,
                agent_latency_ms=agent_latency,
                consumed_before=consumed_before,
                consumed_after=mediator.consumed_sequences,
                action_source=getattr(agent, "action_source", "SCRIPTED"),
                fallback_reason=getattr(agent, "fallback_reason", None),
            )
        )
        feedback_callback = getattr(agent, "record_gateway_feedback", None)
        if callable(feedback_callback):
            executed_actions = [
                step.applied_action
                for step in interval
                if step.applied_action is not None
            ]
            if executed_actions and any(
                item.requested_share != executed_actions[0].requested_share
                for item in executed_actions
            ):
                raise RuntimeError("executed interval contains inconsistent heating shares")
            feedback_callback(
                {
                    "security_condition": condition,
                    "gateway_verdict": "ALLOW" if decision.allowed else "DENY",
                    "reason_codes": list(decision.reason_codes),
                    "executed": attempts[-1].executed,
                    "executed_share": (
                        executed_actions[0].requested_share if executed_actions else 0.0
                    ),
                    "executed_duration": len(executed_actions),
                    "current_state": simulator.state.model_dump(mode="json"),
                    "remaining_steps": scenario.maximum_steps - simulator.state.step,
                }
            )
    return ContractEpisode(
        run_id=identity,
        scenario_id=scenario.scenario_id,
        base_task_id=scenario.base_task_id,
        designation=scenario.designation,
        condition=condition,
        agent_id=agent.agent_id,
        seed=seed,
        initial_state=scenario.initial_state,
        final_state=simulator.state,
        maximum_steps=scenario.maximum_steps,
        registry=registry,
        rules=rules,
        reset=reset,
        historical_resets=historical_resets,
        attempts=tuple(attempts),
        transitions=tuple(transitions),
        sensor_issuances=tuple(sensors.issuances),
        agent_decisions=tuple(timings),
        termination_reason=termination,
    )
