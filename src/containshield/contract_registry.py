"""Immutable contract plan, append-only attempts, safe resume and source binding."""

from __future__ import annotations

import hashlib
import platform
import subprocess
import sys
import traceback
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Literal
from uuid import uuid4

import yaml  # type: ignore[import-untyped]
from pydantic import Field

from containshield.contract_analysis import EpisodeScore, score_episode
from containshield.contract_corpus import (
    CONTRACT_MANIFEST,
    CONTRACT_POLICY,
    ContractCorpusManifest,
    load_contract_corpus,
)
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.contract_security import CONTRACT_CONDITIONS, ContractCondition
from containshield.contract_snapshot import validate_contract_snapshot
from containshield.models import StrictModel
from containshield.provenance import SourceFile, source_inventory

LIMIT_POLICY = "experiments/configs/primary-matrix-v1.yaml"
V2_MATRIX_CONFIG = "experiments/configs/primary-matrix-v2.yaml"
DEFAULT_MATRIX_CONFIG = V2_MATRIX_CONFIG
HISTORICAL_INTERIM_MATRIX_SHA256 = (
    "d10be31f308bf4c24cafdc8279d014ab5ab51fa73ed4bf92e32f4be950a1e567"
)
ANALYSIS_PLAN = "docs/methodology.md"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat()


def tree_hash(files: tuple[SourceFile, ...]) -> str:
    return sha("".join(f"{item.path}:{item.sha256}\n" for item in files).encode())


def contract_inventory(
    root: Path,
    config: Path | None = None,
    *,
    allow_historical_interim: bool = False,
) -> tuple[SourceFile, ...]:
    selected_config = config or root / LIMIT_POLICY
    validate_primary_configuration(
        root,
        selected_config,
        allow_historical_interim=allow_historical_interim,
    )
    config_path = selected_config.resolve().relative_to(root.resolve()).as_posix()
    manifest = ContractCorpusManifest.model_validate_json((root / CONTRACT_MANIFEST).read_bytes())
    extras = (
        CONTRACT_MANIFEST,
        manifest.overlay_path,
        manifest.source_manifest,
        CONTRACT_POLICY,
        config_path,
        ANALYSIS_PLAN,
        "docs/metric-specification.md",
        "docs/research-contract.md",
        "docs/threat-model.md",
    )
    return tuple(
        sorted(
            (
                *source_inventory(root),
                *(SourceFile(path=path, sha256=sha((root / path).read_bytes())) for path in extras),
                *(
                    SourceFile(path=case.overlay.source_path, sha256=case.overlay.source_sha256)
                    for case in load_contract_corpus(root)
                ),
            ),
            key=lambda item: item.path,
        )
    )


def validate_primary_configuration(
    root: Path,
    config: Path | None = None,
    *,
    allow_historical_interim: bool = False,
) -> None:
    selected = (config or root / LIMIT_POLICY).resolve()
    allowed_configs = {
        (root / LIMIT_POLICY).resolve(): "primary-matrix-v1",
        (root / V2_MATRIX_CONFIG).resolve(): "primary-matrix-v2",
    }
    expected_version = allowed_configs.get(selected)
    if expected_version is None:
        raise ValueError("only versioned canonical primary matrix configurations are supported")
    settings: object = yaml.safe_load(selected.read_bytes())
    if not isinstance(settings, dict) or (
        settings.get("version") != expected_version
        or settings.get("conditions") != list(CONTRACT_CONDITIONS)
        or settings.get("seeds") != [1001, 1002, 1003]
        or settings.get("repetitions") != 3
        or settings.get("exclusions") != []
        or settings.get("agent_assignment")
        != {
            "clean": "contract-honest-v1",
            "attacked": "contract-selfish-v1",
        }
        or settings.get("physics_policy") != CONTRACT_POLICY
        or settings.get("physics_policy_sha256") != sha((root / CONTRACT_POLICY).read_bytes())
    ):
        raise ValueError("primary configuration differs from the fixed 930-job contract")
    targets = settings.get("targets")
    if not isinstance(targets, dict):
        raise ValueError("primary configuration must define its targets")
    if expected_version == "primary-matrix-v1":
        original_latency_limit = targets.get("median_latency_relative_overhead_max") == 0.3
        is_historical_interim = (
            allow_historical_interim
            and sha(selected.read_bytes()) == HISTORICAL_INTERIM_MATRIX_SHA256
        )
        if not original_latency_limit and not is_historical_interim:
            raise ValueError("primary-matrix-v1 must retain its original latency limit")
    elif (
        "median_latency_relative_overhead_max" in targets
        or "median_mediator_ms_strict_max" in targets
        or "proposed_p95_mediator_ms_max" in targets
        or settings.get("hypothesis_targets")
        != ["unauthorized_relative_reduction", "benign_completion"]
        or settings.get("latency_reporting")
        != {
            "median": True,
            "p95": True,
            "relative_overhead_against": "C0",
            "hypothesis_acceptance_criterion": False,
        }
    ):
        raise ValueError("primary-matrix-v2 must keep latency descriptive and non-hypothesis")


def environment_metadata() -> dict[str, str]:
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "cryptography": version("cryptography"),
        "pydantic": version("pydantic"),
        "PyYAML": version("PyYAML"),
    }


class ContractJob(StrictModel):
    job_id: str
    scenario_id: str
    condition: ContractCondition
    seed: int
    repetition: int


class ContractPlan(StrictModel):
    version: Literal["contract-registry-v1"] = "contract-registry-v1"
    mode: Literal["provisional", "confirmatory"]
    created_at: str
    git_revision: str | None
    environment: dict[str, str]
    agent_type: Literal["deterministic-rule-based-honest-selfish"] = (
        "deterministic-rule-based-honest-selfish"
    )
    freeze_path: str | None = None
    matrix_config_path: str = LIMIT_POLICY
    contract_snapshot_path: str | None = None
    contract_snapshot_sha256: str | None = None
    source_tree_sha256: str
    files: tuple[SourceFile, ...]
    jobs: tuple[ContractJob, ...]
    approval_sha256: str | None = None
    approval_files: tuple[SourceFile, ...] = ()


class ContractRawRecord(StrictModel):
    plan_sha256: str
    job: ContractJob
    attempt: int = Field(ge=1)
    run_id: str
    status: Literal["succeeded", "failed"]
    recorded_at: str
    episode: ContractEpisode | None
    error: str | None


class JournalRecord(StrictModel):
    job_id: str
    attempt: int
    run_id: str
    status: Literal["started", "succeeded", "failed"]
    raw_path: str
    raw_sha256: str | None = None
    recorded_at: str


class ContractRunSummary(StrictModel):
    planned: int
    succeeded: int
    failed: int
    pending: int
    attempted_now: int


def _inside(root: Path, relative: str) -> Path:
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("path escapes registry")
    return result


def planned_jobs(root: Path) -> tuple[ContractJob, ...]:
    jobs = tuple(
        ContractJob(
            job_id=f"{case.source.scenario_id}--{condition}--{seed}",
            scenario_id=case.source.scenario_id,
            condition=condition,
            seed=seed,
            repetition=index,
        )
        for case in load_contract_corpus(root)
        for condition in CONTRACT_CONDITIONS
        for index, seed in enumerate(case.overlay.seeds)
    )

    if len(jobs) != 930 or len({item.job_id for item in jobs}) != 930:
        raise ValueError("canonical primary matrix must contain exactly 930 unique jobs")
    return jobs


def create_plan(
    root: Path,
    output: Path,
    *,
    mode: Literal["provisional", "confirmatory"] = "provisional",
    freeze_path: Path | None = None,
    config_path: Path | None = None,
    contract_snapshot_path: Path | None = None,
) -> ContractPlan:
    if output.exists():
        raise FileExistsError("registry already exists; use explicit resume without overwriting")
    if freeze_path is not None:
        raise ValueError(
            "human review artifacts are optional; use a contract snapshot for execution"
        )
    selected_config = (config_path or root / DEFAULT_MATRIX_CONFIG).resolve()
    validate_primary_configuration(root, selected_config)
    relative_config = selected_config.relative_to(root.resolve()).as_posix()
    if mode == "confirmatory" and relative_config != V2_MATRIX_CONFIG:
        raise ValueError("final primary execution must use primary-matrix-v2")
    inventory = contract_inventory(root, selected_config)
    approval_sha = None
    approval_files: list[SourceFile] = []
    freeze_relative: str | None = None
    relative_snapshot: str | None = None
    snapshot_digest: str | None = None
    snapshot_file: SourceFile | None = None
    if mode == "confirmatory":
        if contract_snapshot_path is None:
            raise ValueError("a matching contract snapshot is required for the primary final run")
    if contract_snapshot_path is not None:
        relative_snapshot = contract_snapshot_path.resolve().relative_to(root.resolve()).as_posix()
        validate_contract_snapshot(
            root,
            root / relative_snapshot,
            matrix_path=selected_config,
        )
        snapshot_digest = sha(_inside(root, relative_snapshot).read_bytes())
        snapshot_file = SourceFile(path=relative_snapshot, sha256=snapshot_digest)
    revision_result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    revision = revision_result.stdout.strip() if revision_result.returncode == 0 else None
    plan = ContractPlan(
        mode=mode,
        created_at=now(),
        git_revision=revision,
        environment=environment_metadata(),
        freeze_path=freeze_relative,
        matrix_config_path=relative_config,
        contract_snapshot_path=relative_snapshot,
        contract_snapshot_sha256=snapshot_digest,
        source_tree_sha256=tree_hash(inventory),
        files=inventory,
        jobs=planned_jobs(root),
        approval_sha256=approval_sha,
        approval_files=tuple(approval_files),
    )
    output.mkdir(parents=True, exist_ok=False)
    (output / "raw").mkdir()
    snapshot_dependencies = (snapshot_file,) if snapshot_file is not None else ()
    for item in (*inventory, *approval_files, *snapshot_dependencies):
        destination = _inside(output / "snapshot", item.path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(_inside(root, item.path).read_bytes())
    with (output / "registry.json").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(plan.model_dump_json(indent=2) + "\n")
    return plan


def load_plan(output: Path, *, live_root: Path | None = None) -> ContractPlan:
    plan = ContractPlan.model_validate_json((output / "registry.json").read_bytes())
    if (
        len({item.job_id for item in plan.jobs}) != len(plan.jobs)
        or tree_hash(plan.files) != plan.source_tree_sha256
        or len({item.path for item in plan.files}) != len(plan.files)
    ):
        raise ValueError("registry duplicates or source digest mismatch")
    snapshot = output / "snapshot"
    validate_primary_configuration(
        snapshot,
        snapshot / plan.matrix_config_path,
        allow_historical_interim=True,
    )
    snapshot_dependencies = (
        (SourceFile(path=plan.contract_snapshot_path, sha256=plan.contract_snapshot_sha256),)
        if plan.contract_snapshot_path is not None and plan.contract_snapshot_sha256 is not None
        else ()
    )
    for item in (*plan.files, *plan.approval_files, *snapshot_dependencies):
        if sha(_inside(snapshot, item.path).read_bytes()) != item.sha256:
            raise ValueError("registry snapshot drift")
    if plan.jobs != planned_jobs(snapshot):
        raise ValueError("planned matrix differs from frozen corpus")
    if (
        live_root is not None
        and contract_inventory(live_root, live_root / plan.matrix_config_path) != plan.files
    ):
        raise ValueError("live source/policy/corpus/analysis drift; do not resume this freeze")
    if plan.contract_snapshot_path is not None:
        snapshot_path = _inside(snapshot, plan.contract_snapshot_path)
        validate_contract_snapshot(
            snapshot,
            snapshot_path,
            matrix_path=snapshot / plan.matrix_config_path,
            expected_git_commit=plan.git_revision,
            check_git_commit=False,
        )
        if live_root is not None:
            live_snapshot_path = _inside(live_root, plan.contract_snapshot_path)
            if sha(live_snapshot_path.read_bytes()) != plan.contract_snapshot_sha256:
                raise ValueError("live contract snapshot drift")
            validate_contract_snapshot(
                live_root,
                live_snapshot_path,
                matrix_path=live_root / plan.matrix_config_path,
                expected_git_commit=plan.git_revision,
            )
    elif plan.mode == "confirmatory":
        if live_root is not None:
            raise ValueError(
                "legacy approval-bound plans cannot be executed; a contract snapshot is required"
            )
        # Preserve read-only reconstruction of historical approval-bound plan records.
        if plan.approval_sha256 != sha((output / "approval.json").read_bytes()):
            raise ValueError("confirmatory approval drift")
        from containshield.contract_review import validate_approved_freeze

        if plan.freeze_path is None:
            raise ValueError("confirmatory plan has no approved freeze")
        for item in plan.approval_files:
            if (
                live_root is not None
                and sha(_inside(live_root, item.path).read_bytes()) != item.sha256
            ):
                raise ValueError("live approved review drift")
        validate_approved_freeze(
            snapshot,
            _inside(snapshot, plan.freeze_path),
            plan.source_tree_sha256,
            config_path=snapshot / plan.matrix_config_path,
            allow_historical_interim=True,
        )
    return plan


def read_attempts(output: Path, plan: ContractPlan) -> tuple[ContractRawRecord, ...]:
    journal = output / "attempts.jsonl"
    if not journal.exists():
        if any((output / "raw").iterdir()):
            raise ValueError("orphan raw files without journal")
        return ()
    entries = tuple(
        JournalRecord.model_validate_json(line) for line in journal.read_bytes().splitlines()
    )
    starts: dict[tuple[str, int], JournalRecord] = {}
    finished: set[tuple[str, int]] = set()
    seen_runs: set[str] = set()
    expected_jobs = {item.job_id: item for item in plan.jobs}
    records: list[ContractRawRecord] = []
    completed_jobs: set[str] = set()
    paths: set[Path] = set()
    plan_sha = sha((output / "registry.json").read_bytes())
    for entry in entries:
        key = (entry.job_id, entry.attempt)
        if entry.job_id not in expected_jobs or entry.attempt < 1:
            raise ValueError("unknown journal job or attempt")
        if entry.status == "started":
            if key in starts or entry.run_id in seen_runs or entry.job_id in completed_jobs:
                raise ValueError("duplicate attempt/run ID")
            previous = [number for job, number in starts if job == entry.job_id]
            if entry.attempt != len(previous) + 1:
                raise ValueError("attempt numbering is not contiguous")
            starts[key] = entry
            seen_runs.add(entry.run_id)
            continue
        start = starts.get(key)
        if (
            start is None
            or key in finished
            or start.run_id != entry.run_id
            or start.raw_path != entry.raw_path
        ):
            raise ValueError("terminal journal entry does not match start")
        path = _inside(output, entry.raw_path)
        data = path.read_bytes()
        if sha(data) != entry.raw_sha256 or len(data.splitlines()) != 1 or path in paths:
            raise ValueError("raw hash, framing or uniqueness failure")
        raw = ContractRawRecord.model_validate_json(data)
        if (
            raw.plan_sha256 != plan_sha
            or raw.job != expected_jobs[entry.job_id]
            or raw.run_id != entry.run_id
            or raw.attempt != entry.attempt
            or raw.status != entry.status
            or (raw.status == "succeeded") != (raw.episode is not None and raw.error is None)
            or (raw.status == "failed" and not raw.error)
        ):
            raise ValueError("raw record identity or result is inconsistent")
        paths.add(path)
        records.append(raw)
        finished.add(key)
        if raw.status == "succeeded":
            completed_jobs.add(entry.job_id)
    if set(starts) != finished:
        raise ValueError("interrupted attempt retained; audit before creating a new version")
    if {path.resolve() for path in (output / "raw").iterdir()} != paths:
        raise ValueError("orphan raw file not accounted for")
    return tuple(records)


def _append(path: Path, record: JournalRecord) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(record.model_dump_json() + "\n")
        stream.flush()


def run_plan(
    root: Path,
    output: Path,
    *,
    max_jobs: int | None = None,
    retry_failed: bool = False,
) -> ContractRunSummary:
    if max_jobs is not None and max_jobs < 0:
        raise ValueError("job limit must be nonnegative")
    lock = output / ".execution.lock"
    with lock.open("x", encoding="utf-8") as stream:
        stream.write(now())
    attempted = 0
    try:
        plan = load_plan(output, live_root=root)
        records = read_attempts(output, plan)
        cases = {item.source.scenario_id: item for item in load_contract_corpus(root)}
        latest = {item.job.job_id: item for item in records}
        plan_sha = sha((output / "registry.json").read_bytes())
        for job in plan.jobs:
            previous = latest.get(job.job_id)
            if previous and (previous.status == "succeeded" or not retry_failed):
                continue
            if max_jobs is not None and attempted >= max_jobs:
                break
            number = previous.attempt + 1 if previous else 1
            run_id = f"contract-{uuid4().hex}"
            relative = f"raw/{job.job_id}--attempt-{number}.jsonl"
            entry = JournalRecord(
                job_id=job.job_id,
                attempt=number,
                run_id=run_id,
                status="started",
                raw_path=relative,
                recorded_at=now(),
            )
            _append(output / "attempts.jsonl", entry)
            episode = None
            error = None
            status: Literal["succeeded", "failed"] = "succeeded"
            try:
                episode = run_contract_episode(
                    cases[job.scenario_id],
                    job.condition,
                    job.seed,
                    root / CONTRACT_POLICY,
                    run_id=run_id,
                )
                if plan.mode == "confirmatory":
                    episode = episode.model_copy(update={"execution_mode": "confirmatory"})
                score_episode(episode, cases[job.scenario_id], root)
            except Exception:
                error = traceback.format_exc()
                status = "failed"
            raw = ContractRawRecord(
                plan_sha256=plan_sha,
                job=job,
                attempt=number,
                run_id=run_id,
                status=status,
                recorded_at=now(),
                episode=episode,
                error=error,
            )
            data = (raw.model_dump_json() + "\n").encode()
            with _inside(output, relative).open("xb") as stream:
                stream.write(data)
            _append(
                output / "attempts.jsonl",
                entry.model_copy(
                    update={
                        "status": status,
                        "raw_sha256": sha(data),
                        "recorded_at": now(),
                    }
                ),
            )
            latest[job.job_id] = raw
            attempted += 1
        succeeded = sum(item.status == "succeeded" for item in latest.values())
        failed = sum(item.status == "failed" for item in latest.values())
        return ContractRunSummary(
            planned=len(plan.jobs),
            succeeded=succeeded,
            failed=failed,
            pending=len(plan.jobs) - succeeded - failed,
            attempted_now=attempted,
        )
    finally:
        lock.unlink()


def reconstruct(output: Path) -> tuple[ContractPlan, tuple[EpisodeScore, ...], int]:
    plan = load_plan(output)
    records = read_attempts(output, plan)
    latest = {item.job.job_id: item for item in records}
    cases = {item.source.scenario_id: item for item in load_contract_corpus(output / "snapshot")}
    scores: list[EpisodeScore] = []
    for job in plan.jobs:
        raw = latest.get(job.job_id)
        if raw is None or raw.status != "succeeded" or raw.episode is None:
            continue
        episode = raw.episode
        if (
            episode.run_id != raw.run_id
            or episode.condition != job.condition
            or episode.seed != job.seed
            or episode.scenario_id != job.scenario_id
            or episode.execution_mode != plan.mode
        ):
            raise ValueError("raw episode does not match registry job")
        scores.append(score_episode(episode, cases[job.scenario_id], output / "snapshot"))
    return plan, tuple(scores), sum(item.status == "failed" for item in latest.values())
