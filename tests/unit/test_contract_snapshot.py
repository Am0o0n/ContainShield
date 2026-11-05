from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from containshield import contract_registry, contract_snapshot
from containshield.contract_snapshot import (
    ContractCheckResult,
    create_contract_snapshot,
    validate_contract_snapshot,
)

ROOT = Path(__file__).resolve().parents[2]
CONFIG = contract_registry.V2_MATRIX_CONFIG
COMMIT = "a" * 40
CHECKS = tuple(
    ContractCheckResult(
        command=f"python {command}",
        exit_code=0,
        output_sha256="b" * 64,
        summary="check passed",
    )
    for command in (
        "-m pytest -q",
        "-m ruff check .",
        "-m mypy src scripts",
        "git diff --check",
    )
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "contract-project"
    for item in contract_registry.contract_inventory(ROOT, ROOT / CONFIG):
        destination = root / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, destination)
    monkeypatch.setattr(contract_snapshot, "git_revision", lambda _root: COMMIT)

    def test_revision(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git", "rev-parse", "HEAD"], 0, COMMIT + "\n", "")

    monkeypatch.setattr(contract_registry.subprocess, "run", test_revision)
    return root


def make_snapshot(root: Path) -> Path:
    path = root / "contract-snapshots/primary-matrix-v2.json"
    create_contract_snapshot(
        root,
        path,
        matrix_path=root / CONFIG,
        test_results=CHECKS,
    )
    return path


def test_matching_snapshot_permits_final_plan_with_no_human_fields(
    project: Path, tmp_path: Path
) -> None:
    snapshot_path = make_snapshot(project)
    parsed = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert parsed["git_commit"] == COMMIT
    assert parsed["test_results"][0]["exit_code"] == 0
    assert not any(
        key.lower().startswith(("student", "human", "signature", "approval", "attestation"))
        for key in parsed
    )
    validate_contract_snapshot(project, snapshot_path, matrix_path=project / CONFIG)

    output = tmp_path / "primary-plan"
    plan = contract_registry.create_plan(
        project,
        output,
        mode="confirmatory",
        config_path=project / CONFIG,
        contract_snapshot_path=snapshot_path,
    )
    assert plan.contract_snapshot_path == "contract-snapshots/primary-matrix-v2.json"
    assert plan.contract_snapshot_sha256 is not None
    assert plan.freeze_path is None
    assert plan.approval_sha256 is None
    assert plan.approval_files == ()
    assert len(plan.jobs) == 930
    assert {job.condition for job in plan.jobs} == {"C0", "C1", "C2", "C3", "CF-NSE"}
    assert not any("QWEN" in str(job) or "C-HYBRID" in str(job) for job in plan.jobs)
    zero_job_check = contract_registry.run_plan(project, output, max_jobs=0)
    assert (zero_job_check.planned, zero_job_check.attempted_now) == (930, 0)


@pytest.mark.parametrize(
    "relative_path",
    [
        "src/containshield/contract_security.py",
        "experiments/configs/policy-final-v1.yaml",
        "scenarios/final-v1/overlays.json",
        "experiments/configs/primary-matrix-v2.yaml",
    ],
)
def test_source_policy_corpus_or_matrix_drift_rejects_final_plan(
    project: Path,
    tmp_path: Path,
    relative_path: str,
) -> None:
    snapshot_path = make_snapshot(project)
    output = tmp_path / "primary-plan"
    contract_registry.create_plan(
        project,
        output,
        mode="confirmatory",
        config_path=project / CONFIG,
        contract_snapshot_path=snapshot_path,
    )
    changed = project / relative_path
    changed.write_bytes(changed.read_bytes() + b"\n")

    with pytest.raises(ValueError):
        contract_registry.run_plan(project, output, max_jobs=1)
    assert not any((output / "raw").iterdir())


def test_snapshot_cannot_be_created_from_failed_or_missing_test_results(
    project: Path,
) -> None:
    with pytest.raises(ValueError, match="all recorded contract checks must pass"):
        create_contract_snapshot(
            project,
            project / "contract-snapshots/failed.json",
            matrix_path=project / CONFIG,
            test_results=(*CHECKS[:-1], CHECKS[-1].model_copy(update={"exit_code": 1})),
        )