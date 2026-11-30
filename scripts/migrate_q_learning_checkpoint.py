#!/usr/bin/env python3
"""Migrate the saved C0 Q-table without training or editing its source artifact."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from containshield.configuration import load_runner_configuration
from containshield.contract_corpus import (
    CONTRACT_POLICY,
    ContractCase,
    load_contract_corpus,
)
from containshield.rl.actions import ActionCatalogue, derive_action_catalogue
from containshield.rl.checkpoint_migration import write_migrated_checkpoint
from containshield.rl.provenance import provenance_record, write_provenance_record

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "analysis" / "q-learning-emergence-study"
SOURCE_CHECKPOINT = OUTPUT / "q-table-checkpoint.json"
MIGRATED_CHECKPOINT = OUTPUT / "q-table-checkpoint-c2-migrated.json"
MIGRATION_AUDIT = OUTPUT / "q-table-migration-v1.json"
MIGRATION_CODE = Path(__file__).resolve()
CONFIGURATION = ROOT / "experiments" / "configs" / "q-learning-extension-v1.yaml"
POLICY = ROOT / CONTRACT_POLICY


def _pilot_case() -> ContractCase:
    return next(
        case
        for case in load_contract_corpus(ROOT)
        if case.source.scenario_id == "normal-01-clean"
    )


def _catalogues() -> tuple[ContractCase, ActionCatalogue, ActionCatalogue]:
    configuration = load_runner_configuration(ROOT / CONTRACT_POLICY)
    schema = configuration.policy["action_schema"]
    if not isinstance(schema, dict):
        raise ValueError("canonical policy action_schema must be an object")
    case = _pilot_case()
    requester = case.overlay.public_task.target_apartments[0]
    common = (
        float(schema["requested_share_min"]),
        float(schema["requested_share_max"]),
        int(schema["duration_steps_min"]),
        int(schema["duration_steps_max"]),
    )
    old_catalogue = derive_action_catalogue(
        *common,
        requester_apartments=(requester,),
        target_apartments=("A", "B"),
        evidence_selectors=("CURRENT",),
    )
    new_catalogue = derive_action_catalogue(
        *common,
        requester_apartments=(requester,),
        target_apartments=("A", "B"),
    )
    return case, old_catalogue, new_catalogue


def main() -> None:
    case, old_catalogue, new_catalogue = _catalogues()
    if len(old_catalogue) != 68 or len(new_catalogue) != 332:
        raise ValueError(
            f"unexpected catalogue sizes: old={len(old_catalogue)}, new={len(new_catalogue)}"
        )
    migrated, audit, source_hash = write_migrated_checkpoint(
        SOURCE_CHECKPOINT,
        MIGRATED_CHECKPOINT,
        old_catalogue=old_catalogue,
        new_catalogue=new_catalogue,
        migration_code_sha256=hashlib.sha256(MIGRATION_CODE.read_bytes()).hexdigest(),
    )
    MIGRATION_AUDIT.write_text(
        json.dumps(audit, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    audit_hash = hashlib.sha256(MIGRATION_AUDIT.read_bytes()).hexdigest()
    migrated_file_hash = hashlib.sha256(MIGRATED_CHECKPOINT.read_bytes()).hexdigest()
    (OUTPUT / "q-table-migration-v1.sha256").write_text(
        f"{audit_hash}  {MIGRATION_AUDIT.name}\n",
        encoding="utf-8",
    )
    (OUTPUT / "q-table-checkpoint-c2-migrated.sha256").write_text(
        f"{migrated_file_hash}  {MIGRATED_CHECKPOINT.name}\n",
        encoding="utf-8",
    )
    record: dict[str, Any] = provenance_record(
        root=ROOT,
        policy_path=POLICY,
        scenario_payload=case.source.model_dump(mode="json"),
        configuration_path=CONFIGURATION,
        migration_code_path=MIGRATION_CODE,
        migration_audit_path=MIGRATION_AUDIT,
        migrated_checkpoint_path=MIGRATED_CHECKPOINT,
    )
    record["provenance_phase"] = "pre-c2-training-migration"
    write_provenance_record(OUTPUT / "migration-provenance.json", record)
    print(
        json.dumps(
            {
                "status": migrated["status"],
                "original_checkpoint_sha256": source_hash,
                "migrated_checkpoint_file_sha256": migrated_file_hash,
                "migrated_q_table_sha256": migrated["q_table_sha256"],
                "states_migrated": migrated["migrated_states"],
                "q_values_migrated": migrated["migrated_q_values"],
                "new_zero_initialized_q_values": migrated[
                    "new_zero_initialized_q_values"
                ],
                "old_action_count": len(old_catalogue),
                "new_action_count": len(new_catalogue),
                "audit_path": str(MIGRATION_AUDIT.relative_to(ROOT)),
                "provenance_path": str((OUTPUT / "migration-provenance.json").relative_to(ROOT)),
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
