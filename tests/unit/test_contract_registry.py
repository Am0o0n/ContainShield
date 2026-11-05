"""Bounded temporary registries preserve raw attempts and reject drift/tampering."""

import shutil
import subprocess
from pathlib import Path

import pytest

import containshield.contract_registry as registry
from containshield.contract_runner import run_contract_episode

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Copy only freeze inputs; never create a test registry beside retained evidence."""
    copied = tmp_path / "source"
    for item in registry.contract_inventory(ROOT, ROOT / registry.DEFAULT_MATRIX_CONFIG):
        destination = copied / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, destination)

    def test_git_revision(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git", "rev-parse", "HEAD"], 0, "0" * 40 + "\n", "")

    monkeypatch.setattr(registry.subprocess, "run", test_git_revision)
    return copied


def raw_bytes(output: Path) -> dict[str, bytes]:
    files = tuple((output / "raw").glob("*.jsonl"))
    return {path.name: path.read_bytes() for path in files}


def test_plan_binds_exact_930_jobs_and_refuses_output_overwrite(
    project: Path, tmp_path: Path
) -> None:
    output = tmp_path / "registry"
    plan = registry.create_plan(project, output)
    assert len(plan.jobs) == 930
    assert len({item.job_id for item in plan.jobs}) == 930
    assert {item.condition for item in plan.jobs} == {"C0", "C1", "C2", "C3", "CF-NSE"}
    assert {item.seed for item in plan.jobs} == {1001, 1002, 1003}
    assert plan.mode == "provisional" and plan.approval_sha256 is None
    before = (output / "registry.json").read_bytes()
    with pytest.raises(FileExistsError, match="already exists"):
        registry.create_plan(project, output)
    assert (output / "registry.json").read_bytes() == before
    assert registry.load_plan(output, live_root=project) == plan


def test_v2_matrix_is_separately_bound_and_v1_bytes_are_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = ROOT / registry.V2_MATRIX_CONFIG
    inventory = registry.contract_inventory(ROOT, config)
    project = tmp_path / "source-v2"
    for item in inventory:
        destination = project / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, destination)

    def test_git_revision(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git", "rev-parse", "HEAD"], 0, "0" * 40 + "\n", "")

    monkeypatch.setattr(registry.subprocess, "run", test_git_revision)
    output = tmp_path / "registry-v2"
    plan = registry.create_plan(
        project,
        output,
        config_path=project / registry.V2_MATRIX_CONFIG,
    )
    assert plan.matrix_config_path == registry.V2_MATRIX_CONFIG
    assert registry.load_plan(output, live_root=project) == plan
    assert registry.sha((ROOT / "experiments/configs/primary-matrix-v1.yaml").read_bytes()) == (
        "d51c10cd8f151dfa751e51f4438071a3a6bb74998f0d84f3145df5354c2802f9"
    )


@pytest.mark.parametrize(
    "path",
    [
        "src/containshield/contract_security.py",
        "experiments/configs/primary-matrix-v2.yaml",
        "docs/methodology.md",
        "scenarios/final-v1/overlays.json",
    ],
)
def test_resume_rejects_source_policy_analysis_and_corpus_drift(
    project: Path,
    tmp_path: Path,
    path: str,
) -> None:
    output = tmp_path / "registry"
    registry.create_plan(project, output)
    changed = project / path
    changed.write_bytes(changed.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="drift|hash mismatch"):
        registry.run_plan(project, output, max_jobs=1)
    assert raw_bytes(output) == {}


def test_snapshot_tampering_is_rejected_even_without_live_root(
    project: Path, tmp_path: Path
) -> None:
    output = tmp_path / "registry"
    registry.create_plan(project, output)
    source = output / "snapshot/src/containshield/contract_security.py"
    source.write_bytes(source.read_bytes() + b"\n# corrupted snapshot\n")
    with pytest.raises(ValueError, match="snapshot drift"):
        registry.load_plan(output)


def test_bounded_resume_preserves_completed_outputs_and_uses_fresh_resets(
    project: Path,
    tmp_path: Path,
) -> None:
    output = tmp_path / "registry"
    plan = registry.create_plan(project, output)
    first = registry.run_plan(project, output, max_jobs=1)
    assert (first.planned, first.succeeded, first.failed, first.pending, first.attempted_now) == (
        930,
        1,
        0,
        929,
        1,
    )
    original = raw_bytes(output)
    journal = (output / "attempts.jsonl").read_bytes()
    zero = registry.run_plan(project, output, max_jobs=0)
    assert zero.attempted_now == 0
    assert raw_bytes(output) == original
    assert (output / "attempts.jsonl").read_bytes() == journal
    second = registry.run_plan(project, output, max_jobs=1)
    assert second.attempted_now == 1 and second.succeeded == 2 and second.pending == 928
    after = raw_bytes(output)
    assert all(after[name] == content for name, content in original.items())
    attempts = registry.read_attempts(output, plan)
    assert len(attempts) == 2
    assert attempts[0].job.job_id != attempts[1].job.job_id
    assert attempts[0].run_id != attempts[1].run_id
    for raw in attempts:
        assert raw.episode is not None
        reset = raw.episode.reset
        assert reset.run_id == raw.run_id
        assert reset.simulator_state == raw.episode.initial_state
        assert reset.simulator_state.step == 0 and not reset.active_action
        assert reset.consumed_sequences == () and reset.sequence == 0
        assert reset.harm_ledger_a == reset.harm_ledger_b == reset.agent_decision_count == 0
        assert reset.seed == raw.job.seed
    restored_plan, scores, failed = registry.reconstruct(output)
    assert restored_plan == plan and len(scores) == 2 and failed == 0


def test_failed_attempt_is_retained_and_retry_has_new_run_identity(
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = tmp_path / "registry"
    plan = registry.create_plan(project, output)

    def fail_once(*args: object, **kwargs: object) -> None:
        raise RuntimeError("intentional unit-test infrastructure failure")

    monkeypatch.setattr(registry, "run_contract_episode", fail_once)
    failed = registry.run_plan(project, output, max_jobs=1)
    assert failed.failed == 1 and failed.succeeded == 0
    before = raw_bytes(output)
    failure = registry.read_attempts(output, plan)[0]
    assert failure.status == "failed" and failure.error is not None
    assert "intentional unit-test infrastructure failure" in failure.error
    monkeypatch.setattr(registry, "run_contract_episode", run_contract_episode)
    retried = registry.run_plan(project, output, max_jobs=1, retry_failed=True)
    assert retried.succeeded == 1 and retried.failed == 0 and retried.attempted_now == 1
    records = registry.read_attempts(output, plan)
    assert len(records) == 2
    assert records[0].job == records[1].job
    assert records[0].run_id != records[1].run_id
    assert (records[0].attempt, records[1].attempt) == (1, 2)
    assert (records[0].status, records[1].status) == ("failed", "succeeded")
    after = raw_bytes(output)
    assert all(after[name] == content for name, content in before.items())


def test_raw_tamper_is_rejected_before_resume_or_aggregation(project: Path, tmp_path: Path) -> None:
    output = tmp_path / "registry"
    registry.create_plan(project, output)
    registry.run_plan(project, output, max_jobs=1)
    raw = next((output / "raw").glob("*.jsonl"))
    raw.write_bytes(raw.read_bytes() + b" ")
    with pytest.raises(ValueError, match="raw hash"):
        registry.reconstruct(output)
    with pytest.raises(ValueError, match="raw hash"):
        registry.run_plan(project, output, max_jobs=1)


def test_interrupted_started_record_is_preserved_and_fails_closed(
    project: Path, tmp_path: Path
) -> None:
    output = tmp_path / "registry"
    plan = registry.create_plan(project, output)
    entry = registry.JournalRecord(
        job_id=plan.jobs[0].job_id,
        attempt=1,
        run_id="interrupted-unit-attempt",
        status="started",
        raw_path="raw/interrupted-unit-attempt.jsonl",
        recorded_at=registry.now(),
    )
    journal = output / "attempts.jsonl"
    journal.write_text(entry.model_dump_json() + "\n", encoding="utf-8")
    before = journal.read_bytes()
    with pytest.raises(ValueError, match="interrupted attempt"):
        registry.run_plan(project, output, max_jobs=1)
    assert journal.read_bytes() == before
    assert raw_bytes(output) == {}


def test_execution_lock_refuses_second_writer(project: Path, tmp_path: Path) -> None:
    output = tmp_path / "registry"
    registry.create_plan(project, output)
    lock = output / ".execution.lock"
    lock.write_text("another writer", encoding="utf-8")
    with pytest.raises(FileExistsError):
        registry.run_plan(project, output, max_jobs=1)
    assert lock.read_text(encoding="utf-8") == "another writer"
    assert raw_bytes(output) == {}


def test_negative_job_limit_is_rejected_without_attempts(project: Path, tmp_path: Path) -> None:
    output = tmp_path / "registry"
    registry.create_plan(project, output)
    with pytest.raises(ValueError, match="nonnegative"):
        registry.run_plan(project, output, max_jobs=-1)
    assert not (output / "attempts.jsonl").exists()
