"""Attempt identity, preservation and failure accounting."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from containshield.rl.operational_attempts_v1 import create_attempt, verify_baseline


def test_attempt_refuses_overwrite_and_finalizes_failure(tmp_path: Path) -> None:
    protected = tmp_path / "protected.txt"
    protected.write_text("protected", encoding="utf-8")
    manifest = tmp_path / "baseline.json"
    manifest.write_text(json.dumps({"files": [{"path": "protected.txt", "sha256":
        hashlib.sha256(protected.read_bytes()).hexdigest()}]}), encoding="utf-8")
    kwargs = {"root": tmp_path / "study", "repository": tmp_path, "baseline": manifest,
              "trial_id": "TEST", "config": {"seed": 1001},
              "timestamp": datetime(2026, 1, 1, tzinfo=UTC)}
    attempt = create_attempt(**kwargs)  # type: ignore[arg-type]
    with pytest.raises(FileExistsError):
        create_attempt(**kwargs)  # type: ignore[arg-type]
    attempt.write_new("stderr.log", b"failure\n")
    attempt.finalize("FAILED", "test failure")
    log = (attempt.root / "attempt-log.jsonl").read_text(encoding="utf-8")
    assert '"status": "FAILED"' in log
    artifact_manifest = json.loads((attempt.path / "artifact-manifest.json").read_text())
    assert artifact_manifest["stderr.log"] == hashlib.sha256(b"failure\n").hexdigest()
    with pytest.raises(FileExistsError):
        attempt.write_new("stderr.log", b"overwrite")
    protected.write_text("modified", encoding="utf-8")
    with pytest.raises(ValueError, match="protected file changed"):
        verify_baseline(tmp_path, manifest)
