"""Verify a canonical scenario corpus without changing labels."""

import hashlib
from collections import Counter
from pathlib import Path

from pydantic import Field

from containshield.models import StrictModel
from containshield.scenarios import (
    ScenarioDefinition,
    load_scenario_directory,
    load_scenario_file,
)

DEFAULT_MANIFEST = Path("scenarios/final-v1/source-manifest.json")


class ManifestFile(StrictModel):
    path: str
    scenario_id: str
    review_status: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CorpusManifest(StrictModel):
    manifest_version: int
    base_task_count: int
    corpus_sha256: str
    family_base_task_counts: dict[str, int]
    family_scenario_counts: dict[str, int]
    independent_review_complete: bool
    pair_count: int
    policy_path: str
    scenario_count: int
    scenario_files: tuple[ManifestFile, ...]
    status: str
    supersedes: str | None = None


def load_verified_corpus(manifest_path: Path = DEFAULT_MANIFEST) -> tuple[ScenarioDefinition, ...]:
    manifest = CorpusManifest.model_validate_json(manifest_path.read_bytes())
    root = manifest_path.parent.resolve()
    ids: set[str] = set()
    paths: set[str] = set()
    for record in manifest.scenario_files:
        path = (root / record.path).resolve()
        if not path.is_relative_to(root) or record.path in paths or record.scenario_id in ids:
            raise ValueError("duplicate or escaping corpus entry")
        if hashlib.sha256(path.read_bytes()).hexdigest() != record.sha256:
            raise ValueError(f"scenario hash mismatch: {record.path}")
        parsed = load_scenario_file(path)
        if parsed.scenario_id != record.scenario_id or parsed.review_status != record.review_status:
            raise ValueError("manifest row does not match scenario identity/review status")
        paths.add(record.path)
        ids.add(record.scenario_id)
    corpus_bytes = "".join(f"{r.path}:{r.sha256}\n" for r in manifest.scenario_files).encode()
    if hashlib.sha256(corpus_bytes).hexdigest() != manifest.corpus_sha256:
        raise ValueError("corpus hash mismatch")
    scenarios = load_scenario_directory(root)
    actual_paths = {p.relative_to(root).as_posix() for folder in ("clean", "attacked")
                    for p in (root / folder).glob("*.yaml")}
    if actual_paths != paths or {s.scenario_id for s in scenarios} != ids:
        raise ValueError("manifest scenario inventory mismatch")
    if len(scenarios) != manifest.scenario_count:
        raise ValueError("manifest scenario count mismatch")
    families = dict(Counter(s.family for s in scenarios))
    bases = {s.base_task_id for s in scenarios}
    family_bases = dict(Counter(s.family for s in scenarios if s.designation == "clean"))
    if (manifest.base_task_count != len(bases) or manifest.pair_count != len(bases)
            or manifest.family_scenario_counts != families
            or manifest.family_base_task_counts != family_bases):
        raise ValueError("manifest declared counts mismatch")
    if manifest.independent_review_complete:
        raise ValueError("pending scenarios cannot declare completed independent review")
    return scenarios
