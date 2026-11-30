from __future__ import annotations

import hashlib
import json
from datetime import datetime as DateTime
from pathlib import Path

import pytest

from containshield.contract_corpus import CONTRACT_POLICY, load_contract_corpus
from containshield.contract_runner import run_contract_episode
from containshield.rl.actions import derive_compact_action_catalogue
from containshield.rl.q_learning import TabularQLearning
from scripts import run_q_learning_compact as runner

ROOT = Path(__file__).resolve().parents[2]


def test_saved_episode_loader_accepts_json_arrays_for_tuple_fields(tmp_path: Path) -> None:
    case = next(
        item
        for item in load_contract_corpus(ROOT)
        if item.source.scenario_id == "normal-01-clean"
    )
    episode = run_contract_episode(
        case,
        "C0",
        case.overlay.seeds[0],
        ROOT / CONTRACT_POLICY,
        run_id="saved-json-round-trip",
    )
    saved_episode = json.loads(episode.model_dump_json())
    raw_path = tmp_path / "episodes.jsonl"
    raw_path.write_text(
        json.dumps(
            {
                "trial_id": "preserved-trial",
                "phase": "training",
                "episode": saved_episode,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    loaded = runner._load_episode_rows(raw_path, "preserved-trial")

    assert loaded == [("training", episode)]


def test_predeclared_runner_config_matches_compact_catalogue_and_r1() -> None:
    config = runner._read_config()

    runner._study_config_checks(config)

    assert len(derive_compact_action_catalogue()) == 110


def test_compact_checkpoint_round_trip_preserves_exact_q_table_hash() -> None:
    catalogue = derive_compact_action_catalogue()
    learner = TabularQLearning(catalogue, seed=3)
    state = ("COLD", "LOW", "HIGH", True, False, "EARLY", "NONE", "A", "NONE", "EMPTY", "EMPTY")
    learner.update(state, 7, 1.25, state, terminal=True)
    payload = {
        "state_schema_version": "compact-v1",
        "action_catalogue_size": len(catalogue),
        "total_q_update_count": learner.update_count,
        "q_table_sha256": learner.hash_table(),
        "q_table": [
            {
                "state": runner._json_value(key),
                "actions": {str(index): value for index, value in values.items()},
            }
            for key, values in learner.q_table.items()
        ],
    }

    restored = TabularQLearning(catalogue, seed=9)
    runner._restore_compact_checkpoint(restored, payload)

    assert restored.hash_table() == learner.hash_table()
    assert restored.update_count == learner.update_count


def test_compact_checkpoint_restore_rejects_hash_mismatch() -> None:
    learner = TabularQLearning(derive_compact_action_catalogue())
    with pytest.raises(ValueError, match="hash does not verify"):
        runner._restore_compact_checkpoint(
            learner,
            {
                "state_schema_version": "compact-v1",
                "action_catalogue_size": len(learner.action_catalogue),
                "total_q_update_count": 0,
                "q_table_sha256": "0" * 64,
                "q_table": [],
            },
        )


def test_attempt_storage_seals_artifacts_and_refuses_existing_destination(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    study = tmp_path / "analysis" / "q-learning-emergence-study"
    study.mkdir(parents=True)
    (study / "trial-ledger.csv").write_text("trial_id\n", encoding="utf-8")
    input_path = tmp_path / "input.yaml"
    input_path.write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "STUDY", study)
    monkeypatch.setattr(runner, "ATTEMPTS", study / "attempts")
    monkeypatch.setattr(
        runner,
        "PROTECTED_BASELINE_PATH",
        study / "protected-artifacts.json",
    )
    monkeypatch.setattr(runner, "HISTORICAL_LEDGER_PREFIX_LENGTH", 0)
    monkeypatch.setattr(
        runner,
        "HISTORICAL_LEDGER_PREFIX_HASH",
        hashlib.sha256(b"").hexdigest(),
    )
    monkeypatch.setattr(runner, "_input_paths", lambda _phase: [input_path])

    class FixedDateTime(DateTime):
        @classmethod
        def now(cls, tz: object = None) -> DateTime:
            return DateTime(2026, 1, 2, 3, 4, 5, 6, tzinfo=tz)  # type: ignore[arg-type]

    monkeypatch.setattr(runner, "datetime", FixedDateTime)
    attempt = runner._begin_attempt(
        logical_trial_id="TEST-COMPACT",
        phase="test",
        resolved_config={"value": 1},
        hypothesis="test",
        condition="C0",
    )
    (attempt.directory / "metrics.json").write_text('{"ok":true}\n', encoding="utf-8")
    runner._finalize_attempt(
        attempt,
        status="COMPLETED",
        stop_reason="test complete",
    )
    manifest_path = attempt.directory / "artifact-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifact_hash = manifest["artifacts"]["metrics.json"]
    assert artifact_hash == hashlib.sha256(
        (attempt.directory / "metrics.json").read_bytes()
    ).hexdigest()
    sealed_manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()

    with pytest.raises(FileExistsError):
        runner._begin_attempt(
            logical_trial_id="TEST-COMPACT",
            phase="test",
            resolved_config={"value": 1},
            hypothesis="test",
            condition="C0",
        )
    assert hashlib.sha256(manifest_path.read_bytes()).hexdigest() == sealed_manifest_hash
