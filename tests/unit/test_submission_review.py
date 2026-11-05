"""Approval reflects explicit review and exact release inputs, never test success alone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from containshield import submission_review
from containshield.submission_review import (
    DEFAULT_SUBMISSION_REVIEW,
    create_submission_review,
    submission_review_status,
    validate_submission_review,
)

ATTESTATION = "Synthetic fixture: both named test reviewers reviewed these listed artifacts."


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "submission-project"
    for name, contents in {
        "src/containshield/example.py": "VALUE = 1\n",
        "scripts/example.py": "print('example')\n",
        "pyproject.toml": "[project]\nname='example'\n",
        "experiments/configs/policy.yaml": "version: fixture\n",
        "experiments/prompts/adviser.txt": "Give advice in shadow.\n",
        "scenarios/final-v1/case.yaml": "scenario: fixture\n",
        "README.md": "# Synthetic test project\n",
        "docs/metrics.md": "Independent oracle measures fixture.\n",
        "raw-results/retained/episode.json": '{"requests": []}\n',
    }.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
    return root


def approve(root: Path) -> None:
    create_submission_review(
        root,
        DEFAULT_SUBMISSION_REVIEW.parent,
        reviewers=("Test Reviewer One", "Test Reviewer Two"),
        review_date="2026-11-05",
        attestation=ATTESTATION,
        dataset_paths=(Path("raw-results/retained"),),
    )


def test_missing_record_does_not_infer_approval_from_working_source(project: Path) -> None:
    status = submission_review_status(project)
    assert status.status == "NOT_RECORDED"
    assert status.human_approved is False
    assert status.reviewers == ()


def test_explicit_attestation_binds_release_and_preserves_its_provenance(project: Path) -> None:
    approve(project)
    freeze, approval = validate_submission_review(project)
    assert freeze.human_approved is approval.human_approved is True
    assert approval.attestation == ATTESTATION
    assert approval.attestation_source == "USER_STATEMENT"
    assert all(item.provenance == "USER_REPORTED_REVIEW" for item in approval.reviewers)
    assert approval.reviewed_dataset_paths == ("raw-results/retained",)
    assert approval.dataset_files[0].path == "raw-results/retained/episode.json"
    assert tuple(item.path for item in approval.documentation_files) == (
        "README.md",
        "docs/metrics.md",
    )
    status = submission_review_status(project)
    assert status.status == "APPROVED"
    assert status.human_approved is True
    assert status.reviewers == ("Test Reviewer One", "Test Reviewer Two")
    assert status.review_date == "2026-11-05"
    assert status.freeze_sha256 is not None
    assert "not automatically reviewed" in status.detail
    with pytest.raises(FileExistsError, match="never overwrite"):
        approve(project)


@pytest.mark.parametrize(
    "name",
    (
        "src/containshield/example.py",
        "experiments/configs/policy.yaml",
        "experiments/prompts/adviser.txt",
        "scenarios/final-v1/case.yaml",
        "docs/metrics.md",
        "README.md",
        "raw-results/retained/episode.json",
    ),
)
def test_any_bound_input_drift_removes_current_approval(project: Path, name: str) -> None:
    approve(project)
    path = project / name
    path.write_bytes(path.read_bytes() + b"\n")
    status = submission_review_status(project)
    assert status.status == "DRIFT"
    assert status.human_approved is False
    with pytest.raises(ValueError, match="drift"):
        validate_submission_review(project)


def test_added_source_is_detected_but_future_outputs_are_not_claimed_as_reviewed(
    project: Path,
) -> None:
    approve(project)
    new_result = project / "raw-results/retained/new-unreviewed-episode.json"
    new_result.write_text('{"new": true}\n', encoding="utf-8")
    assert submission_review_status(project).human_approved is True
    _, approval = validate_submission_review(project)
    assert new_result.relative_to(project).as_posix() not in {
        item.path for item in approval.dataset_files
    }
    (project / "src/containshield/new_behavior.py").write_text("VALUE = 2\n", encoding="utf-8")
    assert submission_review_status(project).human_approved is False


def test_tampering_with_attestation_does_not_become_new_approval(project: Path) -> None:
    approve(project)
    path = project / "reviews/submission/approval.json"
    value = json.loads(path.read_text(encoding="utf-8"))
    value["attestation"] = "Changed later."
    path.write_text(json.dumps(value), encoding="utf-8")
    status = submission_review_status(project)
    assert status.status == "INVALID"
    assert status.human_approved is False
    assert "approval changed" in status.detail


def test_creation_requires_explicit_distinct_humans_and_dataset_scope(project: Path) -> None:
    with pytest.raises(ValueError, match="two named reviewers"):
        create_submission_review(
            project,
            DEFAULT_SUBMISSION_REVIEW.parent,
            reviewers=("Test Reviewer", "Test Reviewer"),
            review_date="2026-11-05",
            attestation=ATTESTATION,
            dataset_paths=(Path("raw-results/retained"),),
        )
    assert not (project / DEFAULT_SUBMISSION_REVIEW.parent).exists()
    with pytest.raises(ValueError, match="must list"):
        create_submission_review(
            project,
            DEFAULT_SUBMISSION_REVIEW.parent,
            reviewers=("Test Reviewer One", "Test Reviewer Two"),
            review_date="2026-11-05",
            attestation=ATTESTATION,
            dataset_paths=(),
        )


def test_approval_cannot_hash_itself_or_escape_repository(project: Path) -> None:
    with pytest.raises(ValueError, match="generated review itself"):
        create_submission_review(
            project,
            DEFAULT_SUBMISSION_REVIEW.parent,
            reviewers=("Test Reviewer One", "Test Reviewer Two"),
            review_date="2026-11-05",
            attestation=ATTESTATION,
            dataset_paths=(Path("reviews"),),
        )
    with pytest.raises(ValueError, match="escapes"):
        submission_review_status(project, project.parent / "outside.json")


def test_cli_displays_validated_reviewers_without_model_or_scenario_access(project: Path) -> None:
    from scripts.interactive_extension_cli import run_cli_session_extension

    approve(project)
    messages: list[str] = []
    result = run_cli_session_extension(
        root=project, input_fn=lambda _: "9", output_fn=messages.append
    )
    output = "\n".join(messages)
    assert result == "exit"
    assert "human_approved=true" in output
    assert "Test Reviewer One, Test Reviewer Two" in output
    assert "2026-11-05" in output


def test_existing_draft_builders_remain_unapproved() -> None:
    from containshield.extension_review import ExtensionDraftFreeze
    from containshield.qwen_task_review import QwenTaskDraftFreeze

    assert ExtensionDraftFreeze.model_fields["human_approved"].default is False
    assert QwenTaskDraftFreeze.model_fields["human_approved"].default is False


def test_original_cli_displays_the_same_current_review(project: Path) -> None:
    from containshield.interactive import run_cli_session

    approve(project)
    messages: list[str] = []
    result = run_cli_session(root=project, input_fn=lambda _: "5", output_fn=messages.append)
    assert result == "exit"
    output = "\n".join(messages)
    assert "human_approved=true" in output
    assert "Test Reviewer One, Test Reviewer Two" in output


def test_manifest_types_can_record_reviewed_source_without_rewriting_history() -> None:
    from containshield.hybrid_extension import HybridRunManifest
    from containshield.qwen_operational import GatePlan
    from containshield.qwen_task_modes import QwenTaskRun

    for manifest in (HybridRunManifest, QwenTaskRun, GatePlan):
        assert manifest.model_fields["human_approved"].annotation is bool
        assert manifest.model_fields["submission_review"].default is None
    assert submission_review.REVIEW_SCOPE
