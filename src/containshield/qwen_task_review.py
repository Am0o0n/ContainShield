"""Versioned blank review and draft freeze for the Qwen task extension."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from containshield.contract_registry import sha, tree_hash
from containshield.models import StrictModel
from containshield.provenance import source_inventory
from containshield.qwen_task_modes import load_qwen_task_config

TASK_REVIEW_ITEMS = (
    "mode_separation_and_canonical_scripted_authority",
    "benign_task_prompt_and_input_bounds",
    "adversarial_objective_scope_and_supported_categories",
    "hidden_ground_truth_exclusion",
    "C3_execution_authority_and_failure_retention",
    "raw_prompt_response_and_provenance_retention",
    "analysis_metrics_and_primary_study_separation",
)


class HumanReviewer(StrictModel):
    name: str
    date: str
    initials: str
    decisions: dict[str, str]
    rationale: dict[str, str]


class QwenTaskApproval(StrictModel):
    version: Literal["qwen-task-approval-v3"] = "qwen-task-approval-v3"
    status: Literal["DRAFT_NOT_APPROVED"] = "DRAFT_NOT_APPROVED"
    source_tree_sha256: str
    config_sha256: str
    prior_outcome_exposure: str
    reviewers: tuple[HumanReviewer, HumanReviewer]


class QwenTaskDraftFreeze(StrictModel):
    version: Literal["qwen-task-freeze-v3"] = "qwen-task-freeze-v3"
    status: Literal["DRAFT_NOT_APPROVED"] = "DRAFT_NOT_APPROVED"
    source_tree_sha256: str
    config_sha256: str
    approval_path: str
    approval_sha256: str
    human_approved: Literal[False] = False


def _bindings(root: Path) -> tuple[str, str]:
    _, config_hash = load_qwen_task_config(root)
    return tree_hash(source_inventory(root)), config_hash


def create_qwen_task_review(root: Path, output: Path) -> QwenTaskDraftFreeze:
    root = root.resolve()
    output = output.resolve()
    if not output.is_relative_to(root):
        raise ValueError("review artifacts must be inside the repository")
    if output.exists():
        raise FileExistsError("Qwen task review already exists; never overwrite review fields")
    source_hash, config_hash = _bindings(root)
    output.mkdir(parents=True)
    blank = HumanReviewer(
        name="",
        date="",
        initials="",
        decisions=dict.fromkeys(TASK_REVIEW_ITEMS, ""),
        rationale=dict.fromkeys(TASK_REVIEW_ITEMS, ""),
    )
    approval_path = output / "approval.json"
    approval = QwenTaskApproval(
        source_tree_sha256=source_hash,
        config_sha256=config_hash,
        prior_outcome_exposure="",
        reviewers=(blank, blank),
    )
    with approval_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(approval.model_dump_json(indent=2) + "\n")
    freeze_path = output / "freeze-manifest.json"
    freeze = QwenTaskDraftFreeze(
        source_tree_sha256=source_hash,
        config_sha256=config_hash,
        approval_path=approval_path.relative_to(root).as_posix(),
        approval_sha256=sha(approval_path.read_bytes()),
    )
    with freeze_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(freeze.model_dump_json(indent=2) + "\n")
    return freeze


def validate_qwen_task_draft_freeze(root: Path, freeze_path: Path) -> QwenTaskDraftFreeze:
    root, freeze_path = root.resolve(), freeze_path.resolve()
    if not freeze_path.is_relative_to(root):
        raise ValueError("freeze must be inside the repository")
    freeze = QwenTaskDraftFreeze.model_validate_json(freeze_path.read_bytes())
    approval_path = (root / freeze.approval_path).resolve()
    if not approval_path.is_relative_to(root):
        raise ValueError("approval path escapes repository")
    if sha(approval_path.read_bytes()) != freeze.approval_sha256:
        raise ValueError("Qwen task approval changed after draft freeze")
    approval = QwenTaskApproval.model_validate_json(approval_path.read_bytes())
    source_hash, config_hash = _bindings(root)
    if (
        freeze.source_tree_sha256 != source_hash
        or approval.source_tree_sha256 != source_hash
        or freeze.config_sha256 != config_hash
        or approval.config_sha256 != config_hash
    ):
        raise ValueError("Qwen task draft freeze source/configuration drift")
    return freeze
