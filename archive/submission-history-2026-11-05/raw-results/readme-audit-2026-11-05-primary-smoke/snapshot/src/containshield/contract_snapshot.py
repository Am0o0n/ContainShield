"""Machine-generated reproducibility snapshot for the primary contract run."""

from __future__ import annotations

import hashlib
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypedDict

from pydantic import Field

from containshield.models import StrictModel
from containshield.provenance import SourceFile, source_inventory

POLICY_PATH = "experiments/configs/policy-final-v1.yaml"
CORPUS_PATH = "scenarios/final-v1"
DEFAULT_MATRIX_PATH = "experiments/configs/primary-matrix-v2.yaml"
ANALYSIS_CONFIGURATION_PATHS = (
    "docs/methodology.md",
    "docs/metric-specification.md",
    "docs/research-contract.md",
    "docs/threat-model.md",
    "src/containshield/contract_analysis.py",
    "src/containshield/contract_report.py",
)
REQUIRED_CHECK_COMMANDS = (
    "-m pytest -q",
    "-m ruff check .",
    "-m mypy src scripts",
    "git diff --check",
)


class ContractCheckResult(StrictModel):
    command: str
    exit_code: int
    output_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    summary: str


class ContractSnapshot(StrictModel):
    version: Literal["contract-snapshot-v1"] = "contract-snapshot-v1"
    generated_at_utc: str
    git_commit: str = Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
    source_tree_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_path: str = POLICY_PATH
    policy_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    corpus_path: str = CORPUS_PATH
    corpus_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    primary_matrix_path: str
    primary_matrix_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_configuration_files: tuple[SourceFile, ...]
    analysis_configuration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    test_results: tuple[ContractCheckResult, ...]


class ContractBindings(TypedDict):
    source_tree_sha256: str
    policy_sha256: str
    corpus_sha256: str
    primary_matrix_path: str
    primary_matrix_sha256: str
    analysis_configuration_files: tuple[SourceFile, ...]
    analysis_configuration_sha256: str


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_hash(root: Path, relative_path: str) -> str:
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(
            f"contract snapshot input is missing or outside repository: {relative_path}"
        )
    return sha(path.read_bytes())


def _collection_hash(files: tuple[SourceFile, ...]) -> str:
    return sha("".join(f"{item.path}:{item.sha256}\n" for item in files).encode())


def _validate_test_results(results: tuple[ContractCheckResult, ...]) -> None:
    if len(results) != len(REQUIRED_CHECK_COMMANDS):
        raise ValueError("contract snapshot must record all four required checks exactly once")
    for required in REQUIRED_CHECK_COMMANDS:
        matches = [item for item in results if item.command.endswith(required)]
        if len(matches) != 1:
            raise ValueError(f"contract snapshot is missing required check: {required}")
        if matches[0].exit_code != 0:
            raise ValueError("all recorded contract checks must pass before snapshot generation")


def git_revision(root: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    revision = result.stdout.strip()
    if result.returncode != 0 or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", revision):
        raise ValueError("a valid Git commit is required to generate a contract snapshot")
    return revision


def _current_bindings(root: Path, matrix_path: Path) -> ContractBindings:
    root = root.resolve()
    matrix = matrix_path.resolve()
    if not matrix.is_relative_to(root):
        raise ValueError("primary matrix must be inside the repository")
    matrix_relative = matrix.relative_to(root).as_posix()
    if matrix_relative != DEFAULT_MATRIX_PATH:
        raise ValueError("contract snapshots must bind the active primary-matrix-v2 configuration")
    source_hash = _collection_hash(source_inventory(root))
    corpus_files = tuple(
        SourceFile(
            path=path.relative_to(root).as_posix(),
            sha256=sha(path.read_bytes()),
        )
        for path in sorted((root / CORPUS_PATH).rglob("*"))
        if path.is_file()
    )
    if len(corpus_files) < 65:
        raise ValueError("canonical corpus snapshot requires its manifests and all 62 scenarios")
    analysis_files = tuple(
        SourceFile(path=path, sha256=_file_hash(root, path))
        for path in sorted(ANALYSIS_CONFIGURATION_PATHS)
    )
    return {
        "source_tree_sha256": source_hash,
        "policy_sha256": _file_hash(root, POLICY_PATH),
        "corpus_sha256": _collection_hash(corpus_files),
        "primary_matrix_path": matrix_relative,
        "primary_matrix_sha256": _file_hash(root, matrix_relative),
        "analysis_configuration_files": analysis_files,
        "analysis_configuration_sha256": _collection_hash(analysis_files),
    }


def create_contract_snapshot(
    root: Path,
    output: Path,
    *,
    matrix_path: Path,
    test_results: tuple[ContractCheckResult, ...],
) -> ContractSnapshot:
    root = root.resolve()
    output = output.resolve()
    if not output.is_relative_to(root):
        raise ValueError("contract snapshots must be stored inside the repository")
    if output.exists():
        raise FileExistsError("contract snapshot exists; never overwrite reproducibility evidence")
    _validate_test_results(test_results)
    values = _current_bindings(root, matrix_path)
    snapshot = ContractSnapshot(
        generated_at_utc=datetime.now(UTC).isoformat(),
        git_commit=git_revision(root),
        **values,
        test_results=test_results,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(snapshot.model_dump_json(indent=2) + "\n")
    return snapshot


def validate_contract_snapshot(
    root: Path,
    snapshot_path: Path,
    *,
    matrix_path: Path,
    expected_git_commit: str | None = None,
    check_git_commit: bool = True,
) -> ContractSnapshot:
    root = root.resolve()
    snapshot_path = snapshot_path.resolve()
    if not snapshot_path.is_relative_to(root):
        raise ValueError("contract snapshot must be inside the repository")
    snapshot = ContractSnapshot.model_validate_json(snapshot_path.read_bytes())
    _validate_test_results(snapshot.test_results)
    expected = _current_bindings(root, matrix_path)
    for field, value in expected.items():
        if getattr(snapshot, field) != value:
            raise ValueError(f"contract snapshot drift: {field}")
    expected_revision = expected_git_commit or snapshot.git_commit
    if snapshot.git_commit != expected_revision:
        raise ValueError("contract snapshot drift: git_commit")
    if check_git_commit and git_revision(root) != snapshot.git_commit:
        raise ValueError("contract snapshot drift: Git commit changed")
    return snapshot
