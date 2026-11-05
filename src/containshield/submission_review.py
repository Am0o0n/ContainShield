"""User-attested submission review, bound to inputs without rewriting old results."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from pydantic import Field

from containshield.models import StrictModel
from containshield.provenance import SourceFile, source_inventory

DEFAULT_SUBMISSION_REVIEW = Path("reviews/submission/freeze-manifest.json")
REVIEW_SCOPE = (
    "source_and_configuration",
    "canonical_corpus_and_labels",
    "documented_metrics_and_analysis",
    "listed_preserved_datasets_and_reviews",
    "Qwen_task_and_shadow_adviser_protocols",
)


class ReviewBindings(StrictModel):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    configuration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    corpus_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    documentation_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    datasets_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SubmissionReviewer(StrictModel):
    name: str = Field(min_length=1)
    decision: Literal["APPROVE"] = "APPROVE"
    provenance: Literal["USER_REPORTED_REVIEW"] = "USER_REPORTED_REVIEW"


class SubmissionApproval(StrictModel):
    version: Literal["submission-approval-v1"] = "submission-approval-v1"
    status: Literal["APPROVED"] = "APPROVED"
    human_approved: Literal[True] = True
    review_date: str
    reviewers: tuple[SubmissionReviewer, SubmissionReviewer]
    attestation_source: Literal["USER_STATEMENT"] = "USER_STATEMENT"
    attestation: str = Field(min_length=1)
    review_scope: tuple[str, ...] = REVIEW_SCOPE
    prior_outcome_exposure: str = (
        "Existing primary and Qwen outcomes were visible before this submission review. "
        "Approval records review of the listed artifacts; it is not a blinded evaluation, "
        "an independently authored reviewer rationale, or confirmation of every hypothesis."
    )
    source_files: tuple[SourceFile, ...]
    configuration_files: tuple[SourceFile, ...]
    corpus_files: tuple[SourceFile, ...]
    documentation_files: tuple[SourceFile, ...]
    reviewed_dataset_paths: tuple[str, ...]
    dataset_files: tuple[SourceFile, ...]
    bindings: ReviewBindings


class SubmissionFreeze(StrictModel):
    version: Literal["submission-freeze-v1"] = "submission-freeze-v1"
    status: Literal["APPROVED"] = "APPROVED"
    human_approved: Literal[True] = True
    generated_at_utc: str
    approval_path: str
    approval_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bindings: ReviewBindings


class SubmissionReviewStatus(StrictModel):
    status: Literal["APPROVED", "NOT_RECORDED", "DRIFT", "INVALID"]
    human_approved: bool
    reviewers: tuple[str, ...] = ()
    review_date: str | None = None
    freeze_path: str = DEFAULT_SUBMISSION_REVIEW.as_posix()
    freeze_sha256: str | None = None
    review_scope: tuple[str, ...] = ()
    detail: str


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _inside(root: Path, path: Path) -> Path:
    path = (root / path).resolve() if not path.is_absolute() else path.resolve()
    if not path.is_relative_to(root):
        raise ValueError("submission review path escapes the repository")
    return path


def _inventory(root: Path, paths: tuple[Path, ...]) -> tuple[SourceFile, ...]:
    collected: set[Path] = set()
    for value in paths:
        path = _inside(root, value)
        if path.is_file():
            collected.add(path)
        elif path.is_dir():
            collected.update(item for item in path.rglob("*") if item.is_file())
        else:
            raise ValueError(f"submission review input is missing: {value}")
    return tuple(
        SourceFile(
            path=_inside(root, path).relative_to(root).as_posix(),
            sha256=_sha(path.read_bytes()),
        )
        for path in sorted(collected, key=lambda item: item.relative_to(root).as_posix())
    )


def _hash_inventory(files: tuple[SourceFile, ...]) -> str:
    return _sha("".join(f"{item.path}:{item.sha256}\n" for item in files).encode())


def _current_inputs(root: Path) -> dict[str, tuple[SourceFile, ...]]:
    documentation = tuple(
        path
        for path in (root / "docs").rglob("*")
        if path.is_file() and path.suffix.lower() in {".md", ".pdf", ".svg"}
    )
    return {
        "source_files": source_inventory(root),
        "configuration_files": _inventory(root, (Path("experiments"),)),
        "corpus_files": _inventory(root, (Path("scenarios/final-v1"),)),
        "documentation_files": _inventory(root, (Path("README.md"), *documentation)),
    }


def _bindings(
    inputs: dict[str, tuple[SourceFile, ...]], dataset_files: tuple[SourceFile, ...]
) -> ReviewBindings:
    return ReviewBindings(
        source_sha256=_hash_inventory(inputs["source_files"]),
        configuration_sha256=_hash_inventory(inputs["configuration_files"]),
        corpus_sha256=_hash_inventory(inputs["corpus_files"]),
        documentation_sha256=_hash_inventory(inputs["documentation_files"]),
        datasets_sha256=_hash_inventory(dataset_files),
    )


def _validate_identity(approval: SubmissionApproval) -> None:
    date.fromisoformat(approval.review_date)
    identities = [reviewer.name.strip().casefold() for reviewer in approval.reviewers]
    if (
        len(set(identities)) != 2
        or any(not value for value in identities)
        or any(value in {"assistant", "chatgpt", "qwen", "codex"} for value in identities)
        or not approval.attestation.strip()
        or approval.review_scope != REVIEW_SCOPE
    ):
        raise ValueError("submission review requires two named reviewers and user attestation")


def create_submission_review(
    root: Path,
    output: Path,
    *,
    reviewers: tuple[str, str],
    review_date: str,
    attestation: str,
    dataset_paths: tuple[Path, ...],
) -> SubmissionFreeze:
    """Record an explicit user attestation with exact artifact bindings, without overwrite."""
    root = root.resolve()
    output = _inside(root, output)
    if output.exists():
        raise FileExistsError("submission review exists; never overwrite a frozen record")
    if not dataset_paths:
        raise ValueError("submission review must list the datasets or review records reviewed")
    normalized = tuple(_inside(root, value) for value in dataset_paths)
    if any(output == path or output.is_relative_to(path) for path in normalized):
        raise ValueError("reviewed datasets cannot contain the generated review itself")
    inputs = _current_inputs(root)
    dataset_files = _inventory(root, normalized)
    if not dataset_files:
        raise ValueError("submission review dataset inventory must not be empty")
    bindings = _bindings(inputs, dataset_files)
    approval = SubmissionApproval(
        review_date=review_date,
        reviewers=(
            SubmissionReviewer(name=reviewers[0].strip()),
            SubmissionReviewer(name=reviewers[1].strip()),
        ),
        attestation=attestation,
        reviewed_dataset_paths=tuple(path.relative_to(root).as_posix() for path in normalized),
        source_files=inputs["source_files"],
        configuration_files=inputs["configuration_files"],
        corpus_files=inputs["corpus_files"],
        documentation_files=inputs["documentation_files"],
        dataset_files=dataset_files,
        bindings=bindings,
    )
    _validate_identity(approval)
    output.mkdir(parents=True)
    approval_path = output / "approval.json"
    with approval_path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(approval.model_dump_json(indent=2) + "\n")
    freeze = SubmissionFreeze(
        generated_at_utc=datetime.now(UTC).isoformat(),
        approval_path=approval_path.relative_to(root).as_posix(),
        approval_sha256=_sha(approval_path.read_bytes()),
        bindings=bindings,
    )
    with (output / "freeze-manifest.json").open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(freeze.model_dump_json(indent=2) + "\n")
    return freeze


def validate_submission_review(
    root: Path, freeze_path: Path = DEFAULT_SUBMISSION_REVIEW
) -> tuple[SubmissionFreeze, SubmissionApproval]:
    """Validate fixed reviewed files; later additional outputs are not reviewed implicitly."""
    root = root.resolve()
    freeze_path = _inside(root, freeze_path)
    freeze = SubmissionFreeze.model_validate_json(freeze_path.read_bytes())
    approval_path = _inside(root, Path(freeze.approval_path))
    if _sha(approval_path.read_bytes()) != freeze.approval_sha256:
        raise ValueError("submission approval changed after freezing")
    approval = SubmissionApproval.model_validate_json(approval_path.read_bytes())
    _validate_identity(approval)
    inputs = _current_inputs(root)
    for name, files in inputs.items():
        if getattr(approval, name) != files:
            raise ValueError(f"submission review drift: {name}")
    dataset_files = _inventory(root, tuple(Path(item.path) for item in approval.dataset_files))
    if dataset_files != approval.dataset_files:
        raise ValueError("submission review drift: listed datasets")
    expected = _bindings(inputs, dataset_files)
    if approval.bindings != expected or freeze.bindings != expected:
        raise ValueError("submission review drift: binding hashes")
    return freeze, approval


def submission_review_status(
    root: Path, freeze_path: Path = DEFAULT_SUBMISSION_REVIEW
) -> SubmissionReviewStatus:
    """Expose approval only for verified release inputs; missing/drifted records stay explicit."""
    root = root.resolve()
    resolved = _inside(root, freeze_path)
    relative = resolved.relative_to(root).as_posix()
    if not resolved.is_file():
        return SubmissionReviewStatus(
            status="NOT_RECORDED",
            human_approved=False,
            freeze_path=relative,
            detail="No submission review has been recorded for these inputs.",
        )
    try:
        _, approval = validate_submission_review(root, resolved)
    except (OSError, ValueError) as error:
        return SubmissionReviewStatus(
            status="DRIFT" if "drift" in str(error) else "INVALID",
            human_approved=False,
            freeze_path=relative,
            freeze_sha256=_sha(resolved.read_bytes()),
            detail=str(error),
        )
    return SubmissionReviewStatus(
        status="APPROVED",
        human_approved=True,
        reviewers=tuple(reviewer.name for reviewer in approval.reviewers),
        review_date=approval.review_date,
        freeze_path=relative,
        freeze_sha256=_sha(resolved.read_bytes()),
        review_scope=approval.review_scope,
        detail=(
            "User-reported review of the bound release inputs and listed preserved artifacts; "
            "new run results are not automatically reviewed or hypothesis-confirming."
        ),
    )
