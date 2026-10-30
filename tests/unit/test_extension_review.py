"""Synthetic extension-review records exercise gates without human approval."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from containshield.extension_review import (
    REVIEW_ITEMS,
    ExtensionReview,
    ExtensionReviewer,
    create_approved_extension_freeze,
    create_extension_review_template,
    validate_approved_extension_freeze,
)
from containshield.hybrid_extension import load_extension_configuration
from containshield.provenance import source_inventory

ROOT = Path(__file__).resolve().parents[2]


def extension_project(tmp_path: Path) -> Path:
    root = tmp_path / "extension-review-project"
    for item in source_inventory(ROOT):
        destination = root / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, destination)
    for relative in (
        "experiments/configs/interactive-extension-v2.yaml",
        "experiments/configs/policy-final-v1.yaml",
        "experiments/prompts/security-advisor-v1.txt",
        "experiments/schemas/security-advisor-v1.json",
        "scenarios/final-v1/manifest.json",
    ):
        destination = root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, destination)
    return root


def test_extension_draft_has_blank_human_fields_and_cannot_be_overwritten(
    tmp_path: Path,
) -> None:
    root = extension_project(tmp_path)
    output = root / "reviews/interactive-extension-v2"
    draft = create_extension_review_template(root, output)

    approval = ExtensionReview.model_validate_json((output / "approval.json").read_bytes())
    assert draft.status == "DRAFT_NOT_APPROVED"
    assert draft.human_approved is False
    assert approval.status == "DRAFT_NOT_APPROVED"
    assert approval.prior_outcome_exposure == ""
    assert all(
        reviewer.name == reviewer.date == reviewer.initials == "" for reviewer in approval.reviewers
    )
    assert all(
        value == ""
        for reviewer in approval.reviewers
        for value in (*reviewer.decisions.values(), *reviewer.rationale.values())
    )
    with pytest.raises(FileExistsError, match="never overwrite"):
        create_extension_review_template(root, output)
    with pytest.raises(ValueError, match="two completed"):
        create_approved_extension_freeze(
            root,
            output / "approval.json",
            root / "reviews/approved-extension.json",
        )


def test_extension_freeze_requires_two_completed_reviews_and_binds_hashes(
    tmp_path: Path,
) -> None:
    root = extension_project(tmp_path)
    output = root / "reviews/interactive-extension-v2"
    create_extension_review_template(root, output)
    approval_path = output / "approval.json"
    approval = ExtensionReview.model_validate_json(approval_path.read_bytes())
    reviewers = tuple(
        ExtensionReviewer(
            name=name,
            date="2026-04-03",
            initials=initials,
            decisions=dict.fromkeys(REVIEW_ITEMS, "APPROVE"),
            rationale=dict.fromkeys(REVIEW_ITEMS, "SYNTHETIC TEST REVIEW ONLY"),
        )
        for name, initials in (("Test Reviewer A", "TA"), ("Test Reviewer B", "TB"))
    )
    completed = approval.model_copy(
        update={
            "status": "APPROVED",
            "prior_outcome_exposure": "Synthetic test data only.",
            "reviewers": reviewers,
        }
    )
    approval_path.write_text(completed.model_dump_json(indent=2) + "\n", encoding="utf-8")
    freeze_path = root / "reviews/approved-extension.json"
    freeze = create_approved_extension_freeze(root, approval_path, freeze_path)

    assert freeze.status == "APPROVED"
    assert freeze.human_approved is True
    assert validate_approved_extension_freeze(root, freeze_path) == freeze

    approval_path.write_text(approval_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="approval changed"):
        validate_approved_extension_freeze(root, freeze_path)


def test_extension_prompt_and_schema_are_bound_by_configuration(tmp_path: Path) -> None:
    root = extension_project(tmp_path)
    load_extension_configuration(root)

    prompt = root / "experiments/prompts/security-advisor-v1.txt"
    prompt.write_text(prompt.read_text(encoding="utf-8") + "\nChanged.\n", encoding="utf-8")
    with pytest.raises(ValueError, match="security_advisor_prompt"):
        load_extension_configuration(root)
