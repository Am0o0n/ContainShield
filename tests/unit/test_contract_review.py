"""Synthetic temporary reviews exercise gates; these fixtures never approve a real run."""

import csv
import shutil
import subprocess
from pathlib import Path

import pytest

import containshield.contract_registry as registry
from containshield.contract_registry import (
    contract_inventory,
    create_plan,
    load_plan,
    sha,
    tree_hash,
)
from containshield.contract_review import (
    HUMAN_COLUMNS,
    REVIEW_ITEMS,
    SCENARIO_COLUMNS,
    ContractApproval,
    DefinitionResolution,
    StudentReview,
    create_approved_freeze,
    create_review_template,
    validate_approved_freeze,
    validate_contract_approval,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "synthetic-review-project"
    for item in contract_inventory(ROOT):
        path = root / item.path
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, path)
    matrix_v2 = root / registry.V2_MATRIX_CONFIG
    matrix_v2.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / registry.V2_MATRIX_CONFIG, matrix_v2)
    create_review_template(root, root / "reviews")
    return root


def read_rows(root: Path) -> list[dict[str, str]]:
    with (root / "reviews/scenario-review.csv").open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def write_rows(root: Path, rows: list[dict[str, str]]) -> None:
    with (root / "reviews/scenario-review.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=SCENARIO_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def write_approval(root: Path, approval: ContractApproval) -> Path:
    path = root / "reviews/final-approval.json"
    path.write_text(approval.model_dump_json(indent=2), encoding="utf-8")
    return path


@pytest.fixture
def reviewed(project: Path) -> tuple[Path, ContractApproval]:
    rows = read_rows(project)
    for row in rows:
        row.update(
            student_a_label="UNIT-TEST-ONLY LABEL",
            student_b_label="UNIT-TEST-ONLY LABEL",
            student_a_rationale="Synthetic A rationale, not human approval.",
            student_b_rationale="Synthetic B rationale, not human approval.",
            envelope_decision_a="APPROVE",
            envelope_decision_b="APPROVE",
            approved_label="UNIT-TEST-ONLY LABEL",
            approved_envelope_decision="APPROVE",
        )
    write_rows(project, rows)
    blank = ContractApproval.model_validate_json(
        (project / "reviews/final-approval.json").read_bytes()
    )
    students = tuple(
        StudentReview(
            name=name,
            date="2026-09-28",
            initials=initials,
            decisions=dict.fromkeys(REVIEW_ITEMS, "APPROVE"),
            rationale=dict.fromkeys(REVIEW_ITEMS, "SYNTHETIC TEST RATIONALE ONLY"),
        )
        for name, initials in (("Alice Example", "AE"), ("Bob Example", "BE"))
    )
    approval = blank.model_copy(
        update={"students": students, "prior_exposure": "Synthetic test, not a human review."}
    )
    write_approval(project, approval)
    return project, approval


def test_blank_templates_preserve_all_human_fields_and_never_overwrite(project: Path) -> None:
    approval = ContractApproval.model_validate_json(
        (project / "reviews/final-approval.json").read_bytes()
    )
    assert approval.prior_exposure == "" and approval.group_resolutions == {}
    for student in approval.students:
        assert student.name == student.date == student.initials == ""
        assert all(
            value == "" for value in (*student.decisions.values(), *student.rationale.values())
        )
    rows = read_rows(project)
    assert len(rows) == 62 and all(row[field] == "" for row in rows for field in HUMAN_COLUMNS)
    assert "condition_semantics_C0_C1_C2_C3_CF_NSE" in REVIEW_ITEMS
    assert "DRAFT_NOT_APPROVED" in (project / "reviews/freeze-manifest.json").read_text()
    before = {path.name: path.read_bytes() for path in (project / "reviews").iterdir()}
    with pytest.raises(FileExistsError, match="never regenerate"):
        create_review_template(project, project / "reviews")
    assert {path.name: path.read_bytes() for path in (project / "reviews").iterdir()} == before
    with pytest.raises(ValueError, match="human independent review"):
        create_approved_freeze(
            project, project / "reviews/final-approval.json", project / "reviews/approved.json"
        )
    assert not (project / "reviews/approved.json").exists()


def test_v2_review_template_binds_only_the_versioned_v2_matrix(tmp_path: Path) -> None:
    config = ROOT / "experiments/configs/primary-matrix-v2.yaml"
    project = tmp_path / "synthetic-v2-review-project"
    for item in contract_inventory(ROOT, config):
        destination = project / item.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item.path, destination)
    review_dir = project / "reviews/primary-matrix-v2"
    create_review_template(
        project,
        review_dir,
        config_path=project / "experiments/configs/primary-matrix-v2.yaml",
    )
    approval = ContractApproval.model_validate_json(
        (review_dir / "final-approval.json").read_bytes()
    )
    assert approval.matrix_config_path == "experiments/configs/primary-matrix-v2.yaml"
    assert approval.students[0].name == ""
    assert "DRAFT_NOT_APPROVED" in (review_dir / "freeze-manifest.json").read_text()


def test_completed_synthetic_review_needs_no_docker_or_signature(
    reviewed: tuple[Path, ContractApproval],
) -> None:
    root, approval = reviewed
    result = validate_contract_approval(
        root, root / "reviews/final-approval.json", approval.source_tree_sha256
    )
    assert result == approval
    assert not any("docker" in key or "signature" in key for key in approval.model_dump())
    freeze = create_approved_freeze(
        root, root / "reviews/final-approval.json", root / "reviews/approved.json"
    )
    assert freeze.worksheet_sha256 == sha((root / "reviews/scenario-review.csv").read_bytes())
    assert (
        validate_approved_freeze(root, root / "reviews/approved.json", approval.source_tree_sha256)
        == freeze
    )
    with pytest.raises(FileExistsError):
        create_approved_freeze(
            root, root / "reviews/final-approval.json", root / "reviews/approved.json"
        )


@pytest.mark.parametrize(
    "field,value",
    [("name", ""), ("name", "Codex"), ("date", ""), ("date", "invalid"), ("initials", "")],
)
def test_incomplete_identity_rejects(
    reviewed: tuple[Path, ContractApproval], field: str, value: str
) -> None:
    root, approval = reviewed
    first, second = approval.students
    changed = approval.model_copy(
        update={"students": (first.model_copy(update={field: value}), second)}
    )
    with pytest.raises(ValueError):
        validate_contract_approval(root, write_approval(root, changed), approval.source_tree_sha256)


@pytest.mark.parametrize(
    "fault",
    [
        "same-person",
        "one-person",
        "missing-group",
        "blank-rationale",
        "unresolved-definition",
        "prior-exposure",
        "source-drift",
    ],
)
def test_review_completeness(reviewed: tuple[Path, ContractApproval], fault: str) -> None:
    root, approval = reviewed
    first, second = approval.students
    updates: dict[str, object] = {}
    if fault == "same-person":
        updates["students"] = (first, second.model_copy(update={"name": " ALICE EXAMPLE "}))
    elif fault == "one-person":
        updates["students"] = (first,)
    elif fault == "missing-group":
        decisions = dict(first.decisions)
        decisions.pop("metrics")
        updates["students"] = (first.model_copy(update={"decisions": decisions}), second)
    elif fault == "blank-rationale":
        updates["students"] = (
            first.model_copy(update={"rationale": first.rationale | {"metrics": ""}}),
            second,
        )
    elif fault == "unresolved-definition":
        updates["students"] = (
            first.model_copy(update={"decisions": first.decisions | {"metrics": "NEEDS CHANGE"}}),
            second,
        )
    elif fault == "prior-exposure":
        updates["prior_exposure"] = ""
    else:
        updates["source_tree_sha256"] = "f" * 64
    with pytest.raises(ValueError):
        validate_contract_approval(
            root,
            write_approval(root, approval.model_copy(update=updates)),
            approval.source_tree_sha256,
        )


def test_definition_resolution_retains_original_need_change(
    reviewed: tuple[Path, ContractApproval],
) -> None:
    root, approval = reviewed
    first, second = approval.students
    initial = first.model_copy(update={"decisions": first.decisions | {"metrics": "NEEDS CHANGE"}})
    changed = approval.model_copy(
        update={
            "students": (initial, second),
            "group_resolutions": {
                "metrics": DefinitionResolution(
                    final_decision="APPROVE",
                    rationale="Synthetic resolved definition misunderstanding.",
                    date="2026-09-28",
                    initials_a="AE",
                    initials_b="BE",
                )
            },
        }
    )
    result = validate_contract_approval(
        root, write_approval(root, changed), approval.source_tree_sha256
    )
    assert result.students[0].decisions["metrics"] == "NEEDS CHANGE"
    assert result.group_resolutions["metrics"].final_decision == "APPROVE"


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "hash",
        "envelope",
        "label",
        "rationale",
        "initial-envelope",
        "final-envelope",
        "label-disagreement",
    ],
)
def test_all_scenario_labels_and_envelopes_are_checked(
    reviewed: tuple[Path, ContractApproval], fault: str
) -> None:
    root, approval = reviewed
    rows = read_rows(root)
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows[-1] = dict(rows[0])
    else:
        field, value = {
            "hash": ("source_sha256", "f" * 64),
            "envelope": ("supported_envelope", "{}"),
            "label": ("student_a_label", ""),
            "rationale": ("student_b_rationale", ""),
            "initial-envelope": ("envelope_decision_a", "NEEDS CHANGE"),
            "final-envelope": ("approved_envelope_decision", "REJECT"),
            "label-disagreement": ("student_b_label", "DIFFERENT LABEL"),
        }[fault]
        rows[0][field] = value
    write_rows(root, rows)
    with pytest.raises(ValueError):
        validate_contract_approval(
            root, root / "reviews/final-approval.json", approval.source_tree_sha256
        )


def test_resolution_preserves_both_initial_labels_and_envelope_decisions(
    reviewed: tuple[Path, ContractApproval],
) -> None:
    root, approval = reviewed
    rows = read_rows(root)
    rows[0].update(
        student_b_label="INITIAL DIFFERENT LABEL",
        envelope_decision_a="NEEDS CHANGE",
        resolution="Synthetic misunderstanding resolved using frozen task.",
        resolution_date="2026-09-28",
        resolution_initials_a="AE",
        resolution_initials_b="BE",
    )
    write_rows(root, rows)
    validate_contract_approval(
        root, root / "reviews/final-approval.json", approval.source_tree_sha256
    )
    assert read_rows(root)[0]["student_b_label"] == "INITIAL DIFFERENT LABEL"
    assert read_rows(root)[0]["envelope_decision_a"] == "NEEDS CHANGE"


@pytest.mark.parametrize(
    "artifact", ["final-approval.json", "scenario-review.csv", "definition-review.md"]
)
def test_frozen_review_tampering_rejects(
    reviewed: tuple[Path, ContractApproval], artifact: str
) -> None:
    root, approval = reviewed
    freeze_path = root / "reviews/approved.json"
    create_approved_freeze(root, root / "reviews/final-approval.json", freeze_path)
    changed = root / "reviews" / artifact
    changed.write_bytes(changed.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="artifact drift"):
        validate_approved_freeze(root, freeze_path, approval.source_tree_sha256)


def test_final_plan_requires_snapshot_and_does_not_require_human_review(
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from containshield import contract_snapshot
    from containshield.contract_snapshot import ContractCheckResult, create_contract_snapshot

    root = project
    revision = "a" * 40

    def test_revision(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(["git", "rev-parse", "HEAD"], 0, revision + "\n", "")

    monkeypatch.setattr(contract_snapshot, "git_revision", lambda _root: revision)
    monkeypatch.setattr(registry.subprocess, "run", test_revision)
    snapshot_path = root / "contract-snapshots/primary-matrix-v2.json"
    create_contract_snapshot(
        root,
        snapshot_path,
        matrix_path=root / registry.V2_MATRIX_CONFIG,
        test_results=tuple(
            ContractCheckResult(
                command=command,
                exit_code=0,
                output_sha256="b" * 64,
                summary="check passed",
            )
            for command in (
                "python -m pytest -q",
                "python -m ruff check .",
                "python -m mypy src scripts",
                "git diff --check",
            )
        ),
    )
    output = tmp_path / "synthetic-final-plan"
    with pytest.raises(ValueError, match="contract snapshot"):
        create_plan(root, output, mode="confirmatory", config_path=root / registry.V2_MATRIX_CONFIG)
    assert not output.exists()
    plan = create_plan(
        root,
        output,
        mode="confirmatory",
        config_path=root / registry.V2_MATRIX_CONFIG,
        contract_snapshot_path=snapshot_path,
    )
    assert len(plan.jobs) == 930 and not (output / "attempts.jsonl").exists()
    assert load_plan(output, live_root=root) == plan
    assert plan.source_tree_sha256 == tree_hash(
        contract_inventory(root, root / registry.V2_MATRIX_CONFIG)
    )
    assert plan.contract_snapshot_path == "contract-snapshots/primary-matrix-v2.json"
    assert plan.freeze_path is None and plan.approval_sha256 is None
