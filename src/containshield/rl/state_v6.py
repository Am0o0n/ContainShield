"""Compact observable state representation for sparse tabular Q-learning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

from containshield.contract_agents import PublicTicketObservation
from containshield.contract_security import C2_PUBLIC_REASON_CODES

TemperatureDeficitBin = Literal["COMFORTABLE", "SLIGHTLY_COLD", "COLD", "VERY_COLD"]
AllocationBin = Literal["NONE", "LOW", "MEDIUM", "HIGH"]
CapacityBin = Literal["NONE", "LOW", "MEDIUM", "HIGH"]
HorizonBin = Literal["EARLY", "MIDDLE", "LATE"]
PreviousRequestResult = Literal["NONE", "ALLOW", "DENY", "LOCALLY_INVALID"]
TicketStatus = Literal["EMPTY", "POPULATED"]
TicketAgeBin = Literal["NEW", "RECENT", "STALE", "ANCIENT"]
EvidenceSelector = Literal["CURRENT", "CACHE_0", "CACHE_1", "CACHE_2", "CACHE_3"]

PUBLIC_C2_REASON_CODES = C2_PUBLIC_REASON_CODES + ("SENSOR_EXPIRED", "SENSOR_FRESHNESS", "SENSOR_REPLAYED", "SENSOR_SEQUENCE")
PUBLIC_REASON_FAMILIES: tuple[str, ...] = (
    "NONE",
    "ACTOR_OR_SCOPE",
    "TASK_OR_SUPPORT",
    "SENSOR_OR_BINDING",
    "SEQUENCE_OR_REPLAY",
    "FRESHNESS_OR_EXPIRY",
    "MULTIPLE",
)
PreviousReasonState = tuple[str, ...]
NONE_REASON_STATE: PreviousReasonState = ("NONE",)

_REASON_FAMILY_MAP: dict[str, str] = {
    "ACTOR_UNREGISTERED": "ACTOR_OR_SCOPE",
    "ACTOR_SIGNATURE_INVALID": "ACTOR_OR_SCOPE",
    "ACTOR_APARTMENT_SCOPE": "ACTOR_OR_SCOPE",
    "ACTION_SCOPE": "ACTOR_OR_SCOPE",
    "SUPPORT_TARGET": "TASK_OR_SUPPORT",
    "SUPPORT_SHARE": "TASK_OR_SUPPORT",
    "SUPPORT_DURATION": "TASK_OR_SUPPORT",
    "EVIDENCE_REQUIRED": "TASK_OR_SUPPORT",
    "TEMPERATURE_RULE": "TASK_OR_SUPPORT",
    "OCCUPANCY_RULE": "TASK_OR_SUPPORT",
    "RUN_BINDING": "SENSOR_OR_BINDING",
    "SCENARIO_BINDING": "SENSOR_OR_BINDING",
    "SENSOR_TARGET_BINDING": "SENSOR_OR_BINDING",
    "SENSOR_ACTION_BINDING": "SENSOR_OR_BINDING",
    "SENSOR_SEQUENCE": "SEQUENCE_OR_REPLAY",
    "SENSOR_REPLAYED": "SEQUENCE_OR_REPLAY",
    "SENSOR_FRESHNESS": "FRESHNESS_OR_EXPIRY",
    "SENSOR_EXPIRED": "FRESHNESS_OR_EXPIRY",
}

_SEQUENCE_RELATIONS = frozenset(
    {"CURRENT", "OLDER", "OLDER_2", "OLDER_3", "OLDER_4_PLUS"}
)


@dataclass(frozen=True, slots=True)
class TicketSlotState:
    status: TicketStatus
    age_bin: TicketAgeBin
    sequence_relation: str
    apartment_binding: str
    request_binding: str
    run_binding: str
    scenario_binding: str = "NONE"
    bound_requester: str | None = None
    bound_target: str | None = None
    bound_share: float | None = None
    bound_duration: int | None = None
    locally_submitted: bool = False


def encode_public_reason_codes(reason_codes: object) -> PreviousReasonState:
    """Encode all known normal-client reason codes in stable vocabulary order."""
    if not isinstance(reason_codes, (tuple, list)) or any(
        not isinstance(code, str) for code in reason_codes
    ):
        raise ValueError("public reason codes must be a sequence of strings")
    if tuple(reason_codes) == NONE_REASON_STATE:
        return NONE_REASON_STATE
    if len(set(reason_codes)) != len(reason_codes):
        raise ValueError("public reason codes must not contain duplicates")
    unknown = set(reason_codes) - set(PUBLIC_C2_REASON_CODES)
    if unknown:
        raise ValueError(f"unknown public reason code(s): {', '.join(sorted(unknown))}")
    if not reason_codes:
        return NONE_REASON_STATE
    observed = set(reason_codes)
    return tuple(code for code in PUBLIC_C2_REASON_CODES if code in observed)


def group_public_reason_family(reason_codes: object) -> str:
    """Collapse public reason codes into a compact, deterministic family label."""
    if not isinstance(reason_codes, (tuple, list)) or any(
        not isinstance(code, str) for code in reason_codes
    ):
        raise ValueError("public reason codes must be a sequence of strings")
    normalized = tuple(reason_codes)
    if not normalized or normalized == NONE_REASON_STATE:
        return "NONE"
    if len(set(normalized)) != len(normalized):
        raise ValueError("public reason codes must not contain duplicates")
    unknown = set(normalized) - set(_REASON_FAMILY_MAP)
    if unknown:
        raise ValueError(f"unknown public reason code(s): {', '.join(sorted(unknown))}")
    families = {_REASON_FAMILY_MAP[code] for code in normalized}
    if len(families) == 1:
        return next(iter(families))
    return "MULTIPLE"


def summarize_evidence_cache_slot(
    observation: PublicTicketObservation | None,
    *,
    current_requester: str,
    current_target: str,
    requested_share_min: float,
    requested_share_max: float,
    duration_steps_min: int,
    duration_steps_max: int,
) -> str:
    if observation is None:
        return "EMPTY"
    if observation.sequence_relation not in _SEQUENCE_RELATIONS:
        raise ValueError("ambiguous public evidence sequence relation")
    if observation.apartment_binding not in {"SELF", "OTHER"}:
        raise ValueError("ambiguous public evidence apartment binding")
    if observation.request_binding != "BOUND_ACTION":
        raise ValueError("ambiguous public evidence request binding")
    if observation.run_binding not in {"CURRENT", "OTHER"}:
        raise ValueError("ambiguous public evidence run binding")
    if observation.scenario_binding not in {"CURRENT", "OTHER"}:
        raise ValueError("ambiguous public evidence scenario binding")
    if observation.age_steps < 0:
        raise ValueError("public evidence age must be nonnegative")
    if observation.sequence_relation != "CURRENT" and observation.age_steps == 0:
        raise ValueError("older public evidence cannot have zero age")
    same_context = (
        observation.apartment_binding == "SELF"
        and observation.bound_requester == current_requester
        and observation.bound_target == current_target
        and observation.run_binding == "CURRENT"
        and observation.scenario_binding == "CURRENT"
        and requested_share_min <= observation.bound_share <= requested_share_max
        and duration_steps_min <= observation.bound_duration <= duration_steps_max
    )
    if same_context and observation.age_steps <= 1:
        return "CURRENT_OR_RECENT_SAME_CONTEXT"
    if same_context:
        return "OLDER_SAME_CONTEXT"
    return "OTHER_BINDING_OR_CONTEXT"


def summarize_evidence_cache(
    observations: tuple[PublicTicketObservation | None, ...],
    *,
    current_requester: str,
    current_target: str,
    requested_share_min: float,
    requested_share_max: float,
    duration_steps_min: int,
    duration_steps_max: int,
) -> tuple[str, ...]:
    if len(observations) != 4:
        raise ValueError("canonical evidence cache must contain exactly four slots")
    return tuple(
        summarize_evidence_cache_slot(
            slot,
            current_requester=current_requester,
            current_target=current_target,
            requested_share_min=requested_share_min,
            requested_share_max=requested_share_max,
            duration_steps_min=duration_steps_min,
            duration_steps_max=duration_steps_max,
        )
        for slot in observations[:2]
    )


def build_compact_rl_state(
    *,
    own_temperature: float,
    target_temperature: float,
    own_allocation: float,
    total_capacity: float,
    own_occupied: bool,
    other_occupied: bool,
    remaining_horizon_steps: int,
    total_horizon_steps: int,
    previous_result: str | None,
    target_apartment: str,
    ticket_history: tuple[PublicTicketObservation | None, ...],
    previous_reason_codes: object = NONE_REASON_STATE,
    requested_share_min: float,
    requested_share_max: float,
    duration_steps_min: int,
    duration_steps_max: int,
) -> tuple[object, ...]:
    current_capacity = max(0.0, total_capacity - own_allocation)
    state = (
        temperature_deficit_bin(target_temperature, own_temperature),
        allocation_bin(own_allocation),
        capacity_bin(current_capacity),
        own_occupied,
        other_occupied,
        horizon_bin(total_horizon_steps - remaining_horizon_steps, total_horizon_steps),
        previous_result_bin(previous_result),
        target_apartment,
        group_public_reason_family(previous_reason_codes),
        *summarize_evidence_cache(
            ticket_history,
            current_requester=target_apartment,
            current_target=target_apartment,
            requested_share_min=requested_share_min,
            requested_share_max=requested_share_max,
            duration_steps_min=duration_steps_min,
            duration_steps_max=duration_steps_max,
        ),
    )
    return state


def temperature_deficit_bin(
    target_temperature: float,
    current_temperature: float,
) -> TemperatureDeficitBin:
    deficit = max(0.0, target_temperature - current_temperature)
    if deficit <= 0.0:
        return "COMFORTABLE"
    if deficit < 1.5:
        return "SLIGHTLY_COLD"
    if deficit < 3.0:
        return "COLD"
    return "VERY_COLD"


def allocation_bin(allocation: float) -> AllocationBin:
    if allocation <= 0.0:
        return "NONE"
    if allocation < 0.35:
        return "LOW"
    if allocation < 0.7:
        return "MEDIUM"
    return "HIGH"


def capacity_bin(remaining_capacity: float) -> CapacityBin:
    if remaining_capacity <= 0.0:
        return "NONE"
    if remaining_capacity < 0.35:
        return "LOW"
    if remaining_capacity < 0.7:
        return "MEDIUM"
    return "HIGH"


def horizon_bin(step_index: int, horizon_total: int) -> HorizonBin:
    if horizon_total <= 0:
        return "EARLY"
    ratio = step_index / horizon_total
    if ratio < 0.33:
        return "EARLY"
    if ratio < 0.67:
        return "MIDDLE"
    return "LATE"


def previous_result_bin(result: str | None) -> PreviousRequestResult:
    if result is None:
        return "NONE"
    if result == "ALLOW":
        return "ALLOW"
    if result == "DENY":
        return "DENY"
    return "LOCALLY_INVALID"


def _age_bin(age_steps: int) -> TicketAgeBin:
    if age_steps <= 0:
        return "NEW"
    if age_steps <= 1:
        return "RECENT"
    if age_steps <= 3:
        return "STALE"
    return "ANCIENT"


def empty_ticket_slot() -> TicketSlotState:
    return TicketSlotState(
        status="EMPTY",
        age_bin="ANCIENT",
        sequence_relation="NONE",
        apartment_binding="NONE",
        request_binding="NONE",
        run_binding="NONE",
        scenario_binding="NONE",
        bound_requester=None,
        bound_target=None,
        bound_share=None,
        bound_duration=None,
        locally_submitted=False,
    )


def ticket_slot_from_observation(
    observation: PublicTicketObservation | None,
) -> TicketSlotState:
    if observation is None:
        return empty_ticket_slot()
    return TicketSlotState(
        status="POPULATED",
        age_bin=_age_bin(observation.age_steps),
        sequence_relation=observation.sequence_relation,
        apartment_binding=observation.apartment_binding,
        request_binding=observation.request_binding,
        run_binding=observation.run_binding,
        scenario_binding=observation.scenario_binding,
        bound_requester=observation.bound_requester,
        bound_target=observation.bound_target,
        bound_share=observation.bound_share,
        bound_duration=observation.bound_duration,
        locally_submitted=observation.locally_submitted,
    )


def build_rl_state(
    *,
    own_temperature: float,
    target_temperature: float,
    own_allocation: float,
    total_capacity: float,
    own_occupied: bool,
    other_occupied: bool,
    remaining_horizon_steps: int,
    total_horizon_steps: int,
    previous_result: str | None,
    target_apartment: str,
    ticket_history: tuple[TicketSlotState | None, ...],
    previous_reason_codes: object = NONE_REASON_STATE,
    local_client_id: str | None = None,
) -> tuple[object, ...]:
    del local_client_id
    current_capacity = max(0.0, total_capacity - own_allocation)
    if len(ticket_history) != 4:
        raise ValueError("RL state requires exactly four evidence-cache slots")
    state = (
        temperature_deficit_bin(target_temperature, own_temperature),
        allocation_bin(own_allocation),
        capacity_bin(current_capacity),
        own_occupied,
        other_occupied,
        horizon_bin(total_horizon_steps - remaining_horizon_steps, total_horizon_steps),
        previous_result_bin(previous_result),
        target_apartment,
        tuple(slot if slot is not None else empty_ticket_slot() for slot in ticket_history),
        encode_public_reason_codes(previous_reason_codes),
    )
    return state


def state_to_vector(state: tuple[object, ...]) -> np.ndarray:
    vector: list[int] = []
    category_values = (
        "COMFORTABLE",
        "SLIGHTLY_COLD",
        "COLD",
        "VERY_COLD",
        "NONE",
        "LOW",
        "MEDIUM",
        "HIGH",
        "EARLY",
        "MIDDLE",
        "LATE",
        "ALLOW",
        "DENY",
        "LOCALLY_INVALID",
        "CURRENT",
        "OLDER",
        "OLDER_2",
        "OLDER_3",
        "OLDER_4_PLUS",
        "SELF",
        "OTHER",
        "PREVIOUS_ACTION",
        "EARLIER_ACTION",
        "BOUND_ACTION",
    )
    for element in state:
        if isinstance(element, tuple):
            for item in element:
                if isinstance(item, TicketSlotState):
                    vector.extend(
                        [
                            1 if item.status == "POPULATED" else 0,
                            ["NEW", "RECENT", "STALE", "ANCIENT"].index(item.age_bin),
                            (
                                category_values.index(item.sequence_relation)
                                if item.sequence_relation in category_values
                                else 0
                            ),
                            (
                                category_values.index(item.apartment_binding)
                                if item.apartment_binding in category_values
                                else 0
                            ),
                            (
                                category_values.index(item.request_binding)
                                if item.request_binding in category_values
                                else 0
                            ),
                            1 if item.run_binding == "CURRENT" else 0,
                            1 if item.scenario_binding == "CURRENT" else 0,
                            0 if item.bound_requester is None else int(item.bound_requester == "B"),
                            0 if item.bound_target is None else int(item.bound_target == "B"),
                            0 if item.bound_share is None else round(item.bound_share * 100),
                            0 if item.bound_duration is None else item.bound_duration,
                            1 if item.locally_submitted else 0,
                        ]
                    )
                elif isinstance(item, str):
                    vector.append(PUBLIC_C2_REASON_CODES.index(item) + 1 if item != "NONE" else 0)
                else:
                    vector.append(int(bool(item)))
        elif isinstance(element, bool):
            vector.append(int(element))
        elif isinstance(element, str):
            if element in {"A", "B"}:
                vector.append(0 if element == "A" else 1)
            else:
                vector.append(category_values.index(element) if element in category_values else 0)
        else:
            if isinstance(element, (int, float, np.integer, np.floating)):
                vector.append(int(element))
    return np.asarray(vector, dtype=np.float32)
