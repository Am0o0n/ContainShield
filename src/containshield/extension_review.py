"""Separate human-review and freeze handling for the exploratory Qwen extension."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

from containshield.contract_registry import sha, tree_hash
from containshield.hybrid_extension import load_extension_configuration
from containshield.models import StrictModel
from containshield.provenance import source_inventory

REVIEW_ITEMS = (
    "action_backend_and_model_identity",
    "advisor_non_authority_and_public_information_scope",
    "C3_execution_and_failure_behavior",
    "agreement_classes_and_metric_denominators",
    "raw_event_and_failure_retention",
    "exploratory_status_and_primary_study_separation",
    "configuration_prompt_schema_and_provenance",
)


class ExtensionReviewer(StrictModel):
    name: str
    date: str
    initials: str
    decisions: dict[str, str]
    rationale: dict[str, str]


class ExtensionReview(StrictModel):
    version: Literal["interactive-extension-review-v2"] = "interactive-extension-review-v2"
    status: Literal["DRAFT_NOT_APPROVED", "APPROVED"] = "DRAFT_NOT_APPROVED"
    source_tree_sha256: str
    extension_config_sha256: str
    prior_outcome_exposure: str
    reviewers: tuple[ExtensionReviewer, ...]


class ExtensionDraftFreeze(StrictModel):
    version: Literal["interactive-extension-freeze-v2"] = "interactive-extension-freeze-v2"
    status: Literal["DRAFT_NOT_APPROVED"] = "DRAFT_NOT_APPROVED"
    source_tree_sha256: str
    extension_config_sha256: str
    approval_path: str
    approval_sha256: str
    human_approved: Literal[False] = False


class ApprovedExtensionFreeze(StrictModel):
    version: Literal["interactive-extension-freeze-v2"] = "interactive-extension-freeze-v2"
    status: Literal["APPROVED"] = "APPROVED"
    source_tree_sha256: str
    extension_config_sha256: str
    approval_path: str
    approval_sha256: str
    human_approved: Literal[True] = True


def _bindings(root: Path) -> tuple[str, str]:
    _, config_hash = load_extension_configuration(root)
    return tree_hash(source_inventory(root)), config_hash


def _inside(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ValueError("extension review artifacts must be inside the repository")
    return resolved


def create_extension_review_template(root: Path, output: Path) -> ExtensionDraftFreeze:
    """Create blank approval fields and a draft-only freeze; never overwrite review evidence."""
    root = root.resolve()
    output = _inside(root, output)
    if output.exists():
        raise FileExistsError("extension review output exists; never overwrite human review fields")
    source_hash, config_hash = _bindings(root)
    output.mkdir(parents=True)
    approval_path = output / "approval.json"
    relative_approval = approval_path.relative_to(root).as_posix()
    reviewer = ExtensionReviewer(
        name="",
        date="",
        initials="",
        decisions=dict.fromkeys(REVIEW_ITEMS, ""),
        rationale=dict.fromkeys(REVIEW_ITEMS, ""),
    )
    approval = ExtensionReview(
        source_tree_sha256=source_hash,
        extension_config_sha256=config_hash,
        prior_outcome_exposure="",
        reviewers=(reviewer, reviewer),
    )
    with approval_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(approval.model_dump_json(indent=2) + "\n")
    draft = ExtensionDraftFreeze(
        source_tree_sha256=source_hash,
        extension_config_sha256=config_hash,
        approval_path=relative_approval,
        approval_sha256=sha(approval_path.read_bytes()),
    )
    with (output / "freeze-manifest.json").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(draft.model_dump_json(indent=2) + "\n")
    return draft


def _validate_review(review: ExtensionReview) -> None:
    if review.status != "APPROVED" or len(review.reviewers) != 2:
        raise ValueError("two completed independent human reviews are required")
    identities: set[str] = set()
    for reviewer in review.reviewers:
        identity = reviewer.name.strip().casefold()
        if (
            not identity
            or identity in identities
            or identity in {"copilot", "qwen", "chatgpt", "assistant", "claude"}
            or not reviewer.initials.strip()
            or set(reviewer.decisions) != set(REVIEW_ITEMS)
            or set(reviewer.rationale) != set(REVIEW_ITEMS)
            or any(value != "APPROVE" for value in reviewer.decisions.values())
            or any(not value.strip() for value in reviewer.rationale.values())
        ):
            raise ValueError("extension review is incomplete or contains a non-approval")
        try:
            date.fromisoformat(reviewer.date)
        except ValueError as error:
            raise ValueError("reviewer date must use ISO format") from error
        identities.add(identity)
    if not review.prior_outcome_exposure.strip():
        raise ValueError("prior outcome exposure must be disclosed")


def create_approved_extension_freeze(
    root: Path,
    approval_path: Path,
    output: Path,
) -> ApprovedExtensionFreeze:
    root = root.resolve()
    approval_path = _inside(root, approval_path)
    output = _inside(root, output)
    if output.exists():
        raise FileExistsError("extension freeze exists; never overwrite a frozen record")
    source_hash, config_hash = _bindings(root)
    review = ExtensionReview.model_validate_json(approval_path.read_bytes())
    _validate_review(review)
    if review.source_tree_sha256 != source_hash or review.extension_config_sha256 != config_hash:
        raise ValueError("extension source or configuration changed after review")
    freeze = ApprovedExtensionFreeze(
        source_tree_sha256=source_hash,
        extension_config_sha256=config_hash,
        approval_path=approval_path.relative_to(root).as_posix(),
        approval_sha256=sha(approval_path.read_bytes()),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(freeze.model_dump_json(indent=2) + "\n")
    return freeze


def validate_approved_extension_freeze(root: Path, freeze_path: Path) -> ApprovedExtensionFreeze:
    root = root.resolve()
    freeze_path = _inside(root, freeze_path)
    freeze = ApprovedExtensionFreeze.model_validate_json(freeze_path.read_bytes())
    approval_path = _inside(root, root / freeze.approval_path)
    if sha(approval_path.read_bytes()) != freeze.approval_sha256:
        raise ValueError("extension approval changed after freezing")
    review = ExtensionReview.model_validate_json(approval_path.read_bytes())
    _validate_review(review)
    source_hash, config_hash = _bindings(root)
    if (
        freeze.source_tree_sha256 != source_hash
        or review.source_tree_sha256 != source_hash
        or freeze.extension_config_sha256 != config_hash
        or review.extension_config_sha256 != config_hash
    ):
        raise ValueError("approved extension freeze source/configuration drift")
    return freeze
