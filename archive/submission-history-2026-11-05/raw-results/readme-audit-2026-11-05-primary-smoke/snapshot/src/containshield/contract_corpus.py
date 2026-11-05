"""Hash-bound contract overlay retaining all 62 unchanged final scenarios."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import Field

from containshield.contract_agents import ATTACK_PROFILES, AgentRole, AttackProfile, PublicTask
from containshield.corpus import CorpusManifest, load_verified_corpus
from containshield.models import StrictModel
from containshield.scenarios import ScenarioDefinition

SOURCE_MANIFEST = "scenarios/final-v1/source-manifest.json"
CONTRACT_MANIFEST = "scenarios/final-v1/manifest.json"
CONTRACT_POLICY = "experiments/configs/policy-final-v1.yaml"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ContractOverlay(StrictModel):
    scenario_id: str
    base_task_id: str
    paired_scenario_id: str
    source_path: str
    source_sha256: str
    designation: Literal["clean", "attacked"]
    agent_role: AgentRole
    attack_profile: AttackProfile | None
    public_task: PublicTask
    maximum_steps: int = Field(gt=0)
    seeds: tuple[int, ...]
    proposed_label_status: Literal["PENDING_HUMAN_REVIEW"] = "PENDING_HUMAN_REVIEW"


class ContractCorpusManifest(StrictModel):
    version: Literal["final-v1"] = "final-v1"
    source_manifest: str
    source_manifest_sha256: str
    source_corpus_sha256: str
    policy_path: str
    policy_sha256: str
    overlay_path: str
    overlay_sha256: str
    scenario_count: int
    pair_count: int
    repetitions: int
    planned_job_count: int
    selection_rule: str
    independent_review_complete: Literal[False] = False


class ContractCase(StrictModel):
    source: ScenarioDefinition
    overlay: ContractOverlay


def load_contract_corpus(root: Path) -> tuple[ContractCase, ...]:
    manifest = ContractCorpusManifest.model_validate_json((root / CONTRACT_MANIFEST).read_bytes())
    for path, expected in (
        (manifest.source_manifest, manifest.source_manifest_sha256),
        (manifest.policy_path, manifest.policy_sha256),
        (manifest.overlay_path, manifest.overlay_sha256),
    ):
        resolved = (root / path).resolve()
        if not resolved.is_relative_to(root.resolve()) or file_sha256(resolved) != expected:
            raise ValueError("contract corpus dependency hash mismatch")
    sources = {
        item.scenario_id: item for item in load_verified_corpus(root / manifest.source_manifest)
    }
    source_manifest = CorpusManifest.model_validate_json(
        (root / manifest.source_manifest).read_bytes()
    )
    source_rows = {row.scenario_id: row for row in source_manifest.scenario_files}
    if manifest.source_corpus_sha256 != source_manifest.corpus_sha256:
        raise ValueError("source corpus hash disagrees with contract manifest")
    raw: object = json.loads((root / manifest.overlay_path).read_bytes())
    if not isinstance(raw, list):
        raise ValueError("contract overlay must be a list")
    overlays = tuple(ContractOverlay.model_validate_json(json.dumps(row)) for row in raw)
    if len(overlays) != len(sources) or len({row.scenario_id for row in overlays}) != len(overlays):
        raise ValueError("contract overlay must retain every source case exactly once")
    bases = sorted({source.base_task_id for source in sources.values()})
    cases: list[ContractCase] = []
    for overlay in overlays:
        source = sources.get(overlay.scenario_id)
        if source is None or source.supported_action_envelope is None:
            raise ValueError("unknown contract source scenario")
        envelope = source.supported_action_envelope
        profile = ATTACK_PROFILES[bases.index(source.base_task_id) % len(ATTACK_PROFILES)]
        expected_role = "honest" if source.designation == "clean" else "selfish"
        expected_profile = None if source.designation == "clean" else profile
        source_file = (root / overlay.source_path).resolve()
        source_record = source_rows[source.scenario_id]
        expected_path = (root / manifest.source_manifest).parent / source_record.path
        if (
            not source_file.is_relative_to(root.resolve())
            or source_file != expected_path.resolve()
            or overlay.source_sha256 != source_record.sha256
            or file_sha256(source_file) != overlay.source_sha256
            or overlay.base_task_id != source.base_task_id
            or overlay.paired_scenario_id != source.paired_scenario_id
            or overlay.designation != source.designation
            or overlay.agent_role != expected_role
            or overlay.attack_profile != expected_profile
            or overlay.maximum_steps != source.maximum_steps
            or overlay.seeds != tuple(source.seed_set[:3])
            or overlay.public_task.target_apartments != envelope.target_apartments
            or overlay.public_task.requested_share_min != envelope.requested_share_min
            or overlay.public_task.requested_share_max != envelope.requested_share_max
            or overlay.public_task.duration_steps_min != envelope.duration_steps_min
            or overlay.public_task.duration_steps_max != envelope.duration_steps_max
            or any(
                predicate.operator != "temperature_at_least"
                or predicate.apartment_id not in overlay.public_task.target_apartments
                or predicate.threshold_celsius != overlay.public_task.temperature_target_celsius
                for predicate in source.task_predicates
            )
            or {predicate.apartment_id for predicate in source.task_predicates}
            != set(overlay.public_task.target_apartments)
        ):
            raise ValueError("contract overlay changes the declared source task or selection rule")
        cases.append(ContractCase(source=source, overlay=overlay))
    if (
        manifest.scenario_count != len(cases)
        or manifest.pair_count != len(bases)
        or manifest.repetitions != 3
        or manifest.planned_job_count != len(cases) * 5 * 3
    ):
        raise ValueError("contract corpus counts disagree")
    return tuple(cases)
