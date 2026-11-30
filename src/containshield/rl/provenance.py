"""Content hashes recorded before every future Q-learning training run."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_tree_sha256(root: Path) -> str:
    source_files = sorted(
        path
        for folder in (root / "src", root / "scripts", root / "tests" / "rl")
        if folder.exists()
        for path in folder.rglob("*.py")
    )
    digest = hashlib.sha256()
    for path in source_files:
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        content = path.read_bytes()
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def provenance_record(
    *,
    root: Path,
    policy_path: Path,
    scenario_payload: dict[str, Any],
    configuration_path: Path,
    migration_code_path: Path,
    migration_audit_path: Path,
    migrated_checkpoint_path: Path,
) -> dict[str, str]:
    scenario_bytes = json.dumps(
        scenario_payload,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return {
        "source_tree_sha256": source_tree_sha256(root),
        "policy_sha256": sha256_file(policy_path),
        "scenario_sha256": hashlib.sha256(scenario_bytes).hexdigest(),
        "configuration_sha256": sha256_file(configuration_path),
        "migration_code_sha256": sha256_file(migration_code_path),
        "migration_audit_sha256": sha256_file(migration_audit_path),
        "migrated_checkpoint_file_sha256": sha256_file(migrated_checkpoint_path),
    }


def write_provenance_record(path: Path, record: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
