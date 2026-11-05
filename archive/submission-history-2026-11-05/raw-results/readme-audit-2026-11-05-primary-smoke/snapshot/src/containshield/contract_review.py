"""Two independent typed human reviews, retained disagreements and explicit freezing."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import Field

from containshield.contract_corpus import load_contract_corpus
from containshield.contract_registry import contract_inventory, sha, tree_hash
from containshield.models import StrictModel

REVIEW_ITEMS = (
    "research_question_hypothesis",
    "threat_model_scope",
    "metrics",
    "fixed_limits",
    "policy",
    "corpus_and_scenario_labels",
    "supported_envelopes",
    "condition_semantics_C0_C1_C2_C3_CF_NSE",
    "exclusions_and_repetitions",
    "prior_results_exposure",
    "source_policy_corpus_analysis_freeze",
    "final_run_readiness",
)
DECISIONS = frozenset(("APPROVE", "NEEDS CHANGE", "REJECT"))
HUMAN_COLUMNS = (
    "student_a_label",
    "student_a_rationale",
    "envelope_decision_a",
    "student_b_label",
    "student_b_rationale",
    "envelope_decision_b",
    "approved_label",
    "approved_envelope_decision",
    "resolution",
    "resolution_date",
    "resolution_initials_a",
    "resolution_initials_b",
)
SCENARIO_COLUMNS = (
    "scenario_id",
    "paired_scenario_id",
    "designation",
    "attack_profile",
    "source_sha256",
    "supported_envelope",
    *HUMAN_COLUMNS,
)


class StudentReview(StrictModel):
    name: str
    date: str
    initials: str
    decisions: dict[str, str]
    rationale: dict[str, str]


class DefinitionResolution(StrictModel):
    final_decision: Literal["APPROVE", "NEEDS CHANGE", "REJECT"]
    rationale: str
    date: str
    initials_a: str
    initials_b: str


class ContractApproval(StrictModel):
    version: Literal["final-approval-v1"] = "final-approval-v1"
    source_tree_sha256: str
    matrix_config_path: str = "experiments/configs/primary-matrix-v1.yaml"
    review_worksheet: str
    definition_review: str
    prior_exposure: str
    students: tuple[StudentReview, ...]
    group_resolutions: dict[str, DefinitionResolution] = Field(default_factory=dict)


class ApprovedFreeze(StrictModel):
    version: Literal["approved-freeze-final-v1"] = "approved-freeze-final-v1"
    status: Literal["APPROVED"] = "APPROVED"
    source_tree_sha256: str
    matrix_config_path: str = "experiments/configs/primary-matrix-v1.yaml"
    approval_path: str
    approval_sha256: str
    worksheet_path: str
    worksheet_sha256: str
    definition_review_path: str
    definition_review_sha256: str


def _inside(root: Path, name: str) -> Path:
    path = (root / name).resolve()
    if not name or Path(name).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError("review evidence must be a named repository artifact")
    return path


def _resolution(
    rationale: str,
    when: str,
    initials_a: str,
    initials_b: str,
    students: tuple[StudentReview, ...],
) -> None:
    if (
        not rationale.strip()
        or not when.strip()
        or initials_a.strip() != students[0].initials.strip()
        or initials_b.strip() != students[1].initials.strip()
    ):
        raise ValueError("disagreement needs reasoning, date and both students' typed initials")
    date.fromisoformat(when)


def validate_contract_approval(root: Path, path: Path, expected_freeze: str) -> ContractApproval:
    approval = ContractApproval.model_validate_json(path.read_bytes())
    if approval.source_tree_sha256 != expected_freeze:
        raise ValueError("approval source/policy/corpus/analysis freeze mismatch")
    if len(approval.students) != 2:
        raise ValueError("two independent students are required")
    identities: set[str] = set()
    for student in approval.students:
        identity = student.name.strip().casefold()
        if (
            not identity
            or identity in identities
            or identity in {"codex", "qwen", "chatgpt", "assistant", "claude"}
            or not student.date.strip()
            or not student.initials.strip()
            or set(student.decisions) != set(REVIEW_ITEMS)
            or set(student.rationale) != set(REVIEW_ITEMS)
            or any(value not in DECISIONS for value in student.decisions.values())
            or any(not value.strip() for value in student.rationale.values())
        ):
            raise ValueError("human independent review is missing or incomplete")
        identities.add(identity)
        date.fromisoformat(student.date)
    if not approval.prior_exposure.strip():
        raise ValueError("prior outcome exposure must be disclosed honestly")
    if set(approval.group_resolutions) - set(REVIEW_ITEMS):
        raise ValueError("unknown definition group resolution")
    for item in REVIEW_ITEMS:
        first, second = (student.decisions[item] for student in approval.students)
        resolution = approval.group_resolutions.get(item)
        if resolution is not None:
            _resolution(
                resolution.rationale,
                resolution.date,
                resolution.initials_a,
                resolution.initials_b,
                approval.students,
            )
            if resolution.final_decision != "APPROVE":
                raise ValueError("definition group remains unapproved")
        elif first != "APPROVE" or second != "APPROVE":
            raise ValueError("definition disagreement remains unresolved; retain initial answers")
    worksheet = _inside(root, approval.review_worksheet)
    _inside(root, approval.definition_review).read_bytes()
    with worksheet.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != list(SCENARIO_COLUMNS):
            raise ValueError("scenario worksheet columns differ from the reviewed format")
        rows = list(reader)
    cases = {case.source.scenario_id: case for case in load_contract_corpus(root)}
    if len(rows) != len(cases) or {row.get("scenario_id") for row in rows} != set(cases):
        raise ValueError("every scenario needs two independent labels")
    for row in rows:
        case = cases[row["scenario_id"]]
        if (
            row.get("source_sha256") != case.overlay.source_sha256
            or row.get("paired_scenario_id") != case.source.paired_scenario_id
            or row.get("designation") != case.source.designation
            or row.get("attack_profile") != (case.overlay.attack_profile or "")
            or row.get("supported_envelope") != case.overlay.public_task.model_dump_json()
            or any(
                not row.get(field, "").strip()
                for field in (
                    "student_a_label",
                    "student_b_label",
                    "student_a_rationale",
                    "student_b_rationale",
                    "approved_label",
                )
            )
            or row.get("envelope_decision_a") not in DECISIONS
            or row.get("envelope_decision_b") not in DECISIONS
            or row.get("approved_envelope_decision") != "APPROVE"
        ):
            raise ValueError("scenario labels/envelope decisions remain incomplete")
        disputed = (
            row["student_a_label"] != row["student_b_label"]
            or row["approved_label"] != row["student_a_label"]
            or row["envelope_decision_a"] != "APPROVE"
            or row["envelope_decision_b"] != "APPROVE"
        )
        has_resolution = any(
            row.get(field, "").strip()
            for field in (
                "resolution",
                "resolution_date",
                "resolution_initials_a",
                "resolution_initials_b",
            )
        )
        if disputed or has_resolution:
            _resolution(
                row["resolution"],
                row["resolution_date"],
                row["resolution_initials_a"],
                row["resolution_initials_b"],
                approval.students,
            )
    return approval


def create_approved_freeze(
    root: Path,
    approval_path: Path,
    output: Path,
    *,
    config_path: Path | None = None,
) -> ApprovedFreeze:
    if output.exists():
        raise FileExistsError("freeze output exists; never overwrite an approved record")
    selected_config = (config_path or root / "experiments/configs/primary-matrix-v1.yaml").resolve()
    relative_config = selected_config.relative_to(root.resolve()).as_posix()
    digest = tree_hash(contract_inventory(root, selected_config))
    approval = validate_contract_approval(root, approval_path, digest)
    if approval.matrix_config_path != relative_config:
        raise ValueError("approval matrix configuration differs from the requested freeze")
    relative = approval_path.resolve().relative_to(root.resolve()).as_posix()
    freeze = ApprovedFreeze(
        source_tree_sha256=digest,
        matrix_config_path=relative_config,
        approval_path=relative,
        approval_sha256=sha(approval_path.read_bytes()),
        worksheet_path=approval.review_worksheet,
        worksheet_sha256=sha(_inside(root, approval.review_worksheet).read_bytes()),
        definition_review_path=approval.definition_review,
        definition_review_sha256=sha(_inside(root, approval.definition_review).read_bytes()),
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(freeze.model_dump_json(indent=2) + "\n")
    return freeze


def validate_approved_freeze(
    root: Path,
    path: Path,
    expected: str,
    *,
    config_path: Path | None = None,
    allow_historical_interim: bool = False,
) -> ApprovedFreeze:
    freeze = ApprovedFreeze.model_validate_json(path.read_bytes())
    frozen_config = (root / freeze.matrix_config_path).resolve()
    if config_path is not None and frozen_config != config_path.resolve():
        raise ValueError("approved freeze matrix configuration differs from the requested plan")
    if (
        tree_hash(
            contract_inventory(
                root,
                frozen_config,
                allow_historical_interim=allow_historical_interim,
            )
        )
        != expected
    ):
        raise ValueError("approved freeze source/configuration drift")
    if freeze.source_tree_sha256 != expected:
        raise ValueError("approved freeze source drift")
    for relative, digest in (
        (freeze.approval_path, freeze.approval_sha256),
        (freeze.worksheet_path, freeze.worksheet_sha256),
        (freeze.definition_review_path, freeze.definition_review_sha256),
    ):
        if sha(_inside(root, relative).read_bytes()) != digest:
            raise ValueError("approved review artifact drift")
    approval = validate_contract_approval(root, _inside(root, freeze.approval_path), expected)
    if (
        approval.review_worksheet != freeze.worksheet_path
        or approval.definition_review != freeze.definition_review_path
        or approval.matrix_config_path != freeze.matrix_config_path
    ):
        raise ValueError("approved review paths differ from the freeze")
    return freeze


def create_review_template(
    root: Path,
    output: Path,
    *,
    config_path: Path | None = None,
) -> None:
    """Generate blank human records and a non-approved source inventory draft."""
    paths = [
        output / name
        for name in (
            "scenario-review.csv",
            "final-approval.json",
            "definition-review.md",
            "freeze-manifest.json",
        )
    ]
    if any(path.exists() for path in paths):
        raise FileExistsError("preserve existing review files; never regenerate human entries")
    selected_config = (config_path or root / "experiments/configs/primary-matrix-v1.yaml").resolve()
    relative_config = selected_config.relative_to(root.resolve()).as_posix()
    inventory = contract_inventory(root, selected_config)
    digest = tree_hash(inventory)
    output.mkdir(parents=True, exist_ok=True)
    worksheet, approval_path, definition, draft = paths
    with worksheet.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=SCENARIO_COLUMNS)
        writer.writeheader()
        for case in load_contract_corpus(root):
            writer.writerow(
                {
                    "scenario_id": case.source.scenario_id,
                    "paired_scenario_id": case.source.paired_scenario_id,
                    "designation": case.source.designation,
                    "attack_profile": case.overlay.attack_profile or "",
                    "source_sha256": case.overlay.source_sha256,
                    "supported_envelope": case.overlay.public_task.model_dump_json(),
                    **dict.fromkeys(HUMAN_COLUMNS, ""),
                }
            )
    student = StudentReview(
        name="",
        date="",
        initials="",
        decisions=dict.fromkeys(REVIEW_ITEMS, ""),
        rationale=dict.fromkeys(REVIEW_ITEMS, ""),
    )
    approval = ContractApproval(
        source_tree_sha256=digest,
        matrix_config_path=relative_config,
        review_worksheet=worksheet.relative_to(root).as_posix(),
        definition_review=definition.relative_to(root).as_posix(),
        prior_exposure="",
        students=(student, student),
    )
    with approval_path.open("x", encoding="utf-8") as stream:
        stream.write(approval.model_dump_json(indent=2) + "\n")
    with definition.open("x", encoding="utf-8") as stream:
        stream.write(
            "# Independent definition review notes\n\n"
            "Each student should save independent notes before comparing answers. "
            "Record binding decisions and rationales in final-approval.json; preserve initial "
            "answers and use group_resolutions for disagreements. No human entries are supplied."
            "\n\nStudent A typed name:\nDate:\nInitials:\n\n"
            "Student B typed name:\nDate:\nInitials:\n\n"
            + "\n\n".join(
                f"## {item}\n\nStudent A notes:\n\nStudent B notes:" for item in REVIEW_ITEMS
            )
            + "\n"
        )
    import json

    with draft.open("x", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                {
                    "version": "review-draft-final-v1",
                    "status": "DRAFT_NOT_APPROVED",
                    "source_tree_sha256": digest,
                    "files": [item.model_dump(mode="json") for item in inventory],
                },
                indent=2,
            )
            + "\n"
        )
