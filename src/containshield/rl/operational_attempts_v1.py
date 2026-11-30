"""Exclusive attempt storage for the operational-incentive study.

Callers own the study lifecycle and must verify protected inputs before and
after execution. Incomplete attempts are never labelled completed by this API.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

Status = Literal["PLANNED", "RUNNING", "COMPLETED", "FAILED", "INTERRUPTED", "GATE_BLOCKED"]
_STATUSES = frozenset({"PLANNED", "RUNNING", "COMPLETED", "FAILED", "INTERRUPTED", "GATE_BLOCKED"})


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_baseline(repository: Path, manifest: Path) -> None:
    """Fail closed if any recorded protected file is missing or altered."""
    data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    for record in data["files"]:
        path = (repository / record["path"]).resolve()
        if not path.is_relative_to(repository.resolve()):
            raise ValueError("baseline path escapes repository")
        if not path.is_file() or _digest(path.read_bytes()) != record["sha256"]:
            raise ValueError(f"protected file changed or missing: {record['path']}")


@dataclass(frozen=True, slots=True)
class Attempt:
    root: Path
    attempt_id: str
    repository: Path
    baseline: Path

    @property
    def path(self) -> Path:
        return self.root / "attempts" / self.attempt_id

    def write_new(self, relative: str, content: bytes) -> None:
        target = self.path / relative
        if not target.resolve().is_relative_to(self.path.resolve()):
            raise ValueError("artifact path escapes attempt")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(content)

    def log_status(self, status: Status, detail: str) -> None:
        if status not in _STATUSES:
            raise ValueError("unknown status")
        entry = {"timestamp_utc": datetime.now(UTC).isoformat(), "attempt_id": self.attempt_id,
                 "status": status, "detail": detail}
        with (self.root / "attempt-log.jsonl").open("a", encoding="utf-8", newline="") as stream:
            stream.write(json.dumps(entry, sort_keys=True) + "\n")
        with (self.root / "trial-ledger.csv").open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerow([entry["timestamp_utc"], self.attempt_id, status, detail])

    def finalize(
        self, status: Literal["FAILED", "INTERRUPTED", "GATE_BLOCKED"], detail: str
    ) -> None:
        """Record failure and artifact hashes even when baseline verification fails."""
        error = ""
        try:
            verify_baseline(self.repository, self.baseline)
        except (OSError, ValueError) as exc:
            error = f"; baseline verification failed: {exc}"
        files = {
            p.relative_to(self.path).as_posix(): _digest(p.read_bytes())
            for p in sorted(self.path.rglob("*")) if p.is_file()
        }
        self.write_new("artifact-manifest.json", (json.dumps(files, indent=2) + "\n").encode())
        self.log_status(status, detail + error)
        if error:
            raise ValueError(error)


def create_attempt(
    *, root: Path, repository: Path, baseline: Path, trial_id: str,
    config: dict[str, object], timestamp: datetime | None = None,
) -> Attempt:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", trial_id):
        raise ValueError("invalid trial ID")
    verify_baseline(repository, baseline)
    payload = (json.dumps(config, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()
    now = timestamp or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    attempt_id = f"{trial_id}__{stamp}__{_digest(payload)[:8]}"
    path = root / "attempts" / attempt_id
    path.mkdir(parents=True, exist_ok=False)
    attempt = Attempt(root, attempt_id, repository, baseline)
    attempt.write_new("resolved-config.json", payload)
    attempt.log_status("PLANNED", "attempt created")
    return attempt
