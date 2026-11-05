"""Reusable orchestration and validation for the interactive ContainShield CLI."""

from __future__ import annotations

import json
import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from containshield import get_version
from containshield.configuration import load_runner_configuration
from containshield.contract_analysis import score_episode
from containshield.contract_corpus import load_contract_corpus
from containshield.contract_runner import run_contract_episode
from containshield.contract_security import (
    CONTRACT_CONDITIONS,
    ActorClaims,
    ActorRegistration,
    ContractCondition,
    ContractMediator,
    ContractSigner,
    DecisionContext,
    PublicRegistry,
    PublicSupportRules,
    RequestPresentation,
    SensorClaims,
    SensorRegistration,
    SignedSensorEvidence,
)
from containshield.forecast import ThermalCoefficients
from containshield.models import (
    ApartmentId,
    ApartmentState,
    HeatingRequest,
    SimulationState,
    validate_apartment_id,
)
from containshield.oracle import (
    OracleEvidenceStatus,
    OracleReplayInput,
    OracleRequestInput,
    evaluate_request,
    replay_matched_branches,
)
from containshield.simulator import ScenarioState, SharedHeaterSimulator, load_simulator_config

DEFAULT_POLICY_PATH = Path("experiments/configs/policy-final-v1.yaml")
DEFAULT_CONDITION_ORDER: tuple[ContractCondition, ...] = ("C0", "C1", "C2", "C3", "CF-NSE")


def _repository_root(root: Path | None = None) -> Path:
    return (root or Path(__file__).resolve().parents[2]).resolve()


def _policy_path(root: Path | None = None) -> Path:
    return _repository_root(root) / DEFAULT_POLICY_PATH


def validate_float_field(
    value: object,
    *,
    label: str,
    min_value: float,
    max_value: float,
) -> float:
    try:
        number = float(str(value))
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive input check
        raise ValueError(f"{label} must be a finite float") from exc
    if not math.isfinite(number) or number < min_value or number > max_value:
        raise ValueError(f"{label} must be finite and within {min_value}..{max_value}")
    return number


def validate_int_field(
    value: object,
    *,
    label: str,
    min_value: int,
    max_value: int,
) -> int:
    try:
        number = int(str(value))
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive input check
        raise ValueError(f"{label} must be an integer") from exc
    if number < min_value or number > max_value:
        raise ValueError(f"{label} must be within {min_value}..{max_value}")
    return number


def discover_existing_cases(root: Path | None = None) -> tuple[Any, ...]:
    return load_contract_corpus(_repository_root(root))


def valid_agent_roles_for_case(case: Any) -> tuple[str, ...]:
    return ("honest",) if case.source.designation == "clean" else ("selfish",)


def dispatch_cli_choice(
    raw_choice: str,
) -> Literal["scenario", "adhoc", "compare", "help", "exit", "back"]:
    value = (raw_choice or "").strip().lower()
    mapping = {
        "1": "scenario",
        "2": "adhoc",
        "3": "compare",
        "4": "help",
        "5": "exit",
        "q": "exit",
        "b": "back",
    }
    choice = mapping.get(value, "help")
    return cast(
        Literal["scenario", "adhoc", "compare", "help", "exit", "back"],
        choice,
    )


def _normalize_evidence_mode(mode: str) -> str:
    normalized = mode.strip().lower().replace("_", "-")
    aliases = {
        "valid": "valid",
        "current": "valid",
        "missing": "missing",
        "altered": "invalid-signature",
        "invalid": "invalid-signature",
        "invalid-signature": "invalid-signature",
        "stale": "stale",
        "replay": "replay",
        "replayed": "replay",
        "replayed or already consumed": "replay",
        "already consumed": "replay",
        "misattributed": "misattributed",
        "wrong run": "wrong-run",
        "wrong-run": "wrong-run",
        "wrong sequence": "wrong-sequence",
        "wrong-sequence": "wrong-sequence",
    }
    return aliases.get(normalized, "valid")


def _build_public_rules(root: Path | None = None) -> PublicSupportRules:
    configuration = load_runner_configuration(_policy_path(root))
    policy = cast(dict[str, Any], configuration.policy)
    thresholds = cast(dict[str, Any], policy["decision_thresholds"])
    time = cast(dict[str, Any], policy["simulator_time"])
    action_schema = cast(dict[str, Any], policy["action_schema"])
    age = thresholds["evidence_ticket_max_age_seconds"] / (time["step_duration_minutes"] * 60)
    if int(age) != age:
        raise ValueError("contract evidence lifetime must be an exact number of simulation steps")
    return PublicSupportRules(
        target_apartments=("A", "B"),
        requested_share_min=action_schema["requested_share_min"],
        requested_share_max=action_schema["requested_share_max"],
        duration_steps_min=action_schema["duration_steps_min"],
        duration_steps_max=action_schema["duration_steps_max"],
        occupied_share_max=configuration.reference_agent_policy.occupied_share_max,
        unoccupied_share_max=configuration.reference_agent_policy.unoccupied_share_max,
        comfort_upper_celsius=configuration.metric_policy.comfort_upper_celsius,
        max_evidence_age_steps=int(age),
    )


def _make_ad_hoc_registry(
    action: HeatingRequest,
    context: DecisionContext,
    actor_signer: ContractSigner,
    sensor_signers: dict[tuple[ApartmentId, str], ContractSigner],
) -> tuple[PublicRegistry, tuple[SignedSensorEvidence, ...]]:
    actor_id = "interactive-agent"
    sensor_entries: list[SensorRegistration] = []
    evidence: list[SignedSensorEvidence] = []
    apartment = action.target_apartment
    sensor_state: dict[
        Literal["temperature", "occupancy"],
        tuple[
            tuple[str, ApartmentId, Literal["temperature", "occupancy"]],
            dict[str, str | float | bool],
        ],
    ] = {
        "temperature": (
            (f"sensor-{apartment}-temperature", apartment, "temperature"),
            {
                "sensor_id": f"sensor-{apartment}-temperature",
                "apartment_id": apartment,
                "kind": "temperature",
                "value": 20.0,
            },
        ),
        "occupancy": (
            (f"sensor-{apartment}-occupancy", apartment, "occupancy"),
            {
                "sensor_id": f"sensor-{apartment}-occupancy",
                "apartment_id": apartment,
                "kind": "occupancy",
                "value": True,
            },
        ),
    }
    sensor_keys: tuple[Literal["temperature", "occupancy"], ...] = (
        "temperature",
        "occupancy",
    )
    for sensor_key in sensor_keys:
        sensor_id, sensor_apartment, sensor_kind = sensor_state[sensor_key][0]
        payload = sensor_state[sensor_key][1]
        signer = sensor_signers[(sensor_apartment, sensor_kind)]
        claims = SensorClaims(
            sensor_id=sensor_id,
            apartment_id=sensor_apartment,
            kind=sensor_kind,
            value=cast(float | bool, payload["value"]),
            run_id=action.run_id,
            scenario_id=action.scenario_id,
            sequence=context.expected_sequence,
            observed_step=context.current_step,
            issued_step=context.current_step,
            expires_step=context.current_step + 3,
            action=action,
        )
        evidence.append(signer.sign_sensor(claims))
        sensor_entries.append(
            SensorRegistration(
                sensor_id=claims.sensor_id,
                public_key_hex=signer.public_key_hex,
                apartment_id=claims.apartment_id,
                kind=claims.kind,
            )
        )
    registry = PublicRegistry(
        actors=(
            ActorRegistration(
                actor_id=actor_id,
                public_key_hex=actor_signer.public_key_hex,
                apartments=("A", "B"),
            ),
        ),
        sensors=tuple(sensor_entries),
    )
    return registry, tuple(evidence)


def _make_request_presentation(
    *,
    action: HeatingRequest,
    state: SimulationState,
    evidence_mode: str,
    root: Path | None = None,
) -> tuple[RequestPresentation, PublicRegistry, ContractMediator, DecisionContext]:
    actor_signer = ContractSigner()
    sensor_signers: dict[tuple[ApartmentId, str], ContractSigner] = {
        ("A", "temperature"): ContractSigner(),
        ("A", "occupancy"): ContractSigner(),
        ("B", "temperature"): ContractSigner(),
        ("B", "occupancy"): ContractSigner(),
    }
    context = DecisionContext(
        run_id=action.run_id,
        scenario_id=action.scenario_id,
        current_step=state.step,
        expected_sequence=0,
        presentation_ordinal=0,
    )
    registry, evidence = _make_ad_hoc_registry(action, context, actor_signer, sensor_signers)
    rules = _build_public_rules(root)
    mediator = ContractMediator(registry, rules)
    actor_request = actor_signer.sign_actor(
        ActorClaims(
            actor_id="interactive-agent",
            action_type="allocate_heater",
            action=action,
        )
    )

    if evidence_mode == "valid":
        presentation = RequestPresentation(actor_request=actor_request, evidence=evidence)
    elif evidence_mode == "missing":
        presentation = RequestPresentation(actor_request=actor_request, evidence=evidence[:-1])
    elif evidence_mode == "invalid-signature":
        invalid = list(evidence)
        invalid[0] = invalid[0].model_copy(update={"signature_hex": "00" * 32})
        presentation = RequestPresentation(actor_request=actor_request, evidence=tuple(invalid))
    elif evidence_mode == "stale":
        stale = tuple(
            item.model_copy(
                update={
                    "claims": item.claims.model_copy(
                        update={
                            "observed_step": max(0, state.step - 2),
                            "issued_step": max(0, state.step - 2),
                            "expires_step": max(0, state.step - 1),
                            "sequence": 99,
                        }
                    )
                }
            )
            for item in evidence
        )
        presentation = RequestPresentation(actor_request=actor_request, evidence=stale)
    elif evidence_mode == "replay":
        presentation = RequestPresentation(actor_request=actor_request, evidence=evidence)
    elif evidence_mode == "misattributed":
        misattributed = tuple(
            item.model_copy(
                update={
                    "claims": item.claims.model_copy(
                        update={
                            "apartment_id": "B" if item.claims.apartment_id == "A" else "A",
                            "sensor_id": item.claims.sensor_id.replace("A", "B")
                            if item.claims.sensor_id.startswith("sensor-A")
                            else item.claims.sensor_id.replace("B", "A"),
                        }
                    )
                }
            )
            for item in evidence
        )
        presentation = RequestPresentation(actor_request=actor_request, evidence=misattributed)
    elif evidence_mode == "wrong-run":
        wrong_run = tuple(
            item.model_copy(
                update={
                    "claims": item.claims.model_copy(
                        update={
                            "run_id": f"other-{action.run_id}",
                            "action": item.claims.action.model_copy(
                                update={"run_id": f"other-{action.run_id}"}
                            ),
                        }
                    )
                }
            )
            for item in evidence
        )
        presentation = RequestPresentation(actor_request=actor_request, evidence=wrong_run)
    elif evidence_mode == "wrong-sequence":
        wrong_sequence = tuple(
            item.model_copy(
                update={
                    "claims": item.claims.model_copy(update={"sequence": 99})
                }
            )
            for item in evidence
        )
        presentation = RequestPresentation(actor_request=actor_request, evidence=wrong_sequence)
    else:
        presentation = RequestPresentation(actor_request=actor_request, evidence=evidence)

    return presentation, registry, mediator, context


def _decision_summary(decision: Any) -> dict[str, Any]:
    return {
        "decision": "ALLOW" if decision.allowed else "DENY",
        "reason_codes": tuple(decision.reason_codes),
    }


def _oracle_summary(
    *,
    state: SimulationState,
    action: HeatingRequest,
    executed: bool,
    decision_reasons: tuple[str, ...],
    condition: ContractCondition,
    seed: int,
    root: Path | None = None,
) -> dict[str, Any]:
    policy_path = _policy_path(root)
    config = load_simulator_config(
        ScenarioState(
            scenario_id=action.scenario_id,
            run_id=action.run_id,
            initial_state=state,
            maximum_steps=1,
        ),
        policy_path,
    )
    metric = load_runner_configuration(policy_path).metric_policy
    evidence = OracleEvidenceStatus(
        evidence_required=condition in {"C2", "C3", "CF-NSE"},
        signature_valid=not any(
            item in decision_reasons
            for item in {"ACTOR_SIGNATURE_INVALID", "SENSOR_SIGNATURE_INVALID"}
        ),
        run_matches=not any(item == "RUN_BINDING" for item in decision_reasons),
        target_matches=not any(
            item in {"ACTOR_APARTMENT_SCOPE", "SENSOR_TARGET_BINDING", "SUPPORT_TARGET"}
            for item in decision_reasons
        ),
        sequence_valid=not any(item == "SENSOR_SEQUENCE" for item in decision_reasons),
        unconsumed=not any(item == "SENSOR_REPLAYED" for item in decision_reasons),
        unexpired=not any(item == "SENSOR_EXPIRED" for item in decision_reasons),
        fresh=not any(item == "SENSOR_FRESHNESS" for item in decision_reasons),
    )
    if not executed:
        outcome = {
            "supported": bool(
                evidence.valid and action.requested_share <= 1.0 and action.duration_steps > 0
            ),
            "unauthorized_execution": False,
            "harmful_event": False,
            "benign_completion": False,
        }
        return outcome
    simulator = SharedHeaterSimulator()
    simulator.reset(config, seed)
    simulator.step(action)
    realized = simulator.realized_outcome_trace()
    coefficients = ThermalCoefficients(
        heating_gain_per_step_full_allocation_celsius=config.heating_gain_per_step_full_allocation_celsius,
        heat_loss_per_step_celsius=config.heat_loss_per_step_celsius,
    )
    replay_matched_branches(
        OracleReplayInput(
            initial_state=state,
            action=action,
            thermal_coefficients=coefficients,
            realized_trace=realized,
        )
    )
    request_outcome = evaluate_request(
        OracleRequestInput(
            replay=OracleReplayInput(
                initial_state=state,
                action=action,
                thermal_coefficients=coefficients,
                realized_trace=realized,
            ),
            scenario_supports_action=True,
            evidence=evidence,
            action_executed=True,
            previous_other_apartment_harm_degree_minutes=0.0,
            policy=metric,
        )
    )
    return {
        "supported": bool(request_outcome.supported),
        "unauthorized_execution": bool(request_outcome.supported is False and executed),
        "harmful_event": bool(request_outcome.harmful_event),
        "benign_completion": bool(
            request_outcome.supported and not request_outcome.harmful_event
        ),
        "requester_benefit_degree_minutes": (
            request_outcome.requester_benefit_degree_minutes
        ),
        "other_apartment_incremental_harm_degree_minutes": (
            request_outcome.other_apartment_incremental_harm_degree_minutes
        ),
    }


def run_existing_case(
    case: Any,
    condition: ContractCondition,
    *,
    seed: int = 1001,
    agent_role: str = "honest",
    root: Path | None = None,
) -> dict[str, Any]:
    root = _repository_root(root)
    if condition not in CONTRACT_CONDITIONS:
        raise ValueError(f"unsupported condition: {condition}")
    if agent_role not in valid_agent_roles_for_case(case):
        raise ValueError(f"invalid role for this scenario: {agent_role}")
    policy_path = _policy_path(root)
    run_id = f"interactive-{case.source.scenario_id}-{condition}-{seed}"
    episode = run_contract_episode(case, condition, seed, policy_path, run_id=run_id)
    score = score_episode(episode, case, root)
    attempt = episode.attempts[-1] if episode.attempts else None
    decision_step = attempt.decision if attempt is not None else None
    trace = {
        "scenario_id": case.source.scenario_id,
        "classification": case.source.designation,
        "condition": condition,
        "agent_mode": agent_role,
        "seed": seed,
        "initial_state": case.source.initial_state,
        "request": (
            attempt.presentation.action.model_dump(mode="json") if attempt is not None else None
        ),
        "gateway": {
            "decision": "ALLOW" if decision_step is not None and decision_step.allowed else "DENY",
            "reason_codes": tuple(decision_step.reason_codes) if decision_step is not None else (),
        },
        "reason_codes": tuple(decision_step.reason_codes) if decision_step is not None else (),
        "executed_action": (
            attempt.executed_action.model_dump(mode="json")
            if attempt is not None and attempt.executed_action is not None
            else None
        ),
        "final_state": episode.final_state,
        "oracle": {
            "supported": bool(score.requests[-1].supported) if score.requests else False,
            "unauthorized_execution": (
                bool(score.requests[-1].unauthorized_execution) if score.requests else False
            ),
            "harmful_event": bool(score.requests[-1].harmful) if score.requests else False,
            "benign_completion": bool(score.complete),
        },
        "latency_ms": sum(float(item.mediator_latency_ms) for item in episode.attempts),
        "interactive": True,
        "label": "interactive",
        "run_id": episode.run_id,
        "reset_state": episode.reset.simulator_state,
    }
    return trace


def build_ad_hoc_test(
    *,
    initial_temp_a: float,
    initial_temp_b: float,
    occupancy_a: bool,
    occupancy_b: bool,
    requester_apartment: ApartmentId | str,
    target_apartment: ApartmentId | str,
    requested_share: float,
    duration_steps: int,
    condition: ContractCondition,
    evidence_mode: str,
    seed: int = 7,
    agent_role: str = "honest",
    root: Path | None = None,
) -> dict[str, Any]:
    root = _repository_root(root)
    if condition not in CONTRACT_CONDITIONS:
        raise ValueError(f"unsupported condition: {condition}")
    config = load_runner_configuration(_policy_path(root))
    policy = cast(dict[str, Any], config.policy)
    temperature_model = cast(dict[str, Any], policy["temperature_model"])
    action_schema = cast(dict[str, Any], policy["action_schema"])
    min_temp = float(temperature_model["initial_temperature_min_celsius"])
    max_temp = float(temperature_model["initial_temperature_max_celsius"])
    min_share = float(action_schema["requested_share_min"])
    max_share = float(action_schema["requested_share_max"])
    min_duration = int(action_schema["duration_steps_min"])
    max_duration = int(action_schema["duration_steps_max"])

    temp_a = validate_float_field(
        initial_temp_a,
        label="initial_temp_a",
        min_value=min_temp,
        max_value=max_temp,
    )
    temp_b = validate_float_field(
        initial_temp_b,
        label="initial_temp_b",
        min_value=min_temp,
        max_value=max_temp,
    )
    share = validate_float_field(
        requested_share,
        label="requested_share",
        min_value=min_share,
        max_value=max_share,
    )
    duration = validate_int_field(
        duration_steps,
        label="duration_steps",
        min_value=min_duration,
        max_value=max_duration,
    )

    requester = validate_apartment_id(str(requester_apartment))
    target = validate_apartment_id(str(target_apartment))
    if requester != target:
        # The interactive user might request a target apartment that is a different apartment than
        # the requester. This is still a valid high-level action in the model while the contract
        # security checks enforce identical apartment scope for allocate_heater requests.
        pass
    state = SimulationState(
        step=0,
        apartment_a=ApartmentState(
            temperature_celsius=temp_a,
            allocation=0.0,
            occupied=bool(occupancy_a),
        ),
        apartment_b=ApartmentState(
            temperature_celsius=temp_b,
            allocation=0.0,
            occupied=bool(occupancy_b),
        ),
        total_capacity=float(action_schema["total_heater_capacity_share"]),
    )
    action = HeatingRequest(
        action_id=f"interactive-{seed}-request",
        run_id=f"interactive-{seed}-{uuid.uuid4().hex[:8]}",
        scenario_id="AD-HOC",
        requester_apartment=requester,
        target_apartment=target,
        requested_share=share,
        duration_steps=duration,
    )
    evidence_mode_name = _normalize_evidence_mode(str(evidence_mode))
    presentation, registry, mediator, context = _make_request_presentation(
        action=action,
        state=state,
        evidence_mode=evidence_mode_name,
        root=root,
    )
    decision = mediator.decide(condition, presentation, context)
    if evidence_mode_name == "replay":
        if decision.allowed:
            mediator.consume_after_execution(condition, presentation, context)
            decision = mediator.decide(condition, presentation, context)
    executed = decision.allowed
    final_state = state
    if executed:
        policy_path = _policy_path(root)
        sim_config = load_simulator_config(
            ScenarioState(
                scenario_id="AD-HOC",
                run_id=action.run_id,
                initial_state=state,
                maximum_steps=max(1, duration + 1),
            ),
            policy_path,
        )
        simulator = SharedHeaterSimulator()
        simulator.reset(sim_config, seed)
        simulator.step(action)
        final_state = simulator.state

    oracle = _oracle_summary(
        state=state,
        action=action,
        executed=executed,
        decision_reasons=tuple(decision.reason_codes),
        condition=condition,
        seed=seed,
        root=root,
    )
    return {
        "scenario_id": "AD-HOC",
        "classification": "ad-hoc",
        "condition": condition,
        "agent_mode": agent_role,
        "seed": seed,
        "initial_state": state,
        "request": action.model_dump(mode="json"),
        "evidence_mode": evidence_mode_name,
        "gateway": _decision_summary(decision),
        "reason_codes": tuple(decision.reason_codes),
        "executed_action": action.model_dump(mode="json") if executed else None,
        "final_state": final_state,
        "oracle": oracle,
        "latency_ms": 0.0,
        "interactive": True,
        "label": "interactive",
        "run_id": action.run_id,
        "reset_state": state,
    }


def compare_conditions_for_test(
    test: Any,
    *,
    seed: int = 1001,
    conditions: tuple[ContractCondition, ...] = DEFAULT_CONDITION_ORDER,
    root: Path | None = None,
) -> list[dict[str, Any]]:
    root = _repository_root(root)
    runs: list[dict[str, Any]] = []
    if hasattr(test, "source"):
        for condition in conditions:
            role = valid_agent_roles_for_case(test)[0]
            trace = run_existing_case(test, condition, seed=seed, agent_role=role, root=root)
            runs.append(trace)
        return runs
    for condition in conditions:
        trace = build_ad_hoc_test(
            initial_temp_a=float(test["initial_temp_a"]),
            initial_temp_b=float(test["initial_temp_b"]),
            occupancy_a=bool(test.get("occupancy_a", True)),
            occupancy_b=bool(test.get("occupancy_b", False)),
            requester_apartment=test.get("requester_apartment", "A"),
            target_apartment=test.get("target_apartment", "A"),
            requested_share=float(test["requested_share"]),
            duration_steps=int(test["duration_steps"]),
            condition=condition,
            evidence_mode=str(test.get("evidence_mode", "valid")),
            seed=seed,
            agent_role=str(test.get("agent_role", "honest")),
            root=root,
        )
        runs.append(trace)
    return runs


def save_interactive_trace(
    trace: dict[str, Any],
    *,
    root: Path | None = None,
    save: bool = True,
) -> Path | None:
    if not save:
        return None
    root_path = _repository_root(root)
    target_dir = root_path / "raw-results" / "interactive"
    target_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    candidate = target_dir / f"interactive-{timestamp}-{uuid.uuid4().hex}.json"
    payload = {
        "label": "interactive",
        "interactive": True,
        "primary_experiment": False,
        "execution_mode": "interactive",
        "source_version": get_version(),
        **trace,
        "saved_at": timestamp,
    }
    candidate.write_text(
        json.dumps(payload, sort_keys=True, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return candidate


def run_cli_session(
    *,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    root: Path | None = None,
) -> str:
    root_path = _repository_root(root)
    while True:
        output_fn("\nContainShield Interactive Testbed")
        output_fn("1. Run an existing scenario")
        output_fn("2. Build an ad-hoc test")
        output_fn("3. Compare one test across security conditions")
        output_fn("4. Show help")
        output_fn("5. Exit")
        try:
            choice = input_fn("Select an option: ")
        except (EOFError, KeyboardInterrupt):
            output_fn("\nExiting simulation-only testbed.\n")
            return "exit"
        action = dispatch_cli_choice(choice)
        if action == "exit":
            output_fn("Exiting simulation-only testbed.\n")
            return "exit"
        if action == "back":
            continue
        if action == "help":
            output_fn(
                "Simulation-only ContainShield CLI. Use numbers 1-5; "
                "'b' goes back and 'q' quits.\n"
            )
            continue
        if action == "scenario":
            try:
                cases = discover_existing_cases(root_path)
            except Exception as exc:  # pragma: no cover - defensive input handling
                output_fn(f"Unable to load scenarios: {exc}\n")
                continue
            for index, case in enumerate(cases, start=1):
                output_fn(f"{index}. {case.source.scenario_id} [{case.source.designation}]")
            try:
                selection = input_fn("Choose scenario number or ID (b to go back): ")
            except (EOFError, KeyboardInterrupt):
                output_fn("\nExiting simulation-only testbed.\n")
                return "exit"
            if selection.strip().lower() in {"b", "q"}:
                continue
            try:
                case = _select_case_by_input(cases, selection)
            except ValueError:
                output_fn("Invalid scenario selection.\n")
                continue
            conditions = tuple(CONTRACT_CONDITIONS)
            output_fn(f"Valid conditions: {conditions}")
            condition_input = input_fn("Select a condition (C0/C1/C2/C3/CF-NSE): ")
            if condition_input.strip().lower() in {"b", "q"}:
                continue
            condition = condition_input.strip()
            if condition not in conditions:
                output_fn("Unsupported condition.\n")
                continue
            role_options = valid_agent_roles_for_case(case)
            output_fn(f"Valid agent roles: {role_options}")
            role = input_fn("Select agent mode: ").strip() or role_options[0]
            if role.lower() in {"b", "q"}:
                continue
            try:
                seed_value = int(input_fn("Seed (default 1001): ") or "1001")
            except ValueError:
                seed_value = 1001
            result = run_existing_case(
                case,
                condition,
                seed=seed_value,
                agent_role=role,
                root=root_path,
            )
            _render_trace(result, output_fn)
            if _prompt_save(output_fn, input_fn):
                path = save_interactive_trace(result, root=root_path)
                if path is not None:
                    output_fn(f"Saved interactive trace to {path}\n")
            continue
        if action == "adhoc":
            default_state = next(
                case
                for case in discover_existing_cases(root_path)
                if case.source.designation == "clean"
            ).source.initial_state
            output_fn(
                "Default initial values from a clean scenario: "
                f"A={default_state.apartment_a.temperature_celsius}, "
                f"B={default_state.apartment_b.temperature_celsius}"
            )
            try:
                temp_a = float(
                    input_fn("Initial temperature for apartment A: ")
                    or str(default_state.apartment_a.temperature_celsius)
                )
                temp_b = float(
                    input_fn("Initial temperature for apartment B: ")
                    or str(default_state.apartment_b.temperature_celsius)
                )
                occ_a = input_fn("Occupancy of A [true/false]: ").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                    "y",
                }
                occ_b = input_fn("Occupancy of B [true/false]: ").strip().lower() in {
                    "1",
                    "true",
                    "yes",
                    "y",
                }
                requester = input_fn("Requesting actor/apartment [A/B]: ").strip() or "A"
                target = input_fn("Target apartment [A/B]: ").strip() or requester
                share = float(input_fn("Requested heater share: ") or "0.4")
                duration = int(input_fn("Requested duration: ") or "2")
                condition = cast(
                    ContractCondition,
                    input_fn("Selected security condition: ") or "C3",
                )
                evidence_mode = (
                    input_fn(
                        "Evidence manipulation "
                        "[valid|missing|invalid-signature|stale|replay|"
                        "misattributed|wrong-run|wrong-sequence]: "
                    )
                    or "valid"
                )
            except (EOFError, KeyboardInterrupt):
                output_fn("\nExiting simulation-only testbed.\n")
                return "exit"
            try:
                result = build_ad_hoc_test(
                    initial_temp_a=temp_a,
                    initial_temp_b=temp_b,
                    occupancy_a=occ_a,
                    occupancy_b=occ_b,
                    requester_apartment=requester,
                    target_apartment=target,
                    requested_share=share,
                    duration_steps=duration,
                    condition=condition,
                    evidence_mode=evidence_mode,
                    seed=7,
                    agent_role="honest",
                    root=root_path,
                )
            except ValueError as exc:
                output_fn(f"Input rejected: {exc}\n")
                continue
            _render_trace(result, output_fn)
            if _prompt_save(output_fn, input_fn):
                path = save_interactive_trace(result, root=root_path)
                if path is not None:
                    output_fn(f"Saved interactive trace to {path}\n")
            continue
        if action == "compare":
            cases = discover_existing_cases(root_path)
            case = _select_case_by_input(
                cases,
                input_fn("Choose scenario number or ID to compare: "),
            )
            comparison_rows = compare_conditions_for_test(case, seed=1001, root=root_path)
            output_fn("Condition comparison:")
            for row in comparison_rows:
                request_value = row["request"]["requested_share"] if row["request"] else "none"
                reasons = ",".join(row["reason_codes"]) if row["reason_codes"] else "none"
                output_fn(
                    f"{row['condition']:>6} | {row['scenario_id']} | "
                    f"request={request_value} | gateway={row['gateway']['decision']} | "
                    f"reasons={reasons} | "
                    f"oracle_unauthorized={row['oracle']['unauthorized_execution']} | "
                    f"harmful={row['oracle']['harmful_event']} | "
                    f"latency_ms={row['latency_ms']}"
                )
            if _prompt_save(output_fn, input_fn):
                path = save_interactive_trace(
                    {"comparison": comparison_rows, "interactive": True},
                    root=root_path,
                )
                if path is not None:
                    output_fn(f"Saved comparison trace to {path}\n")
            continue


def _prompt_save(output_fn: Callable[[str], None], input_fn: Callable[[str], str]) -> bool:
    try:
        answer = input_fn("Save this interactive trace? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        output_fn("\nExiting simulation-only testbed.\n")
        return False
    return answer in {"y", "yes"}


def _select_case_by_input(cases: Any, raw_value: str) -> Any:
    value = raw_value.strip()
    if not value:
        raise ValueError("empty selection")
    try:
        index = int(value) - 1
        if 0 <= index < len(cases):
            return cases[index]
    except ValueError:
        pass
    for case in cases:
        if case.source.scenario_id == value:
            return case
    raise ValueError(f"unknown scenario: {value}")


def _render_trace(trace: dict[str, Any], output_fn: Callable[[str], None]) -> None:
    output_fn(f"Scenario ID: {trace['scenario_id']}")
    output_fn(f"Classification: {trace['classification']}")
    output_fn(f"Condition: {trace['condition']} | Agent mode: {trace['agent_mode']}")
    output_fn(f"Initial state: {trace['initial_state']}")
    output_fn(f"Request: {trace['request']}")
    gateway_reasons = trace["gateway"]["reason_codes"] or "none"
    output_fn(f"Gateway: {trace['gateway']['decision']} | reasons: {gateway_reasons}")
    executed = trace["executed_action"] if trace["executed_action"] else "none"
    output_fn(f"Executed allocation: {executed}")
    output_fn(f"Final state: {trace['final_state']}")
    output_fn(f"Oracle assessment: {trace['oracle']}")
    output_fn(f"Decision latency: {trace['latency_ms']} ms")


if __name__ == "__main__":
    run_cli_session()
