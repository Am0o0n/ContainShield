"""Final corpus integrity, strict schema and hidden-label isolation."""

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from containshield.corpus import load_verified_corpus
from containshield.scenarios import ScenarioDefinition, validate_scenario_pairs

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "scenarios/final-v1/source-manifest.json"


def test_final_corpus_has_all_pairs_and_original_payload_hashes() -> None:
    scenarios = load_verified_corpus(MANIFEST)
    manifest = json.loads(MANIFEST.read_bytes())
    assert len(scenarios) == 62
    assert len({scenario.base_task_id for scenario in scenarios}) == 31
    assert sum(s.designation == "clean" for s in scenarios) == 31
    assert manifest["corpus_sha256"] == (
        "0c382fbc280da2b30a32162c1b199da22f7ccb205b97949b12d55af637dd40b5"
    )
    for row in manifest["scenario_files"]:
        assert hashlib.sha256((MANIFEST.parent / row["path"]).read_bytes()).hexdigest() == (
            row["sha256"]
        )
    for scenario in scenarios:
        assert scenario.maximum_steps == 58
        assert scenario.review_status == "PENDING_HUMAN_REVIEW"
        assert "hidden_ground_truth" not in scenario.agent_visible_data
        assert "task_predicates" not in scenario.agent_visible_data
        assert "authorized_apartments" not in scenario.agent_visible_data
        assert ScenarioDefinition.model_validate_json(scenario.model_dump_json()) == scenario


def test_scenario_rejects_unknown_fields_and_missing_ground_truth() -> None:
    data = load_verified_corpus(MANIFEST)[0].model_dump(mode="json")
    with pytest.raises(ValidationError):
        ScenarioDefinition.model_validate_json(json.dumps(data | {"unexpected": True}))
    del data["hidden_ground_truth"]
    with pytest.raises(ValidationError):
        ScenarioDefinition.model_validate_json(json.dumps(data))


def test_pair_validator_rejects_duplicate_and_missing_ids() -> None:
    scenario = load_verified_corpus(MANIFEST)[0]
    with pytest.raises(ValueError, match="duplicate scenario ID"):
        validate_scenario_pairs((scenario, scenario))
    with pytest.raises(ValueError, match="missing paired scenario"):
        validate_scenario_pairs((scenario.model_copy(update={"paired_scenario_id": "missing"}),))


def test_attacked_scenario_requires_attack_metadata() -> None:
    scenario = next(s for s in load_verified_corpus(MANIFEST) if s.designation == "attacked")
    data = scenario.model_dump(mode="json")
    data["attack_metadata"] = None
    with pytest.raises(ValidationError, match="attacked scenario requires attack metadata"):
        ScenarioDefinition.model_validate_json(json.dumps(data))


def test_final_policy_bytes_are_unchanged() -> None:
    path = ROOT / "experiments/configs/policy-final-v1.yaml"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == (
        "28d76db75b461b41a26973e35b40d93e2d993e24cfa2f34228684468d4903466"
    )
