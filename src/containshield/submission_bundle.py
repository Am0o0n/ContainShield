"""Package current submission inputs and preserved evidence without deleting history."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from containshield.submission_review import validate_submission_review

SOURCE_DIRECTORIES = ("src", "scripts", "tests", "scenarios", "experiments", "docs", "evidence")
ROOT_FILES = (
    "README.md", "AGENTS.md", "LICENSE", "pyproject.toml", "requirements-lock.txt",
    ".gitignore", ".gitattributes", ".env.example", "reviews/README.md", "demo/README.md",
)
EXCLUDED_PARTS = frozenset({
    ".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
})
SECRET_SUFFIXES = frozenset({".pem", ".key", ".p12", ".pfx", ".private"})


def _inside(root: Path, value: Path) -> Path:
    path = (root / value).resolve() if not value.is_absolute() else value.resolve()
    if not path.is_relative_to(root):
        raise ValueError("submission path escapes repository")
    return path


def create_submission_bundle(
    root: Path, output: Path, *, additional_data: tuple[Path, ...] = (),
) -> dict[str, object]:
    """Require a matching approval and write one exclusive archive with a byte inventory."""
    root = root.resolve()
    output = _inside(root, output)
    if output.exists():
        raise FileExistsError("submission archive exists; never overwrite an artifact")
    freeze, approval = validate_submission_review(root)
    paths: set[Path] = set()
    for directory in SOURCE_DIRECTORIES:
        paths.update(path for path in (root / directory).rglob("*") if path.is_file())
    paths.update(root / name for name in ROOT_FILES if (root / name).is_file())
    paths.update(path for path in (root / "reviews/submission").rglob("*") if path.is_file())
    paths.update(path for path in (root / "contract-snapshots").glob("*.json") if path.is_file())
    paths.update(root / item.path for item in approval.dataset_files)
    for item in additional_data:
        path = _inside(root, item)
        if not path.exists():
            raise ValueError(f"submission evidence is missing: {item}")
        paths.update([path] if path.is_file() else (p for p in path.rglob("*") if p.is_file()))
    selected: list[Path] = []
    for path in paths:
        resolved = _inside(root, path)
        relative = path.relative_to(root)
        if any(part in EXCLUDED_PARTS for part in relative.parts):
            continue
        if path.suffix in {".pyc", ".pyo"}:
            continue
        if path.name == ".env" or path.suffix.lower() in SECRET_SUFFIXES:
            raise ValueError(f"sensitive file cannot be submitted: {relative}")
        if resolved == output:
            raise ValueError("submission archive cannot include itself")
        selected.append(path)
    selected.sort(key=lambda path: path.relative_to(root).as_posix())
    protected = {
        item.path: item.sha256
        for collection in (
            approval.source_files, approval.configuration_files, approval.corpus_files,
            approval.documentation_files, approval.dataset_files,
        ) for item in collection
    }
    protected["reviews/submission/approval.json"] = freeze.approval_sha256
    # Capture once so a later filesystem edit cannot produce a ZIP whose bytes
    # disagree with its inventory. Reviewed files must match their approved bytes.
    payloads = []
    for path in selected:
        relative_name = path.relative_to(root).as_posix()
        if relative_name.startswith("reviews/") and not (
            relative_name.startswith("reviews/submission/") or relative_name == "reviews/README.md"
        ):
            raise ValueError(f"superseded active review cannot be submitted: {relative_name}")
        if relative_name.startswith("reviews/submission/") and "freeze" in path.name.lower() and (
            relative_name != "reviews/submission/freeze-manifest.json"
        ):
            raise ValueError(f"additional active freeze cannot be submitted: {relative_name}")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if relative_name in protected and protected[relative_name] != digest:
            raise ValueError(f"submission input drift during packaging: {relative_name}")
        payloads.append((relative_name, data, digest))
    inventory = [
        {
            "path": relative_name,
            "sha256": digest,
            "size_bytes": len(data),
        }
        for relative_name, data, digest in payloads
    ]
    manifest: dict[str, object] = {
        "version": "submission-bundle-v1",
        "active_review_freeze": "reviews/submission/freeze-manifest.json",
        "approval_sha256": freeze.approval_sha256,
        "reviewers": [reviewer.name for reviewer in approval.reviewers],
        "review_date": approval.review_date,
        "human_approved": True,
        "approval_scope": "Bound source/protocol and explicitly listed reviewed artifacts",
        "additional_results_scope": "Included evaluation outputs are not implicitly human reviewed",
        "files": inventory,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for relative_name, data, _ in payloads:
            archive.writestr(relative_name, data)
        archive.writestr("submission-manifest.json", json.dumps(manifest, indent=2) + "\n")
    return {
        "archive": output.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "file_count": len(selected) + 1,
        "size_bytes": output.stat().st_size,
    }
