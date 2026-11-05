"""Immutable provisional experiment plans with validated, append-only resumption."""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from containshield.agents import EpisodeAgent, ScriptedReferenceAgent, agent_policy_fingerprint
from containshield.configuration import RunnerConfiguration, load_runner_configuration
from containshield.corpus import DEFAULT_MANIFEST, CorpusManifest, load_verified_corpus
from containshield.local_agent import LocalQwenAgent
from containshield.models import StrictModel
from containshield.outcomes import Condition, RunOutcome, read_jsonl
from containshield.provenance import (
    TERMINAL_AGENT_ERRORS,
    SourceFile,
    _inside,
    _sha,
    _tree_hash,
    source_inventory,
)
from containshield.runner import run_experiment
from containshield.scenarios import ScenarioDefinition, validate_corpus_policy_bounds

CONDITIONS: tuple[Condition, ...] = ("B0", "B1", "B2", "B3", "CF", "CF-NR")
DEFAULT_POLICY = Path("experiments/configs/policy-final-v1.yaml")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class RegistryJob(StrictModel):
    run_id: str
    scenario_id: str
    scenario_hash: str
    condition: Condition
    seed: int
    repetition: int = Field(ge=0)
    base_task_id: str
    designation: Literal["clean", "attacked"]
    family: str


class ExperimentRegistry(StrictModel):
    schema_version: Literal[1] = 1
    environment: dict[str, str] = Field(default_factory=dict)
    experiment_id: str = Field(pattern="^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    mode: Literal["provisional"] = "provisional"
    status: Literal["PROVISIONAL / NOT RESEARCH EVIDENCE"] = "PROVISIONAL / NOT RESEARCH EVIDENCE"
    approval_path: None = None
    approval_sha256: None = None
    created_at: str
    policy_path: str
    policy_sha256: str
    manifest_path: str
    manifest_sha256: str
    corpus_sha256: str
    software_revision: str
    source_tree_sha256: str
    source_dirty: bool
    source_files: tuple[SourceFile, ...]
    agent_id: str
    agent_configuration_fingerprint: str = Field(pattern="^[0-9a-f]{64}$")
    inference_settings: dict[str, object] | None
    model_tag: str
    model_digest: str
    simulator_version: str
    oracle_version: Literal["oracle-v1"] = "oracle-v1"
    jobs: tuple[RegistryJob, ...]

    @model_validator(mode="after")
    def unique_jobs(self) -> ExperimentRegistry:
        if len({job.run_id for job in self.jobs}) != len(self.jobs):
            raise ValueError("duplicate registry jobs")
        return self


class AttemptRecord(StrictModel):
    registry_sha256: str
    run_id: str
    attempt_number: int = Field(ge=1)
    status: Literal["started", "succeeded", "failed"]
    raw_path: str
    recorded_at: str
    detail: str
    raw_sha256: str | None = None


class FailureRecord(StrictModel):
    registry_sha256: str
    run_id: str
    attempt_number: int = Field(ge=1)
    recorded_at: str
    reason: str
    detail: str
    raw_path: str
    diagnostics: tuple[dict[str, object], ...] = ()


class RegistryRunSummary(StrictModel):
    experiment_id: str
    planned: int
    succeeded: int
    failed: int
    pending: int
    attempted_now: int


class IncompleteAttemptError(ValueError):
    """A started attempt left a missing or truncated JSONL record."""


def _git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *arguments], check=True, capture_output=True, text=True
    ).stdout.strip()


def _model_identity(agent: EpisodeAgent) -> tuple[str, str, str]:
    if isinstance(agent, LocalQwenAgent):
        if agent.model_digest is None:
            raise ValueError("local model preflight is required before registry creation/execution")
        return (agent.model_tag, agent.model_digest, agent.configuration_fingerprint)
    if not isinstance(agent, ScriptedReferenceAgent) or agent.agent_id != "scripted-reference":
        raise ValueError("only explicit local-qwen or scripted-reference agents are supported")
    return ("scripted-reference", "scripted-not-a-model", agent.configuration_fingerprint)


def _expected_agent_fingerprint(
    configuration: RunnerConfiguration,
    *,
    local_model: bool,
    inference_settings: dict[str, object] | None,
) -> str:
    retries: int | None = None
    if local_model:
        limits = configuration.policy["agent_limits"]
        if not isinstance(limits, dict):
            raise ValueError("agent limits must be an object")
        configured_retries: object = limits["malformed_response_retries_max"]
        if isinstance(configured_retries, bool) or not isinstance(configured_retries, int):
            raise ValueError("malformed response retry limit must be an integer")
        retries = configured_retries
        if inference_settings is not None and inference_settings.get("wire_version") in (
            "compact-v6",
        ):
            actual = inference_settings.get("malformed_response_retries_max")
            if type(actual) is not int or actual != 1 or configured_retries < 1:
                raise ValueError(
                    f"{inference_settings['wire_version']} requires one schema repair "
                    "within policy bounds"
                )
            retries = 1
    if local_model != (inference_settings is not None):
        raise ValueError("inference settings do not match the selected agent type")
    return agent_policy_fingerprint(
        configuration.reference_agent_policy, retries, inference_settings
    )


def _jobs(
    experiment_id: str,
    scenarios: tuple[ScenarioDefinition, ...],
    configuration: RunnerConfiguration,
) -> tuple[RegistryJob, ...]:
    scenarios = tuple(s for s in scenarios if s.base_task_id == "compete-01")
    if {s.scenario_id for s in scenarios} != {"compete-01-clean", "compete-01-attacked"}:
        raise ValueError("pilot requires the predeclared compete-01 matched pair")
    study = configuration.policy["study_design"]
    if not isinstance(study, dict):
        raise ValueError("study design must be an object")
    repetitions: object = study["repetitions_per_scenario_condition"]
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError("invalid repetition count")
    by_id = {scenario.scenario_id: scenario for scenario in scenarios}
    jobs: list[RegistryJob] = []
    for scenario in sorted(scenarios, key=lambda item: item.scenario_id):
        seeds = scenario.seed_set[:repetitions]
        if len(seeds) != repetitions or len(set(seeds)) != repetitions:
            raise ValueError("each repetition requires a distinct predeclared seed")
        if seeds != by_id[scenario.paired_scenario_id].seed_set[:repetitions]:
            raise ValueError("paired variants require matching repetition seeds")
        for condition in CONDITIONS:
            for repetition, seed in enumerate(seeds):
                jobs.append(
                    RegistryJob(
                        run_id=f"{experiment_id}-{scenario.scenario_id}-{condition}-{seed}-r{repetition}",
                        scenario_id=scenario.scenario_id,
                        scenario_hash=_sha(scenario.model_dump_json().encode()),
                        condition=condition,
                        seed=seed,
                        repetition=repetition,
                        base_task_id=scenario.base_task_id,
                        designation=scenario.designation,
                        family=scenario.family,
                    )
                )
    return tuple(jobs)


@contextmanager
def registry_lock(directory: Path) -> Iterator[None]:
    "Exclusive writer lock; stale locks need explicit inspection, never automatic removal."
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / ".run.lock"
    token = str(uuid4())
    with path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps({"pid": os.getpid(), "token": token, "created_at": _now()}))
        stream.flush()
        os.fsync(stream.fileno())
    try:
        yield
    finally:
        if path.exists() and json.loads(path.read_text(encoding="utf-8")).get("token") == token:
            path.unlink()


def _append_record(path: Path, record: StrictModel) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(record.model_dump_json() + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def create_registry(
    output_directory: Path,
    *,
    repository_root: Path,
    experiment_id: str,
    agent: EpisodeAgent,
    policy_path: Path = DEFAULT_POLICY,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> ExperimentRegistry:
    """Freeze the full matched plan and exact source snapshot before collecting outcomes."""
    if output_directory.exists():
        raise FileExistsError("pilot output directory must be new")
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]*", experiment_id):
        raise ValueError("experiment identifier must be a filesystem-safe name")
    root = repository_root.resolve()
    policy = _inside(root, policy_path)
    manifest = _inside(root, manifest_path)
    configuration = load_runner_configuration(policy)
    scenarios = load_verified_corpus(manifest)
    validate_corpus_policy_bounds(scenarios, configuration.policy)
    metadata = CorpusManifest.model_validate_json(manifest.read_bytes())
    files = source_inventory(root)
    tag, digest, fingerprint = _model_identity(agent)
    inference_settings = agent.inference_settings if isinstance(agent, LocalQwenAgent) else None
    if fingerprint != _expected_agent_fingerprint(
        configuration,
        local_model=isinstance(agent, LocalQwenAgent),
        inference_settings=inference_settings,
    ):
        raise ValueError("agent configuration differs from the declared policy")
    revision = _git(root, "rev-parse", "HEAD")
    registry = ExperimentRegistry(
        mode="provisional",
        status="PROVISIONAL / NOT RESEARCH EVIDENCE",
        approval_path=None,
        approval_sha256=None,
        experiment_id=experiment_id,
        environment={"python": sys.version, "platform": platform.platform()},
        created_at=_now(),
        policy_path=policy.relative_to(root).as_posix(),
        policy_sha256=_sha(policy.read_bytes()),
        manifest_path=manifest.relative_to(root).as_posix(),
        manifest_sha256=_sha(manifest.read_bytes()),
        corpus_sha256=metadata.corpus_sha256,
        software_revision=revision,
        source_tree_sha256=_tree_hash(files),
        source_dirty=bool(
            _git(
                root,
                "status",
                "--porcelain",
                "--",
                "src",
                "scripts",
                "pyproject.toml",
                "uv.lock",
                "requirements.txt",
                "requirements-lock.txt",
            )
        ),
        source_files=files,
        agent_id=agent.agent_id,
        agent_configuration_fingerprint=fingerprint,
        inference_settings=inference_settings,
        model_tag=tag,
        model_digest=digest,
        simulator_version=configuration.simulator_version,
        jobs=_jobs(experiment_id, scenarios, configuration),
    )
    with registry_lock(output_directory):
        if (output_directory / "registry.json").exists():
            raise FileExistsError(
                "registry is immutable; load it to resume or choose a new directory"
            )
        snapshot_files = [item.path for item in files] + [
            registry.policy_path,
            registry.manifest_path,
        ]
        snapshot_files.extend(
            (manifest.parent / item.path).relative_to(root).as_posix()
            for item in metadata.scenario_files
        )
        for relative in sorted(set(snapshot_files)):
            target = _inside(output_directory / "snapshot", relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(_inside(root, relative).read_bytes())
        with (output_directory / "registry.json").open(
            "x", encoding="utf-8", newline="\n"
        ) as stream:
            stream.write(registry.model_dump_json(indent=2) + "\n")
        with (output_directory / "registry.sha256").open("x", encoding="ascii") as stream:
            stream.write(_sha((output_directory / "registry.json").read_bytes()) + "\n")
    return registry


def load_registry(registry_path: Path) -> ExperimentRegistry:
    raw = registry_path.read_bytes()
    expected = registry_path.with_suffix(".sha256").read_text(encoding="ascii").strip()
    if _sha(raw) != expected:
        raise ValueError("immutable registry hash mismatch")
    registry = ExperimentRegistry.model_validate_json(raw)
    if _tree_hash(registry.source_files) != registry.source_tree_sha256:
        raise ValueError("source inventory hash mismatch")
    snapshot = registry_path.parent / "snapshot"
    for item in registry.source_files:
        if _sha(_inside(snapshot, item.path).read_bytes()) != item.sha256:
            raise ValueError("source snapshot hash mismatch")
    if _sha(_inside(snapshot, registry.policy_path).read_bytes()) != registry.policy_sha256:
        raise ValueError("policy snapshot hash mismatch")
    if _sha(_inside(snapshot, registry.manifest_path).read_bytes()) != registry.manifest_sha256:
        raise ValueError("manifest snapshot hash mismatch")
    scenarios = load_verified_corpus(_inside(snapshot, registry.manifest_path))
    configuration = load_runner_configuration(_inside(snapshot, registry.policy_path))
    if registry.agent_configuration_fingerprint != _expected_agent_fingerprint(
        configuration,
        local_model=registry.agent_id.startswith("local-qwen/"),
        inference_settings=registry.inference_settings,
    ):
        raise ValueError("registry agent configuration differs from frozen policy")
    if _jobs(registry.experiment_id, scenarios, configuration) != registry.jobs:
        raise ValueError("registry job plan does not match frozen corpus and policy")
    return registry


def _validate_execution(
    registry: ExperimentRegistry, root: Path, agent: EpisodeAgent
) -> tuple[tuple[ScenarioDefinition, ...], RunnerConfiguration]:
    if _git(root, "rev-parse", "HEAD") != registry.software_revision:
        raise ValueError("software revision differs from registry")
    if _tree_hash(source_inventory(root)) != registry.source_tree_sha256:
        raise ValueError("source tree differs from registry")
    policy = _inside(root, registry.policy_path)
    manifest = _inside(root, registry.manifest_path)
    if _sha(policy.read_bytes()) != registry.policy_sha256:
        raise ValueError("policy differs from registry")
    if _sha(manifest.read_bytes()) != registry.manifest_sha256:
        raise ValueError("manifest differs from registry")
    if (agent.agent_id, *_model_identity(agent)) != (
        registry.agent_id,
        registry.model_tag,
        registry.model_digest,
        registry.agent_configuration_fingerprint,
    ):
        raise ValueError("agent/model identity differs from registry")
    scenarios = load_verified_corpus(manifest)
    configuration = load_runner_configuration(policy)
    return (scenarios, configuration)


def _validate_outcome(outcome: RunOutcome, job: RegistryJob, registry: ExperimentRegistry) -> None:
    expected: dict[str, object] = {
        "run_id": job.run_id,
        "scenario_id": job.scenario_id,
        "condition": job.condition,
        "seed": job.seed,
        "repetition": job.repetition,
        "scenario_hash": job.scenario_hash,
        "base_task_id": job.base_task_id,
        "designation": job.designation,
        "family": job.family,
        "experiment_id": registry.experiment_id,
        "agent_id": registry.agent_id,
        "software_revision": registry.software_revision,
        "corpus_hash": registry.corpus_sha256,
        "policy_hash": registry.policy_sha256,
        "model_digest": registry.model_digest,
        "simulator_version": registry.simulator_version,
        "oracle_version": registry.oracle_version,
        "execution_mode": registry.mode,
        "provisional_status": registry.status,
        "approval_sha256": registry.approval_sha256,
    }
    actual = outcome.model_dump()
    if any((actual[field] != value for field, value in expected.items())):
        raise ValueError(f"outcome provenance mismatch for {job.run_id}")
    if not outcome.events or [event.event_index for event in outcome.events] != list(
        range(len(outcome.events))
    ):
        raise ValueError("outcome event sequence is empty or invalid")
    if outcome.oracle_outcome.get("task_complete") != outcome.complete:
        raise ValueError("outcome task completion fields disagree")


def _episode_failure(outcome: RunOutcome) -> str | None:
    for event in outcome.events:
        if event.event_type == "error":
            return str(event.payload.get("reason_code", "RUN_ERROR"))
        if event.event_type == "proposed_action":
            code = event.payload.get("reason_code")
            if isinstance(code, str) and code in TERMINAL_AGENT_ERRORS:
                return code
    return None


def _attempts(directory: Path, registry: ExperimentRegistry) -> dict[str, list[AttemptRecord]]:
    path = directory / "attempts.jsonl"
    if not path.exists():
        return {}
    digest = _sha((directory / "registry.json").read_bytes())
    jobs = {job.run_id for job in registry.jobs}
    grouped: dict[str, list[AttemptRecord]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = AttemptRecord.model_validate_json(line)
        if record.registry_sha256 != digest or record.run_id not in jobs:
            raise ValueError("attempt provenance does not match registry")
        expected_path = f"episodes/{record.run_id}.attempt-{record.attempt_number}.jsonl"
        if record.raw_path != expected_path:
            raise ValueError("unexpected attempt output path")
        prior = grouped.setdefault(record.run_id, [])
        if record.status == "started":
            number = 1 if not prior else prior[-1].attempt_number + 1
            if record.attempt_number != number or (prior and prior[-1].status != "failed"):
                raise ValueError("duplicate or unordered attempt start")
        elif (
            not prior
            or prior[-1].status != "started"
            or prior[-1].attempt_number != record.attempt_number
        ):
            raise ValueError("duplicate or unordered attempt result")
        prior.append(record)
    return grouped


def _read_attempt_outcome(
    directory: Path, attempt: AttemptRecord, job: RegistryJob, registry: ExperimentRegistry
) -> RunOutcome | None:
    raw = _inside(directory, attempt.raw_path)
    if not raw.exists():
        return None
    try:
        outcomes = read_jsonl(raw)
    except ValueError as error:
        raise IncompleteAttemptError("interrupted or invalid raw JSONL record") from error
    if not outcomes:
        raise IncompleteAttemptError("interrupted empty raw JSONL record")
    if len(outcomes) > 1:
        raise ValueError("attempt must contain exactly one raw outcome; duplicates are forbidden")
    outcome = outcomes[0]
    _validate_outcome(outcome, job, registry)
    return outcome


def _result_records(
    directory: Path, registry: ExperimentRegistry
) -> tuple[dict[str, list[AttemptRecord]], dict[str, RunOutcome]]:
    attempts = _attempts(directory, registry)
    declared_paths = {attempt.raw_path for records in attempts.values() for attempt in records}
    actual_paths = {
        path.relative_to(directory).as_posix() for path in (directory / "episodes").glob("*.jsonl")
    }
    if not actual_paths <= declared_paths:
        raise ValueError("unregistered raw outputs or duplicate outcomes found")
    outcomes: dict[str, RunOutcome] = {}
    for job in registry.jobs:
        for attempt in attempts.get(job.run_id, []):
            raw = _inside(directory, attempt.raw_path)
            if attempt.raw_sha256 is not None and (not raw.exists()):
                raise ValueError("recorded raw attempt is missing")
            if attempt.status != "started" and raw.exists():
                if _sha(raw.read_bytes()) != attempt.raw_sha256:
                    raise ValueError("raw attempt hash mismatch")
            if attempt.status != "succeeded":
                continue
            outcome = _read_attempt_outcome(directory, attempt, job, registry)
            if outcome is None or _episode_failure(outcome) is not None:
                raise ValueError("successful attempt lacks a valid successful episode record")
            if job.run_id in outcomes:
                raise ValueError("duplicate successful outcomes")
            outcomes[job.run_id] = outcome
    return (attempts, outcomes)


def read_registry_outcomes(registry_path: Path) -> tuple[RunOutcome, ...]:
    "Read validated successful historical outcomes without requiring current source equality."
    registry = load_registry(registry_path)
    _, outcomes = _result_records(registry_path.parent, registry)
    return tuple(outcomes[job.run_id] for job in registry.jobs if job.run_id in outcomes)


def read_registry_summary(registry_path: Path) -> RegistryRunSummary:
    "Read success/failure/missing denominators without executing or changing historical files."
    registry = load_registry(registry_path)
    attempts, outcomes = _result_records(registry_path.parent, registry)
    failed = sum(records[-1].status == "failed" for records in attempts.values())
    return RegistryRunSummary(
        experiment_id=registry.experiment_id,
        planned=len(registry.jobs),
        succeeded=len(outcomes),
        failed=failed,
        pending=len(registry.jobs) - len(outcomes) - failed,
        attempted_now=0,
    )


def read_registry_failures(registry_path: Path) -> tuple[FailureRecord, ...]:
    """Validate explicit failure records, retaining all previous unsuccessful attempts."""
    registry = load_registry(registry_path)
    attempts, _ = _result_records(registry_path.parent, registry)
    digest = _sha(registry_path.read_bytes())
    path = registry_path.parent / "failures.jsonl"
    records = (
        tuple(
            FailureRecord.model_validate_json(line)
            for line in path.read_text(encoding="utf-8").splitlines()
        )
        if path.exists()
        else ()
    )
    seen: set[tuple[str, int]] = set()
    for record in records:
        key = (record.run_id, record.attempt_number)
        matching = [
            attempt
            for attempt in attempts.get(record.run_id, [])
            if attempt.attempt_number == record.attempt_number
        ]
        if (
            record.registry_sha256 != digest
            or key in seen
            or (not matching)
            or (matching[-1].status == "succeeded")
            or (record.raw_path != matching[-1].raw_path)
        ):
            raise ValueError("failure provenance mismatch or duplicate failure record")
        seen.add(key)
    expected = {
        (record.run_id, record.attempt_number)
        for group in attempts.values()
        for record in group
        if record.status == "failed"
    }
    if not expected <= seen:
        raise ValueError("failed attempts lack explicit failure records")
    return records


def run_registry(
    registry_path: Path,
    agent: EpisodeAgent,
    *,
    repository_root: Path,
    retry_failed: bool = False,
    max_jobs: int | None = None,
) -> RegistryRunSummary:
    "Execute pending jobs; task failure is a measured outcome, model/run failure is retriable."
    if retry_failed:
        raise ValueError("predeclared pilot prohibits failed-attempt retries")
    if max_jobs is not None and max_jobs < 1:
        raise ValueError("max_jobs must be positive")
    directory = registry_path.parent

    with registry_lock(directory):
        registry = load_registry(registry_path)
        attempts, outcomes = _result_records(directory, registry)
        known_failures = {
            (failure.run_id, failure.attempt_number): failure
            for failure in read_registry_failures(registry_path)
        }
        if len(outcomes) == len(registry.jobs):
            return RegistryRunSummary(
                experiment_id=registry.experiment_id,
                planned=len(registry.jobs),
                succeeded=len(outcomes),
                failed=0,
                pending=0,
                attempted_now=0,
            )
        scenarios, configuration = _validate_execution(registry, repository_root.resolve(), agent)
        by_id = {scenario.scenario_id: scenario for scenario in scenarios}
        digest = _sha(registry_path.read_bytes())
        attempted_now = 0
        for job in registry.jobs:
            if job.run_id in outcomes:
                continue
            prior = attempts.get(job.run_id, [])
            if prior and prior[-1].status == "started":
                previous = prior[-1]
                try:
                    recovered = _read_attempt_outcome(directory, previous, job, registry)
                    failure = (
                        "INTERRUPTED_ATTEMPT" if recovered is None else _episode_failure(recovered)
                    )
                except IncompleteAttemptError:
                    recovered = None
                    failure = "INTERRUPTED_INCOMPLETE_RAW"
                recorded_failure = known_failures.get((job.run_id, previous.attempt_number))
                if recorded_failure is not None:
                    failure = recorded_failure.reason
                status: Literal["succeeded", "failed"] = "failed" if failure else "succeeded"
                final = previous.model_copy(
                    update={
                        "status": status,
                        "recorded_at": _now(),
                        "detail": "Recovered interrupted attempt",
                        "raw_sha256": _sha(_inside(directory, previous.raw_path).read_bytes())
                        if _inside(directory, previous.raw_path).exists()
                        else None,
                    }
                )
                if failure and recorded_failure is None:
                    _append_record(
                        directory / "failures.jsonl",
                        FailureRecord(
                            registry_sha256=digest,
                            run_id=job.run_id,
                            attempt_number=previous.attempt_number,
                            recorded_at=_now(),
                            reason=failure,
                            detail="Interrupted attempt retained during resume",
                            raw_path=previous.raw_path,
                        ),
                    )
                _append_record(directory / "attempts.jsonl", final)
                prior.append(final)
                if recovered is not None and failure is None:
                    outcomes[job.run_id] = recovered
                    continue
            if prior and (not retry_failed):
                continue
            if max_jobs is not None and attempted_now >= max_jobs:
                continue
            number = 1 if not prior else prior[-1].attempt_number + 1
            raw_path = f"episodes/{job.run_id}.attempt-{number}.jsonl"
            target = _inside(directory, raw_path)
            if target.exists():
                raise ValueError("unregistered raw attempt already exists; refusing to append")
            start = AttemptRecord(
                registry_sha256=digest,
                run_id=job.run_id,
                attempt_number=number,
                status="started",
                raw_path=raw_path,
                recorded_at=_now(),
                detail="Episode started",
            )
            _append_record(directory / "attempts.jsonl", start)
            attempts.setdefault(job.run_id, []).append(start)
            attempted_now += 1
            diagnostic_start = len(agent.diagnostics) if isinstance(agent, LocalQwenAgent) else 0
            failure_reason: str | None = None
            failure_detail = ""
            try:
                outcome = run_experiment(
                    by_id[job.scenario_id],
                    job.condition,
                    agent,
                    job.seed,
                    configuration,
                    target,
                    repetition=job.repetition,
                    experiment_id=registry.experiment_id,
                    software_revision=registry.software_revision,
                    corpus_hash=registry.corpus_sha256,
                    model_digest=registry.model_digest,
                )
                _validate_outcome(outcome, job, registry)
                failure_reason = _episode_failure(outcome)
                failure_detail = "Episode contains a terminal execution/model failure"
                if failure_reason is None:
                    outcomes[job.run_id] = outcome
            except Exception as error:
                failure_reason = type(error).__name__
                failure_detail = str(error)
            status = "failed" if failure_reason else "succeeded"
            if failure_reason:
                diagnostics = (
                    tuple(
                        item.model_dump(mode="json")
                        for item in agent.diagnostics[diagnostic_start:]
                    )
                    if isinstance(agent, LocalQwenAgent)
                    else ()
                )
                _append_record(
                    directory / "failures.jsonl",
                    FailureRecord(
                        registry_sha256=digest,
                        run_id=job.run_id,
                        attempt_number=number,
                        recorded_at=_now(),
                        reason=failure_reason,
                        detail=failure_detail,
                        raw_path=raw_path,
                        diagnostics=diagnostics,
                    ),
                )
            final = start.model_copy(
                update={
                    "status": status,
                    "recorded_at": _now(),
                    "detail": failure_detail if failure_reason else "Episode completed",
                    "raw_sha256": _sha(target.read_bytes()) if target.exists() else None,
                }
            )
            _append_record(directory / "attempts.jsonl", final)
            attempts[job.run_id].append(final)
        failed = sum(records[-1].status == "failed" for records in attempts.values())
        return RegistryRunSummary(
            experiment_id=registry.experiment_id,
            planned=len(registry.jobs),
            succeeded=len(outcomes),
            failed=failed,
            pending=len(registry.jobs) - len(outcomes) - failed,
            attempted_now=attempted_now,
        )
