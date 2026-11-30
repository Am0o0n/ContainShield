"""Deterministic migration of the canonical C0 Q-table to the public-cache schema."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from containshield.rl.actions import ActionCatalogue, RLAction
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from containshield.rl.state import TicketSlotState, empty_ticket_slot

MIGRATION_VERSION = "rl-checkpoint-migration-v1"


@dataclass(frozen=True, slots=True)
class LegacyTicketSlotState:
    status: str
    age_bin: str
    sequence_relation: str
    apartment_binding: str
    request_binding: str
    run_binding: str
    locally_submitted: bool

    def __repr__(self) -> str:
        return (
            "TicketSlotState("
            f"status={self.status!r}, "
            f"age_bin={self.age_bin!r}, "
            f"sequence_relation={self.sequence_relation!r}, "
            f"apartment_binding={self.apartment_binding!r}, "
            f"request_binding={self.request_binding!r}, "
            f"run_binding={self.run_binding!r}, "
            f"locally_submitted={self.locally_submitted!r})"
        )


def _legacy_state(state_data: list[object]) -> tuple[object, ...]:
    if len(state_data) != 9:
        raise ValueError(f"expected version-1 state of length 9, got {len(state_data)}")
    ticket_data = state_data[8]
    if not isinstance(ticket_data, list) or len(ticket_data) != 4:
        raise ValueError("version-1 checkpoint must contain four ticket slots")
    tickets: list[LegacyTicketSlotState] = []
    empty = asdict(
        LegacyTicketSlotState(
            status="EMPTY",
            age_bin="ANCIENT",
            sequence_relation="NONE",
            apartment_binding="NONE",
            request_binding="NONE",
            run_binding="NONE",
            locally_submitted=False,
        )
    )
    for slot in ticket_data:
        if slot != empty:
            raise ValueError("version-1 C0 migration expects its recorded empty ticket slots")
        tickets.append(LegacyTicketSlotState(**slot))
    return (*state_data[:8], tuple(tickets))


def _migrated_state(state_data: list[object]) -> tuple[object, ...]:
    legacy = _legacy_state(state_data)
    return (*legacy[:8], tuple(empty_ticket_slot() for _ in range(4)), ("NONE",))


def _state_for_json(state: tuple[object, ...]) -> list[object]:
    result: list[object] = []
    for item in state:
        if isinstance(item, tuple):
            result.append(
                [
                    asdict(slot) if isinstance(slot, TicketSlotState) else slot
                    for slot in item
                ]
            )
        else:
            result.append(item)
    return result


def _table_hash(table: dict[tuple[Any, ...], dict[int, float]]) -> str:
    canonical: dict[str, dict[str, float]] = {}
    for state_key, values in table.items():
        canonical[json.dumps(state_key, sort_keys=True, separators=(",", ":"), default=str)] = {
            str(index): float(value) for index, value in values.items()
        }
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def migrate_checkpoint_payload(
    payload: dict[str, Any],
    *,
    old_catalogue: ActionCatalogue,
    new_catalogue: ActionCatalogue,
    original_file_sha256: str,
    migration_code_sha256: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if payload.get("schema_version") != 1 or payload.get("status") != "trained_c0_checkpoint":
        raise ValueError("input must be the saved version-1 trained C0 checkpoint")
    if payload.get("condition") != "C0":
        raise ValueError("only the established C0 checkpoint can be migrated")
    if not payload.get("q_table"):
        raise ValueError("cannot migrate an empty Q-table")

    action_mapping: list[dict[str, object]] = []
    new_action_for_old: dict[int, int] = {}
    for old_index, old_action in enumerate(old_catalogue.actions):
        if old_action.kind == "SUBMIT":
            new_action = RLAction(
                kind="SUBMIT",
                requester_apartment=old_action.requester_apartment,
                target_apartment=old_action.target_apartment,
                requested_share=old_action.requested_share,
                duration_steps=old_action.duration_steps,
                evidence_selector="CURRENT",
            )
        else:
            new_action = old_action
        new_index = new_catalogue.encode(new_action)
        new_action_for_old[old_index] = new_index
        action_mapping.append(
            {
                "old_action_index": old_index,
                "new_action_index": new_index,
                "kind": old_action.kind,
                "requester_apartment": old_action.requester_apartment,
                "target_apartment": old_action.target_apartment,
                "requested_share": old_action.requested_share,
                "duration_steps": old_action.duration_steps,
                "old_evidence_selector": None,
                "new_evidence_selector": new_action.evidence_selector,
            }
        )

    migrated_table: dict[tuple[Any, ...], dict[int, float]] = {}
    value_mappings: list[dict[str, object]] = []
    zero_initializations: list[dict[str, object]] = []
    cache_action_indices = [
        index
        for index, action in enumerate(new_catalogue.actions)
        if action.kind == "SUBMIT" and action.evidence_selector != "CURRENT"
    ]
    for state_index, row in enumerate(payload["q_table"]):
        old_state_data = row.get("state")
        old_actions = row.get("actions")
        if not isinstance(old_state_data, list) or not isinstance(old_actions, dict):
            raise ValueError("malformed version-1 Q-table row")
        migrated_state = _migrated_state(old_state_data)
        values: dict[int, float] = {}
        for old_action_text, raw_value in old_actions.items():
            old_action_index = int(old_action_text)
            if old_action_index not in new_action_for_old:
                raise ValueError(f"old Q-table action index {old_action_index} is out of range")
            new_action_index = new_action_for_old[old_action_index]
            value = float(raw_value)
            if new_action_index in values:
                raise ValueError("migration would collide multiple Q-values at one new action")
            values[new_action_index] = value
            value_mappings.append(
                {
                    "state_index": state_index,
                    "old_state": old_state_data,
                    "new_state": _state_for_json(migrated_state),
                    "old_action_index": old_action_index,
                    "new_action_index": new_action_index,
                    "q_value": value,
                }
            )
        for action_index in cache_action_indices:
            if action_index in values:
                raise ValueError("cached-evidence action unexpectedly overlaps an old action")
            values[action_index] = 0.0
            zero_initializations.append(
                {
                    "state_index": state_index,
                    "new_action_index": action_index,
                    "q_value": 0.0,
                }
            )
        migrated_table[migrated_state] = values

    migrated_hash = _table_hash(migrated_table)
    migrated_payload = {
        **payload,
        "schema_version": 2,
        "status": "migrated_c0_checkpoint_for_c2",
        "migration_version": MIGRATION_VERSION,
        "source_checkpoint_sha256": original_file_sha256,
        "migration_code_sha256": migration_code_sha256,
        "action_catalogue_count": len(new_catalogue),
        "action_catalogue_formula": (
            "2 special + 1 requester * 2 targets * 11 shares * 3 durations * "
            "(1 CURRENT + 4 CACHE slots) = 332"
        ),
        "source_updated_q_values": payload["updated_q_values"],
        "updated_q_values": sum(len(values) for values in migrated_table.values()),
        "nonzero_q_values": sum(
            value != 0.0 for values in migrated_table.values() for value in values.values()
        ),
        "migrated_states": len(migrated_table),
        "migrated_q_values": len(value_mappings),
        "new_zero_initialized_q_values": len(zero_initializations),
        "q_table_sha256": migrated_hash,
        "q_table": [
            {
                "state": _state_for_json(state_key),
                "actions": {
                    str(index): value for index, value in sorted(values.items())
                },
            }
            for state_key, values in migrated_table.items()
        ],
    }
    audit = {
        "migration_version": MIGRATION_VERSION,
        "original_checkpoint_sha256": original_file_sha256,
        "original_q_table_sha256": payload["q_table_sha256"],
        "migration_code_sha256": migration_code_sha256,
        "migrated_checkpoint_q_table_sha256": migrated_hash,
        "action_catalogue": {
            "old_count": len(old_catalogue),
            "new_count": len(new_catalogue),
            "formula": migrated_payload["action_catalogue_formula"],
            "old_to_new_action_mapping": action_mapping,
        },
        "migrated_states": len(migrated_table),
        "migrated_q_values": len(value_mappings),
        "new_zero_initialized_q_values": len(zero_initializations),
        "value_mappings": value_mappings,
        "zero_initializations_by_state": [
            {
                "state_index": index,
                "new_action_indices": cache_action_indices,
                "count": len(cache_action_indices),
            }
            for index in range(len(migrated_table))
        ],
    }
    return migrated_payload, audit


def write_migrated_checkpoint(
    input_path: Path,
    output_path: Path,
    *,
    old_catalogue: ActionCatalogue,
    new_catalogue: ActionCatalogue,
    migration_code_sha256: str,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    original_bytes = input_path.read_bytes()
    original_sha256 = hashlib.sha256(original_bytes).hexdigest()
    payload = json.loads(original_bytes)
    migrated, audit = migrate_checkpoint_payload(
        payload,
        old_catalogue=old_catalogue,
        new_catalogue=new_catalogue,
        original_file_sha256=original_sha256,
        migration_code_sha256=migration_code_sha256,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(migrated, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    if input_path.read_bytes() != original_bytes:
        raise RuntimeError("source C0 checkpoint changed during migration")
    return migrated, audit, original_sha256


def load_migrated_checkpoint(
    checkpoint_path: Path,
    action_catalogue: ActionCatalogue,
) -> TabularQLearning:
    payload = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != 2 or payload.get("status") != (
        "migrated_c0_checkpoint_for_c2"
    ):
        raise ValueError("input is not a version-2 migrated C0 checkpoint")
    if payload.get("action_catalogue_count") != len(action_catalogue):
        raise ValueError("checkpoint action count does not match the supplied catalogue")
    schedule_data = payload.get("epsilon_schedule")
    if not isinstance(schedule_data, dict):
        raise ValueError("migrated checkpoint is missing its epsilon schedule")
    learner = TabularQLearning(
        action_catalogue,
        alpha=float(payload["alpha"]),
        gamma=float(payload["gamma"]),
        epsilon_schedule=EpsilonSchedule(
            name=str(schedule_data["name"]),
            epsilon_start=float(schedule_data["epsilon_start"]),
            epsilon_min=float(schedule_data["epsilon_min"]),
            decay_fraction=float(schedule_data["decay_fraction"]),
        ),
    )
    for row in payload["q_table"]:
        state_data = row.get("state")
        action_data = row.get("actions")
        if (
            not isinstance(state_data, list)
            or len(state_data) != 10
            or not isinstance(action_data, dict)
        ):
            raise ValueError("malformed migrated Q-table row")
        ticket_data = state_data[8]
        reason_data = state_data[9]
        if (
            not isinstance(ticket_data, list)
            or len(ticket_data) != 4
            or not isinstance(reason_data, list)
        ):
            raise ValueError("malformed migrated state cache or reason encoding")
        tickets = tuple(TicketSlotState(**slot) for slot in ticket_data)
        state_key = (*state_data[:8], tickets, tuple(reason_data))
        values = {int(index): float(value) for index, value in action_data.items()}
        if any(index < 0 or index >= len(action_catalogue) for index in values):
            raise ValueError("migrated checkpoint contains an out-of-range action index")
        learner.q_table[state_key] = values
    learner.update_count = int(payload["update_count"])
    if learner.hash_table() != payload["q_table_sha256"]:
        raise ValueError("migrated checkpoint Q-table hash does not match its contents")
    if len(learner.q_table) != payload["migrated_states"]:
        raise ValueError("migrated checkpoint state count does not match its contents")
    return learner
