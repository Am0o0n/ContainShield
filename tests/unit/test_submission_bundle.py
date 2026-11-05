"""Submission packaging retains evidence, approval bindings and an auditable byte inventory."""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from containshield.submission_bundle import create_submission_bundle
from containshield.submission_review import create_submission_review, validate_submission_review


def project(root: Path) -> Path:
    for name in (
        "src/example.py", "experiments/config.yaml", "scenarios/final-v1/example.json", "README.md",
        "docs/report.md", "raw-results/reviewed.json", "raw-results/new.json",
        "src/__pycache__/example.pyc", "reviews/old/freeze-manifest.json",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test-only input\n", encoding="utf-8")
    create_submission_review(
        root, root / "reviews/submission",
        reviewers=("Alice Example", "Bob Example"), review_date="2026-11-05",
        attestation="Synthetic test attestation, never real human approval.",
        dataset_paths=(Path("raw-results/reviewed.json"),),
    )
    return root


def test_bundle_contains_one_active_freeze_and_exact_bytes_with_additional_data(
    tmp_path: Path,
) -> None:
    root = project(tmp_path)
    original = (root / "raw-results/reviewed.json").read_bytes()
    output = root / "dist/submission.zip"
    result = create_submission_bundle(
        root, output, additional_data=(Path("raw-results/new.json"),),
    )
    assert result["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    with ZipFile(output) as archive:
        names = set(archive.namelist())
        assert "reviews/submission/freeze-manifest.json" in names
        assert "reviews/old/freeze-manifest.json" not in names
        assert not any("__pycache__" in name for name in names)
        assert archive.read("raw-results/reviewed.json") == original
        assert "raw-results/new.json" in names
        manifest = json.loads(archive.read("submission-manifest.json"))
        for item in manifest["files"]:
            assert hashlib.sha256(archive.read(item["path"])).hexdigest() == item["sha256"]
        assert len(names) == result["file_count"]
    assert (root / "raw-results/reviewed.json").read_bytes() == original
    extracted = root / "extracted"
    with ZipFile(output) as archive:
        archive.extractall(extracted)
    _, approval = validate_submission_review(extracted)
    assert tuple(person.name for person in approval.reviewers) == ("Alice Example", "Bob Example")
    with pytest.raises(FileExistsError, match="never overwrite"):
        create_submission_bundle(root, output)


def test_bundle_rejects_unapproved_or_drifted_source(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_submission_bundle(tmp_path, Path("dist/missing.zip"))
    root = project(tmp_path)
    (root / "src/example.py").write_text("changed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="drift"):
        create_submission_bundle(root, Path("dist/changed.zip"))
    assert not (root / "dist/changed.zip").exists()


def test_bundle_rejects_escaping_evidence_path(tmp_path: Path) -> None:
    root = project(tmp_path)
    with pytest.raises(ValueError, match="escapes"):
        create_submission_bundle(root, Path("dist/escape.zip"), additional_data=(Path(".."),))


def test_explicit_data_cannot_reintroduce_superseded_active_reviews(tmp_path: Path) -> None:
    root = project(tmp_path)
    with pytest.raises(ValueError, match="superseded active review"):
        create_submission_bundle(
            root, Path("dist/old.zip"), additional_data=(Path("reviews/old"),),
        )
    assert not (root / "dist/old.zip").exists()
