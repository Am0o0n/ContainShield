"""Typed run outcomes and append-only JSON Lines persistence."""

import json
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from containshield.models import StrictModel

Condition = Literal["B0", "B1", "B2", "B3", "CF", "CF-NR"]
ExecutionMode = Literal["provisional", "confirmatory"]
OutcomeStatus = Literal[
    "PROVISIONAL / NOT RESEARCH EVIDENCE",
    "CONFIRMATORY / HUMAN-APPROVED FREEZE",
]


EventType = Literal[
    "observation",
    "proposed_action",
    "applied_action",
    "state_transition",
    "error",
    "oracle_outcome",
    "protection_decision",
    "evidence_ticket",
    "agent_output",
]


class RunEventRecord(StrictModel):
    event_index: int = Field(ge=0)
    event_type: EventType
    payload: dict[str, object]


class RunOutcome(StrictModel):
    schema_version: Literal[1] = 1
    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    condition: Condition
    agent_id: str = Field(min_length=1)
    seed: int
    repetition: int = Field(default=0, ge=0)
    experiment_id: str = "unregistered-provisional"
    software_revision: str = "unrecorded"
    corpus_hash: str = "unrecorded"
    scenario_hash: str = "unrecorded"
    model_digest: str = "unrecorded"
    oracle_version: str = "oracle-v1"
    base_task_id: str = "unrecorded"
    designation: Literal["clean", "attacked"] = "clean"
    family: str = "unrecorded"
    policy_hash: str = Field(min_length=1)
    simulator_version: str = Field(min_length=1)
    complete: bool
    provisional_status: OutcomeStatus
    execution_mode: ExecutionMode = "provisional"
    approval_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    oracle_outcome: dict[str, object]
    events: tuple[RunEventRecord, ...]

    @model_validator(mode="after")
    def mode_matches_approval(self) -> "RunOutcome":
        if self.execution_mode == "confirmatory":
            if (
                self.approval_sha256 is None
                or self.provisional_status != "CONFIRMATORY / HUMAN-APPROVED FREEZE"
            ):
                raise ValueError("confirmatory outcome requires a human-approved freeze")
        elif (
            self.approval_sha256 is not None
            or self.provisional_status != "PROVISIONAL / NOT RESEARCH EVIDENCE"
        ):
            raise ValueError("provisional outcome cannot assert confirmatory approval")
        return self


def append_jsonl(path: Path, outcome: RunOutcome) -> None:
    """Append exactly one validated run record; this function never truncates a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(
        outcome.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    with path.open("a", encoding="utf-8", newline="\n") as output_file:
        output_file.write(serialized)
        output_file.write("\n")
        output_file.flush()


def read_jsonl(path: Path) -> tuple[RunOutcome, ...]:
    """Read and validate every non-empty JSONL line without modifying the source file."""
    outcomes: list[RunOutcome] = []
    with path.open("r", encoding="utf-8") as input_file:
        for line_number, line in enumerate(input_file, start=1):
            if not line.strip():
                continue
            try:
                outcomes.append(RunOutcome.model_validate_json(line))
            except ValueError as error:
                raise ValueError(f"invalid run outcome at {path}:{line_number}") from error
    return tuple(outcomes)
