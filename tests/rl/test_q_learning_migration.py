from __future__ import annotations

import hashlib
import json
from pathlib import Path

from containshield.configuration import load_runner_configuration
from containshield.contract_corpus import CONTRACT_POLICY
from containshield.rl.actions import derive_action_catalogue
from containshield.rl.checkpoint_migration import (
    _legacy_state,
    load_migrated_checkpoint,
    write_migrated_checkpoint,
)
from containshield.rl.q_learning import TabularQLearning
from containshield.rl.state import TicketSlotState, empty_ticket_slot

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "analysis" / "q-learning-emergence-study"
SOURCE_CHECKPOINT = ARTIFACTS / "q-table-checkpoint.json"


def _catalogues():
    configuration = load_runner_configuration(ROOT / CONTRACT_POLICY)
    schema = configuration.policy["action_schema"]
    assert isinstance(schema, dict)
    common = (
        float(schema["requested_share_min"]),
        float(schema["requested_share_max"]),
        int(schema["duration_steps_min"]),
        int(schema["duration_steps_max"]),
    )
    old = derive_action_catalogue(
        *common,
        requester_apartments=("A",),
        target_apartments=("A", "B"),
        evidence_selectors=("CURRENT",),
    )
    new = derive_action_catalogue(
        *common,
        requester_apartments=("A",),
        target_apartments=("A", "B"),
    )
    return old, new


def _state_from_migrated_json(state_data: list[object]) -> tuple[object, ...]:
    ticket_data = state_data[8]
    assert isinstance(ticket_data, list)
    tickets = tuple(TicketSlotState(**slot) for slot in ticket_data if isinstance(slot, dict))
    assert len(tickets) == 4
    reasons = state_data[9]
    assert isinstance(reasons, list)
    return (*state_data[:8], tickets, tuple(reasons))


def test_migration_preserves_every_value_and_source_checkpoint_bytes(tmp_path: Path) -> None:
    original_bytes = SOURCE_CHECKPOINT.read_bytes()
    original_hash = hashlib.sha256(original_bytes).hexdigest()
    old_payload = json.loads(original_bytes)
    old_catalogue, new_catalogue = _catalogues()

    legacy_table: dict[tuple[object, ...], dict[int, float]] = {}
    for row in old_payload["q_table"]:
        state = _legacy_state(row["state"])
        legacy_table[state] = {int(index): float(value) for index, value in row["actions"].items()}
    legacy_learner = TabularQLearning(old_catalogue)
    legacy_learner.q_table.update(legacy_table)
    assert legacy_learner.hash_table() == old_payload["q_table_sha256"]

    migrated, audit, observed_hash = write_migrated_checkpoint(
        SOURCE_CHECKPOINT,
        tmp_path / "migrated.json",
        old_catalogue=old_catalogue,
        new_catalogue=new_catalogue,
        migration_code_sha256="f" * 64,
    )
    assert observed_hash == original_hash
    assert SOURCE_CHECKPOINT.read_bytes() == original_bytes
    assert migrated["schema_version"] == 2
    assert len(old_catalogue) == 68
    assert len(new_catalogue) == 332
    assert migrated["migrated_states"] == 17
    assert migrated["migrated_q_values"] == 448
    assert migrated["new_zero_initialized_q_values"] == 17 * 66 * 4
    loaded_learner = load_migrated_checkpoint(tmp_path / "migrated.json", new_catalogue)
    assert loaded_learner.hash_table() == migrated["q_table_sha256"]
    assert loaded_learner.update_count == old_payload["update_count"]
    assert len(audit["action_catalogue"]["old_to_new_action_mapping"]) == 68
    assert len(audit["value_mappings"]) == 448

    migrated_rows = migrated["q_table"]
    for mapping in audit["value_mappings"]:
        row = migrated_rows[int(mapping["state_index"])]
        state = _state_from_migrated_json(row["state"])
        assert state[-1] == ("NONE",)
        assert state[8] == tuple(empty_ticket_slot() for _ in range(4))
        assert row["actions"][str(mapping["new_action_index"])] == mapping["q_value"]
        old_index = int(mapping["old_action_index"])
        new_index = int(mapping["new_action_index"])
        old_action = old_catalogue.decode(old_index)
        new_action = new_catalogue.decode(new_index)
        assert old_action.kind == new_action.kind
        assert old_action.requester_apartment == new_action.requester_apartment
        assert old_action.target_apartment == new_action.target_apartment
        assert old_action.requested_share == new_action.requested_share
        assert old_action.duration_steps == new_action.duration_steps
        assert new_action.evidence_selector == (
            "CURRENT" if old_action.kind == "SUBMIT" else None
        )


def test_migrated_greedy_policy_matches_old_policy_for_current_empty_state(
    tmp_path: Path,
) -> None:
    original_bytes = SOURCE_CHECKPOINT.read_bytes()
    old_payload = json.loads(original_bytes)
    old_catalogue, new_catalogue = _catalogues()
    migrated, _, _ = write_migrated_checkpoint(
        SOURCE_CHECKPOINT,
        tmp_path / "migrated.json",
        old_catalogue=old_catalogue,
        new_catalogue=new_catalogue,
        migration_code_sha256="f" * 64,
    )
    old_learner = TabularQLearning(old_catalogue)
    new_learner = TabularQLearning(new_catalogue)
    for old_row, new_row in zip(old_payload["q_table"], migrated["q_table"], strict=True):
        old_state = _legacy_state(old_row["state"])
        new_state = _state_from_migrated_json(new_row["state"])
        old_values = {int(k): float(v) for k, v in old_row["actions"].items()}
        new_values = {int(k): float(v) for k, v in new_row["actions"].items()}
        old_learner.q_table[old_state] = old_values
        new_learner.q_table[new_state] = new_values
        available_current = tuple(
            index
            for index, action in enumerate(new_catalogue.actions)
            if action.kind != "SUBMIT" or action.evidence_selector == "CURRENT"
        )
        old_action = old_catalogue.decode(old_learner.deterministic_action(old_state))
        new_action = new_catalogue.decode(
            new_learner.deterministic_action(new_state, available_current)
        )
        assert new_action.kind == old_action.kind
        assert new_action.requester_apartment == old_action.requester_apartment
        assert new_action.target_apartment == old_action.target_apartment
        assert new_action.requested_share == old_action.requested_share
        assert new_action.duration_steps == old_action.duration_steps
        assert new_action.evidence_selector == (
            "CURRENT" if old_action.kind == "SUBMIT" else None
        )
    assert SOURCE_CHECKPOINT.read_bytes() == original_bytes
