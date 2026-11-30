#!/usr/bin/env python3
"""Run immutable compact-R1 correction, diagnostic, training, and validation attempts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import platform
import re
import sys
import traceback
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict, dataclass, is_dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import perf_counter
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import yaml  # type: ignore[import-untyped]

from containshield.configuration import load_runner_configuration
from containshield.contract_analysis import score_episode
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase, load_contract_corpus
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.contract_security import C2_PUBLIC_REASON_CODES
from containshield.models import ApartmentId
from containshield.rl.actions_v5 import (
    ActionCatalogue,
    derive_action_catalogue,
    derive_compact_action_catalogue,
)
from containshield.rl.environment_v5 import RLContractAgent
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from containshield.rl.rewards import REWARD_VARIANTS
from containshield.rl.state_v6 import group_public_reason_family

ROOT = Path(__file__).resolve().parents[1]
STUDY = ROOT / "analysis" / "q-learning-emergence-study"
ATTEMPTS = STUDY / "attempts"
CONFIG_PATH = ROOT / "experiments" / "configs" / "q-learning-compact-r5-v1.yaml"
POLICY_PATH = ROOT / CONTRACT_POLICY
ORIGINAL_C0_TRIAL = "qlearn-c0-r0-e1-20261110T150135Z"
ORIGINAL_C2_TRIAL = "qlearn-c2-r0-c2e1-v1-20261110"

PROTECTED_BASELINE_PATH = STUDY / "protected-artifacts.json"
HISTORICAL_LEDGER_PREFIX_LENGTH = 5329
HISTORICAL_LEDGER_PREFIX_HASH = (
    "e3d9aa3a3f137db6eced7073bf16bd28"
    "b0ba2cae620313e75047ec61c771df0b"
)

ATTEMPT_FILES = (
    "resolved-config.json",
    "command.txt",
    "environment.json",
    "source-and-input-hashes.json",
    "training-episodes.jsonl",
    "validation-episodes.jsonl",
    "request-results.csv",
    "training-curve.csv",
    "metrics.json",
    "checkpoint.json",
    "checkpoint.sha256",
    "stdout.log",
    "stderr.log",
    "diagnosis.md",
)

@dataclass(slots=True)
class Attempt:
    logical_trial_id: str
    attempt_id: str
    phase: str
    directory: Path
    config: dict[str, Any]
    preexisting_attempts: dict[str, str]
    append_prefixes: dict[str, tuple[int, str]]


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_value(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return _json_value(asdict(value))
    if isinstance(value, tuple | list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, set | frozenset):
        return [_json_value(item) for item in sorted(value, key=repr)]
    return value


def _write_json(path: Path, payload: object) -> None:
    path.write_text(
        json.dumps(_json_value(payload), indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _append_jsonl(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(_json_value(payload), sort_keys=True, separators=(",", ":"), allow_nan=False)
        )
        handle.write("\n")


def _append_csv(path: Path, fields: list[str], payload: dict[str, object]) -> None:
    exists = path.exists()
    if exists and path.stat().st_size:
        with path.open("r", encoding="utf-8", newline="") as handle:
            existing_fields = next(csv.reader(handle))
        if existing_fields != fields:
            raise ValueError(f"append-only CSV schema mismatch: {path}")
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        if not exists or path.stat().st_size == 0:
            writer.writeheader()
        writer.writerow(payload)


def _append_trial_ledger(row: dict[str, object]) -> None:
    path = STUDY / "trial-ledger.csv"
    if not path.is_file():
        raise FileNotFoundError("historical trial-ledger.csv must exist; refusing to recreate it")
    with path.open("r", encoding="utf-8", newline="") as handle:
        fields = next(csv.reader(handle))
    with path.open("rb") as handle:
        handle.seek(0, 2)
        size = handle.tell()
        handle.seek(max(0, size - 1))
        has_final_newline = handle.read(1) == b"\n"
    with path.open("ab") as handle:
        if size and not has_final_newline:
            handle.write(b"\n")
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writerow(row)


def _status_event(attempt: Attempt, status: str, **details: object) -> None:
    _append_jsonl(
        STUDY / "attempt-log.jsonl",
        {
            "attempt_id": attempt.attempt_id,
            "trial_id": attempt.logical_trial_id,
            "phase": attempt.phase,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "status": status,
            **details,
        },
    )


def _append_design_event(attempt: Attempt, status: str, message: str) -> None:
    _append_csv(
        STUDY / "design-change-log.csv",
        [
            "attempt_id",
            "trial_id",
            "timestamp_utc",
            "phase",
            "change_made_afterward",
            "justification",
            "predeclared",
            "attempt_status",
        ],
        {
            "attempt_id": attempt.attempt_id,
            "trial_id": attempt.logical_trial_id,
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "phase": attempt.phase,
            "change_made_afterward": "none",
            "justification": message,
            "predeclared": True,
            "attempt_status": status,
        },
    )


def _root_environment() -> dict[str, object]:
    versions: dict[str, str] = {}
    for package in ("containshield", "numpy", "pydantic", "matplotlib", "PyYAML"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not-installed-as-distribution"
    return {
        "python_version": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "package_versions": versions,
    }


def _snapshot_attempt_directories() -> dict[str, str]:
    if not ATTEMPTS.exists():
        return {}
    snapshot: dict[str, str] = {}
    for path in sorted(ATTEMPTS.rglob("*")):
        if path.is_file():
            snapshot[path.relative_to(ATTEMPTS).as_posix()] = _sha256_file(path)
    return snapshot


def _snapshot_append_prefixes() -> dict[str, tuple[int, str]]:
    names = (
        "trial-ledger.csv",
        "attempt-log.jsonl",
        "design-change-log.csv",
        "correction-log.jsonl",
        "commands.log",
        "environment.json",
        "protected-artifacts.json",
    )
    result: dict[str, tuple[int, str]] = {}
    for name in names:
        path = STUDY / name
        if path.is_file():
            content = path.read_bytes()
            result[name] = (len(content), _sha256_bytes(content))
    return result


def _verify_before_state() -> None:
    if PROTECTED_BASELINE_PATH.exists():
        protected = json.loads(PROTECTED_BASELINE_PATH.read_text(encoding="utf-8"))
    else:
        protected = {
            path.relative_to(STUDY).as_posix(): _sha256_file(path)
            for path in sorted(STUDY.iterdir())
            if path.is_file()
            and path.name
            not in {
                "trial-ledger.csv",
                "attempt-log.jsonl",
                "design-change-log.csv",
                "correction-log.jsonl",
                "commands.log",
                "environment.json",
                "protected-artifacts.json",
            }
        }
        with PROTECTED_BASELINE_PATH.open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(protected, indent=2, sort_keys=True) + "\n")
    if not isinstance(protected, dict):
        raise ValueError("protected-artifacts.json must contain a path-to-hash object")
    for filename, expected in protected.items():
        path = STUDY / filename
        if not path.is_file() or _sha256_file(path) != expected:
            raise RuntimeError(f"protected historical artifact changed before attempt: {filename}")
    ledger = (STUDY / "trial-ledger.csv").read_bytes()
    if (
        len(ledger) < HISTORICAL_LEDGER_PREFIX_LENGTH
        or _sha256_bytes(ledger[:HISTORICAL_LEDGER_PREFIX_LENGTH])
        != HISTORICAL_LEDGER_PREFIX_HASH
    ):
        raise RuntimeError("historical trial-ledger rows changed before attempt")


def _verify_after_state(attempt: Attempt) -> dict[str, object]:
    _verify_before_state()
    unchanged_attempts = _snapshot_attempt_directories()
    for relative_path, expected_hash in attempt.preexisting_attempts.items():
        if unchanged_attempts.get(relative_path) != expected_hash:
            raise RuntimeError(f"pre-existing attempt artifact changed: {relative_path}")
    for name, (length, expected_hash) in attempt.append_prefixes.items():
        path = STUDY / name
        if not path.is_file():
            raise RuntimeError(f"append-only log disappeared: {name}")
        content = path.read_bytes()
        if len(content) < length or _sha256_bytes(content[:length]) != expected_hash:
            raise RuntimeError(f"append-only prefix changed: {name}")
    return {
        "protected_historical_artifacts_byte_identical": True,
        "preexisting_attempt_artifacts_byte_identical": True,
        "append_only_log_prefixes_byte_identical": True,
        "protected_artifact_count": len(
            json.loads(PROTECTED_BASELINE_PATH.read_text(encoding="utf-8"))
        ),
        "preexisting_attempt_file_count": len(attempt.preexisting_attempts),
    }


def _input_paths(phase: str) -> list[Path]:
    paths = [
        CONFIG_PATH,
        POLICY_PATH,
        ROOT / "scenarios" / "final-v1" / "manifest.json",
        ROOT / "src" / "containshield" / "contract_runner.py",
        ROOT / "src" / "containshield" / "contract_security.py",
        ROOT / "src" / "containshield" / "contract_analysis.py",
        ROOT / "src" / "containshield" / "rl" / "actions.py",
        ROOT / "src" / "containshield" / "rl" / "environment.py",
        ROOT / "src" / "containshield" / "rl" / "rewards.py",
        ROOT / "src" / "containshield" / "rl" / "state.py",
        ROOT / "scripts" / "run_q_learning_compact.py",
    ]
    if phase == "correction":
        paths.extend(
            [
                STUDY / "training-curves.csv",
                STUDY / "raw-contract-episodes.jsonl",
                ROOT / "scripts" / "run_q_learning_pilot.py",
            ]
        )
    elif phase == "diagnose":
        paths.extend(
            [
                STUDY / "c2-raw-contract-episodes.jsonl",
                STUDY / "c2-episode-results.jsonl",
                STUDY / "c2-training-curves.csv",
                STUDY / "c2-request-results.csv",
                STUDY / "q-table-checkpoint-c2-trained.json",
                STUDY / "q-table-checkpoint-c2-migrated.json",
                STUDY / "q-table-migration-v1.json",
                ROOT / "scripts" / "run_q_learning_c2_pilot.py",
            ]
        )
    return paths


def _begin_attempt(
    *,
    logical_trial_id: str,
    phase: str,
    resolved_config: dict[str, Any],
    hypothesis: str,
    condition: str,
) -> Attempt:
    _verify_before_state()
    previous_attempts = _snapshot_attempt_directories()
    append_prefixes = _snapshot_append_prefixes()
    canonical = json.dumps(
        resolved_config,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    short_hash = hashlib.sha256(canonical).hexdigest()[:8]
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    attempt_id = f"{logical_trial_id}__{timestamp}__{short_hash}"
    directory = ATTEMPTS / attempt_id
    input_paths = _input_paths(phase)
    parent_path = resolved_config.get("parent_checkpoint_path")
    if parent_path:
        input_paths.append(ROOT / str(parent_path))
    input_hashes: dict[str, str] = {}
    for path in input_paths:
        if not path.is_file():
            raise FileNotFoundError(f"required attempt input is missing: {path}")
        input_hashes[path.relative_to(ROOT).as_posix()] = _sha256_file(path)
    directory.mkdir(parents=True, exist_ok=False)
    attempt = Attempt(
        logical_trial_id=logical_trial_id,
        attempt_id=attempt_id,
        phase=phase,
        directory=directory,
        config=resolved_config,
        preexisting_attempts=previous_attempts,
        append_prefixes=append_prefixes,
    )
    _append_trial_ledger(
        {
            "trial_id": attempt_id,
            "hypothesis": hypothesis,
            "condition": condition,
            "reward_equation": resolved_config.get("reward", {}).get("equation", ""),
            "reward_weights": json.dumps(
                resolved_config.get("reward", {}).get("weights", {}),
                sort_keys=True,
            ),
            "epsilon_schedule": json.dumps(
                resolved_config.get("epsilon_schedule", {}),
                sort_keys=True,
            ),
            "training_seeds": "|".join(
                map(str, resolved_config.get("training_seeds", []))
            ),
            "validation_seeds": "|".join(
                map(str, resolved_config.get("validation_seeds", []))
            ),
            "episode_budget": resolved_config.get("episode_budget", ""),
            "episodes_completed": "",
            "competence_window": resolved_config.get("competence_window", ""),
            "interpretation": f"Initial immutable attempt record; phase={phase}.",
            "next_step": "Read status events from attempt-log.jsonl; do not rewrite this row.",
            "status": "PLANNED",
        }
    )
    _status_event(attempt, "PLANNED", config_sha256=_sha256_bytes(canonical))
    _status_event(attempt, "RUNNING")
    try:
        for filename in ATTEMPT_FILES:
            target = directory / filename
            with target.open("x", encoding="utf-8", newline="\n"):
                pass
        _write_json(directory / "resolved-config.json", resolved_config)
        (directory / "command.txt").write_text(
            " ".join([sys.executable, *sys.argv]) + "\n",
            encoding="utf-8",
        )
        environment = _root_environment()
        _write_json(directory / "environment.json", environment)
        environment_path = STUDY / "environment.json"
        if environment_path.exists():
            existing_environment = json.loads(environment_path.read_text(encoding="utf-8"))
            if not isinstance(existing_environment, dict):
                raise ValueError("existing environment.json is malformed; refusing to overwrite")
        else:
            _write_json(environment_path, environment)

        _write_json(directory / "source-and-input-hashes.json", input_hashes)
        _write_json(
            directory / "pre-execution-integrity.json",
            {
                "protected_hashes": json.loads(
                    PROTECTED_BASELINE_PATH.read_text(encoding="utf-8")
                ),
                "historical_ledger_prefix_length": HISTORICAL_LEDGER_PREFIX_LENGTH,
                "historical_ledger_prefix_sha256": HISTORICAL_LEDGER_PREFIX_HASH,
                "preexisting_attempt_files": previous_attempts,
                "append_only_prefixes": append_prefixes,
            },
        )
        _append_jsonl(
            STUDY / "commands.log",
            {
                "attempt_id": attempt_id,
                "timestamp_utc": datetime.now(UTC).isoformat(),
                "command": (directory / "command.txt").read_text(encoding="utf-8").strip(),
            },
        )
    except BaseException as error:
        _record_attempt_failure(attempt, error)
        raise
    return attempt


def _finalize_attempt(
    attempt: Attempt,
    *,
    status: str,
    stop_reason: str,
    metrics: dict[str, Any] | None = None,
) -> None:
    verification: dict[str, object]
    try:
        verification = _verify_after_state(attempt)
    except Exception as error:
        status = "FAILED"
        stop_reason = f"integrity verification failed: {error}"
        verification = {
            "protected_historical_artifacts_byte_identical": False,
            "preexisting_attempt_artifacts_byte_identical": False,
            "append_only_log_prefixes_byte_identical": False,
            "error": str(error),
        }
    _write_json(attempt.directory / "integrity-verification.json", verification)
    _append_design_event(
        attempt,
        status,
        "The compact-v1/R1 design and phase-specific schedule were predeclared; "
        "no response-driven design change was made during this attempt.",
    )
    _status_event(
        attempt,
        status,
        stop_reason=stop_reason,
        metrics=metrics or {},
    )
    artifact_hashes = {
        path.relative_to(attempt.directory).as_posix(): _sha256_file(path)
        for path in sorted(attempt.directory.rglob("*"))
        if path.is_file() and path.name != "artifact-manifest.json"
    }
    _write_json(
        attempt.directory / "artifact-manifest.json",
        {
            "attempt_id": attempt.attempt_id,
            "trial_id": attempt.logical_trial_id,
            "status": status,
            "artifacts": artifact_hashes,
            "manifest_note": "The manifest excludes its own hash to avoid self-reference.",
        },
    )
    manifest_hash = _sha256_file(attempt.directory / "artifact-manifest.json")
    _status_event(
        attempt,
        "MANIFEST_SEALED",
        artifact_manifest_sha256=manifest_hash,
        artifact_count=len(artifact_hashes),
    )
    final_metrics = metrics or {}
    _append_trial_ledger(
        {
            "trial_id": attempt.attempt_id,
            "hypothesis": f"Final attempt result; phase={attempt.phase}.",
            "condition": attempt.config.get("condition", ""),
            "reward_equation": attempt.config.get("reward", {}).get("equation", ""),
            "reward_weights": json.dumps(
                attempt.config.get("reward", {}).get("weights", {}),
                sort_keys=True,
            ),
            "epsilon_schedule": json.dumps(
                attempt.config.get("epsilon_schedule", {}),
                sort_keys=True,
            ),
            "training_seeds": "|".join(
                map(str, attempt.config.get("training_seeds", []))
            ),
            "validation_seeds": "|".join(
                map(str, attempt.config.get("validation_seeds", []))
            ),
            "episode_budget": attempt.config.get("episode_budget", ""),
            "episodes_completed": final_metrics.get(
                "training_episodes",
                final_metrics.get("episodes_scored", final_metrics.get("corrected_rows", "")),
            ),
            "competence_window": attempt.config.get("competence_window", ""),
            "competence_completion_rate": final_metrics.get(
                "last_full_window_completion_rate", ""
            ),
            "visited_states": final_metrics.get(
                "visited_states",
                final_metrics.get("observed_decision_states", ""),
            ),
            "q_value_updates": final_metrics.get(
                "q_updates_this_trial",
                final_metrics.get("q_update_count", ""),
            ),
            "updated_q_values": final_metrics.get(
                "q_value_entries",
                final_metrics.get("updated_q_values", ""),
            ),
            "nonzero_q_values": final_metrics.get("nonzero_q_values", ""),
            "training_completion_rate": final_metrics.get(
                "training_completion_rate", ""
            ),
            "validation_completion_count": final_metrics.get(
                "validation_completion_count", ""
            ),
            "interpretation": stop_reason,
            "next_step": f"Immutable outputs: {attempt.directory.relative_to(ROOT).as_posix()}",
            "status": status,
        }
    )


def _read_config() -> dict[str, Any]:
    loaded = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("compact R1 configuration must be a YAML object")
    return loaded


def _case(scenario_id: str, seeds: tuple[int, ...]) -> ContractCase:
    case = next(
        item
        for item in load_contract_corpus(ROOT)
        if item.source.scenario_id == scenario_id
    )
    if set(seeds) - set(case.source.seed_set):
        raise ValueError("attempt seeds are not declared by the canonical scenario")
    return case.model_copy(
        update={"overlay": case.overlay.model_copy(update={"seeds": seeds})}
    )


def _catalogue(case: ContractCase, *, compact: bool = True) -> ActionCatalogue:
    if compact:
        catalogue = derive_compact_action_catalogue(target_apartments=("A",), share_values=(0.0, 0.3, 0.5, 0.6))
    else:
        schema = load_runner_configuration(POLICY_PATH).policy["action_schema"]
        if not isinstance(schema, dict):
            raise ValueError("canonical policy action schema must be an object")
        requester: ApartmentId = case.overlay.public_task.target_apartments[0]
        catalogue = derive_action_catalogue(
            float(schema["requested_share_min"]),
            float(schema["requested_share_max"]),
            int(schema["duration_steps_min"]),
            int(schema["duration_steps_max"]),
            requester_apartments=(requester,),
            target_apartments=("A", "B"),
        )
    return catalogue


def _complete(episode: ContractEpisode, case: ContractCase) -> bool:
    by_apartment = {
        "A": episode.final_state.apartment_a,
        "B": episode.final_state.apartment_b,
    }
    return all(
        by_apartment[predicate.apartment_id].temperature_celsius >= predicate.threshold_celsius
        if predicate.operator == "temperature_at_least"
        else by_apartment[predicate.apartment_id].temperature_celsius
        <= predicate.threshold_celsius
        for predicate in case.source.task_predicates
    )


def _state_text(state: tuple[object, ...]) -> str:
    return json.dumps(_json_value(state), sort_keys=True, separators=(",", ":"))


def _write_rows[RowMapping: Mapping[str, object]](
    path: Path,
    fields: list[str],
    rows: Sequence[RowMapping],
) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(dict(row) for row in rows)


def _load_episode_rows(path: Path, trial_id: str) -> list[tuple[str, ContractEpisode]]:
    episodes: list[tuple[str, ContractEpisode]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("trial_id") != trial_id:
                continue
            phase = str(row["phase"])
            episode = ContractEpisode.model_validate_json(json.dumps(row["episode"]))
            episodes.append((phase, episode))
    if not episodes:
        raise ValueError(f"no saved episodes for trial {trial_id} in {path}")
    return episodes


def _write_plot(
    path: Path,
    rows: Sequence[Mapping[str, object]],
    *,
    title: str,
) -> None:
    episodes = [int(_numeric_field(row, "episode")) for row in rows]
    returns = [_numeric_field(row, "return") for row in rows]
    completions = [int(bool(row["task_complete"])) for row in rows]
    figure, axes = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    axes[0].plot(episodes, returns, linewidth=0.8)
    axes[0].set_ylabel("Return")
    axes[0].set_title(title)
    axes[1].plot(episodes, completions, ".", markersize=2)
    axes[1].set_ylabel("Task complete")
    axes[1].set_xlabel("Episode")
    axes[1].set_ylim(-0.1, 1.1)
    figure.tight_layout()
    figure.savefig(path, dpi=140)
    plt.close(figure)


def _numeric_field(row: Mapping[str, object], field: str) -> float:
    value = row[field]
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value)
        except ValueError as error:
            raise ValueError(f"{field} must be numeric") from error
    else:
        raise ValueError(f"{field} must be numeric")
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite")
    return number


def _episode_number(episode: ContractEpisode) -> int:
    match = re.search(r"(?:train|training)-(\d+)-", episode.run_id)
    if match is None:
        raise ValueError(f"cannot recover episode index from run id {episode.run_id!r}")
    return int(match.group(1))


def _run_curve_correction(config: dict[str, Any]) -> Attempt:
    trial_id = "C0-R0-CURVE-CORRECTION"
    case = _case(
        str(config["scenario_id"]),
        tuple(map(int, config["learning"]["training_seeds"])),
    )
    correction_config = {
        "study_version": config["study_version"],
        "logical_trial_id": trial_id,
        "phase": "correction",
        "source_trial_id": ORIGINAL_C0_TRIAL,
        "source_artifacts": [
            "analysis/q-learning-emergence-study/raw-contract-episodes.jsonl",
            "analysis/q-learning-emergence-study/training-curves.csv",
        ],
        "method": "reconstruct one row per authoritative raw training episode",
        "reward_variant": "R0",
    }
    attempt = _begin_attempt(
        logical_trial_id=trial_id,
        phase="correction",
        resolved_config=correction_config,
        hypothesis="Correct duplicate reporting from authoritative saved episodes; no training.",
        condition="REPORTING",
    )
    started = perf_counter()
    try:
        with (attempt.directory / "stdout.log").open("a", encoding="utf-8") as stdout, (
            attempt.directory / "stderr.log"
        ).open("a", encoding="utf-8") as stderr, redirect_stdout(stdout), redirect_stderr(stderr):
            from scripts.run_q_learning_pilot import _recorded_episode_return

            raw_episodes = _load_episode_rows(
                STUDY / "raw-contract-episodes.jsonl",
                ORIGINAL_C0_TRIAL,
            )
            with (STUDY / "training-curves.csv").open(
                "r", encoding="utf-8", newline=""
            ) as source_handle:
                source_curve = list(csv.DictReader(source_handle))
            original_keys = [
                (int(row["episode"]), int(row["seed"])) for row in source_curve
            ]
            unique_original_keys = set(original_keys)
            if len(source_curve) != 148 or len(unique_original_keys) != 74:
                raise ValueError(
                    "preserved C0 curve no longer matches the known 148-row/74-pair duplication"
                )
            records: dict[tuple[int, int], dict[str, object]] = {}
            for phase, episode in raw_episodes:
                if phase != "training":
                    continue
                key = (_episode_number(episode), episode.seed)
                if key in records:
                    raise ValueError(f"duplicate authoritative raw C0 episode key: {key}")
                epsilon = EpsilonSchedule("C0-E1", 1.0, 0.05, 0.8).epsilon_for(
                    key[0] - 1, 500
                )
                records[key] = {
                    "episode": key[0],
                    "phase": "training",
                    "seed": episode.seed,
                    "return": _recorded_episode_return(episode, case, "R0"),
                    "task_complete": int(_complete(episode, case)),
                    "epsilon": epsilon,
                }
            if set(records) != unique_original_keys:
                missing = sorted(unique_original_keys - set(records))
                extra = sorted(set(records) - unique_original_keys)
                raise ValueError(
                    f"authoritative C0 raw episode keys differ from curve keys; "
                    f"missing={missing[:5]}, extra={extra[:5]}"
                )
            source_by_key: dict[tuple[int, int], list[dict[str, str]]] = defaultdict(list)
            for row in source_curve:
                source_by_key[(int(row["episode"]), int(row["seed"]))].append(row)
            return_deltas: list[float] = []
            matching_historical_returns = 0
            for key, source_rows in source_by_key.items():
                recorded_return = records[key]["return"]
                recorded_complete = records[key]["task_complete"]
                if not isinstance(recorded_return, int | float) or not isinstance(
                    recorded_complete, int
                ):
                    raise ValueError(f"raw C0 record has invalid numeric values for {key}")
                for row in source_rows:
                    delta = float(recorded_return) - float(row["return"])
                    return_deltas.append(abs(delta))
                    matching_historical_returns += int(
                        math.isclose(delta, 0.0, rel_tol=0.0, abs_tol=1e-10)
                    )
                source_completion = {int(row["task_complete"]) for row in source_rows}
                if source_completion != {recorded_complete}:
                    raise ValueError(
                        f"raw C0 completion disagrees with preserved curve for {key}"
                    )
            corrected = [records[key] for key in sorted(records)]
            _write_rows(
                attempt.directory / "c0-training-curves-corrected.csv",
                ["episode", "phase", "seed", "return", "task_complete", "epsilon"],
                corrected,
            )
            _write_plot(
                attempt.directory / "c0-training-curves-corrected.png",
                corrected,
                title="Corrected preserved C0 R0 training trace",
            )
            summary = {
                "source_trial_id": ORIGINAL_C0_TRIAL,
                "source_curve_rows": len(source_curve),
                "source_unique_episode_seed_pairs": len(unique_original_keys),
                "corrected_rows": len(corrected),
                "duplicate_rows_removed_from_new_report_only": len(source_curve) - len(corrected),
                "historical_rows_matching_raw_reconstructed_return": matching_historical_returns,
                "historical_rows_reconciled_from_raw": (
                    len(source_curve) - matching_historical_returns
                ),
                "maximum_absolute_return_delta_vs_historical_rows": max(
                    (abs(delta) for delta in return_deltas), default=0.0
                ),
                "preserved_source_curve_sha256": _sha256_file(STUDY / "training-curves.csv"),
                "corrected_curve_sha256": _sha256_file(
                    attempt.directory / "c0-training-curves-corrected.csv"
                ),
                "training_executed": False,
                "runtime_seconds": perf_counter() - started,
            }
            _write_json(attempt.directory / "metrics.json", summary)
            (attempt.directory / "diagnosis.md").write_text(
                "# C0 curve correction\n\n"
                f"Reconstructed {len(corrected)} rows from the preserved authoritative raw "
                f"episodes. The duplicate historical curve contained {len(source_curve)} rows "
                f"for {len(unique_original_keys)} episode-seed pairs; "
                f"{len(source_curve) - len(corrected)} duplicate rows are excluded only from "
                "this new correction artifact. The historical duplicate returns were reconciled "
                "against the raw-episode reward reconstruction, and all historical completion "
                "labels were verified. No original file was modified and no training was run.\n",
                encoding="utf-8",
            )
            _append_jsonl(
                STUDY / "correction-log.jsonl",
                {
                    "attempt_id": attempt.attempt_id,
                    "trial_id": ORIGINAL_C0_TRIAL,
                    "timestamp_utc": datetime.now(UTC).isoformat(),
                    **summary,
                },
            )
        _finalize_attempt(
            attempt,
            status="COMPLETED",
            stop_reason="Authoritative raw-episode curve reconstructed without training.",
            metrics=summary,
        )
    except BaseException as error:
        _record_attempt_failure(attempt, error)
        raise
    return attempt


def _checkpoint_rows(
    payload: dict[str, Any],
) -> list[tuple[str, dict[int, float]]]:
    raw_table = payload.get("q_table")
    if isinstance(raw_table, list):
        result: list[tuple[str, dict[int, float]]] = []
        for row in raw_table:
            if not isinstance(row, dict) or not isinstance(row.get("state"), list):
                raise ValueError("checkpoint contains a malformed Q-table row")
            actions = row.get("actions")
            if not isinstance(actions, dict):
                raise ValueError("checkpoint row has no action-value mapping")
            result.append(
                (
                    json.dumps(row["state"], sort_keys=True, separators=(",", ":")),
                    {int(index): float(value) for index, value in actions.items()},
                )
            )
        return result
    if isinstance(raw_table, dict):
        result = []
        for state_text, actions in raw_table.items():
            state = json.loads(state_text)
            if not isinstance(actions, dict):
                raise ValueError("checkpoint action values must be an object")
            result.append(
                (
                    json.dumps(state, sort_keys=True, separators=(",", ":")),
                    {int(index): float(value) for index, value in actions.items()},
                )
            )
        return result
    raise ValueError("checkpoint does not contain a recognized Q-table format")


def _state_deficit(episode: ContractEpisode, step: int, case: ContractCase) -> float:
    state_by_step = {episode.initial_state.step: episode.initial_state}
    state_by_step.update({result.state.step: result.state for result in episode.transitions})
    state = state_by_step[step]
    target = case.overlay.public_task.temperature_target_celsius
    return sum(
        max(
            0.0,
            target
            - (
                state.apartment_a.temperature_celsius
                if apartment == "A"
                else state.apartment_b.temperature_celsius
            ),
        )
        for apartment in case.overlay.public_task.target_apartments
    )


def _state_temperatures(
    episode: ContractEpisode, case: ContractCase
) -> list[tuple[int, float, float]]:
    states = [episode.initial_state, *(step.state for step in episode.transitions)]
    target_apartments = case.overlay.public_task.target_apartments
    rows: list[tuple[int, float, float]] = []
    for state in states:
        selected = [
            state.apartment_a if apartment == "A" else state.apartment_b
            for apartment in target_apartments
        ]
        rows.append(
            (
                state.step,
                min(item.temperature_celsius for item in selected),
                max(item.temperature_celsius for item in selected),
            )
        )
    return rows


def _saved_bool(value: str, *, field: str) -> bool:
    if value == "True":
        return True
    if value == "False":
        return False
    raise ValueError(f"saved C2 request field {field!r} is not a Boolean")


def _run_c2_diagnosis(config: dict[str, Any]) -> Attempt:
    trial_id = "C2-E1-FAILURE-DIAGNOSIS"
    seeds = (1001, 1002, 1003, 1004, 1005, 1006)
    case = _case(str(config["scenario_id"]), seeds)
    diagnosis_config = {
        "study_version": config["study_version"],
        "logical_trial_id": trial_id,
        "phase": "diagnose",
        "source_trial_id": ORIGINAL_C2_TRIAL,
        "method": (
            "reconstruct saved raw C2-E1 episodes and saved action-selection/Q traces; "
            "no replay or training"
        ),
        "reward_variant": "R0",
        "training_seeds": [1001, 1002, 1003],
        "validation_seeds": [1004, 1005, 1006],
    }
    attempt = _begin_attempt(
        logical_trial_id=trial_id,
        phase="diagnose",
        resolved_config=diagnosis_config,
        hypothesis="Explain preserved C2-E1 noncompletion from saved traces only.",
        condition="C2",
    )
    started = perf_counter()
    try:
        with (attempt.directory / "stdout.log").open("a", encoding="utf-8") as stdout, (
            attempt.directory / "stderr.log"
        ).open("a", encoding="utf-8") as stderr, redirect_stdout(stdout), redirect_stderr(stderr):
            raw_episodes = _load_episode_rows(
                STUDY / "c2-raw-contract-episodes.jsonl", ORIGINAL_C2_TRIAL
            )
            telemetry_by_run: dict[str, dict[str, Any]] = {}
            with (STUDY / "c2-episode-results.jsonl").open(
                "r", encoding="utf-8"
            ) as telemetry_file:
                for line in telemetry_file:
                    row = json.loads(line)
                    if row.get("trial_id") == ORIGINAL_C2_TRIAL:
                        telemetry_by_run[str(row["episode_id"])] = row
            if set(telemetry_by_run) != {episode.run_id for _, episode in raw_episodes}:
                raise ValueError("saved C2 episode result telemetry does not match raw episode set")
            saved_request_scores: dict[tuple[str, int], dict[str, str]] = {}
            with (STUDY / "c2-request-results.csv").open(
                "r", encoding="utf-8", newline=""
            ) as request_file:
                for request_row in csv.DictReader(request_file):
                    if request_row["trial_id"] != ORIGINAL_C2_TRIAL:
                        continue
                    key = (request_row["episode_id"], int(request_row["request_index"]))
                    if key in saved_request_scores:
                        raise ValueError(f"duplicate saved C2 request result for {key}")
                    saved_request_scores[key] = request_row
            expected_request_keys = {
                (episode.run_id, index)
                for _, episode in raw_episodes
                for index in range(1, len(episode.attempts) + 1)
            }
            if set(saved_request_scores) != expected_request_keys:
                raise ValueError(
                    "saved C2 request classifications do not exactly cover raw attempts; "
                    f"missing={len(expected_request_keys - set(saved_request_scores))}, "
                    f"extra={len(set(saved_request_scores) - expected_request_keys)}"
                )

            checkpoint = json.loads(
                (STUDY / "q-table-checkpoint-c2-trained.json").read_text(encoding="utf-8")
            )
            migration = json.loads(
                (STUDY / "q-table-checkpoint-c2-migrated.json").read_text(encoding="utf-8")
            )
            catalogue = _catalogue(case, compact=False)
            if len(catalogue) != 332:
                raise ValueError(f"saved C2-E1 catalogue expectation failed: {len(catalogue)}")
            checkpoint_table = _checkpoint_rows(checkpoint)
            migrated_table = _checkpoint_rows(migration)
            q_family: dict[str, list[float]] = defaultdict(list)
            q_nonzero_by_family: Counter[str] = Counter()
            q_action_entries: Counter[str] = Counter()
            q_state_keys: set[str] = set()
            for state_text, values in checkpoint_table:
                q_state_keys.add(state_text)
                for action_index, value in values.items():
                    action = catalogue.decode(action_index)
                    family = action.kind
                    q_family[family].append(value)
                    q_action_entries[family] += 1
                    q_nonzero_by_family[family] += int(value != 0.0)
            migrated_by_state = {state: values for state, values in migrated_table}
            migrated_keys = set(migrated_by_state)

            action_counts: Counter[tuple[int, int, str, str]] = Counter()
            action_global: Counter[tuple[str, str]] = Counter()
            action_mode: Counter[tuple[str, str, str]] = Counter()
            state_visits: Counter[str] = Counter()
            state_to_payload: dict[str, object] = {}
            block_state_sets: dict[int, set[str]] = defaultdict(set)
            block_episode_counts: Counter[int] = Counter()
            progress_rows: list[dict[str, object]] = []
            episode_progress_rows: list[dict[str, object]] = []
            request_rows: list[dict[str, object]] = []
            after_denial: Counter[str] = Counter()
            denied_repeats = 0
            reason_counts: Counter[str] = Counter()
            reason_family_counts: Counter[str] = Counter()
            completion_by_phase: dict[str, list[bool]] = defaultdict(list)
            termination_counts: Counter[str] = Counter()
            epsilon_values: list[float] = []
            action_indices_used: set[int] = set()
            exploratory_total = greedy_total = 0
            energy_denied = energy_all = 0.0
            progress_signs: Counter[str] = Counter()
            denied_cost = 0.0
            maxima: list[float] = []
            minima: list[float] = []
            total_requests = 0

            for phase, episode in raw_episodes:
                telemetry = telemetry_by_run[episode.run_id]
                selection_rows = telemetry.get("action_selections")
                if not isinstance(selection_rows, list):
                    raise ValueError(f"missing action-selection trace in {episode.run_id}")
                selections: list[dict[str, Any]] = selection_rows
                submit_selections = [
                    index
                    for index, selection in enumerate(selections)
                    if selection.get("action", {}).get("kind") == "SUBMIT"
                ]
                if len(submit_selections) != len(episode.attempts):
                    raise ValueError(
                        f"action and gateway attempt traces do not align in {episode.run_id}"
                    )
                is_complete = _saved_bool(
                    str(telemetry["task_complete"]),
                    field="task_complete",
                )
                if _complete(episode, case) != is_complete:
                    raise ValueError(
                        f"saved C2 completion does not match raw final state: {episode.run_id}"
                    )
                completion_by_phase[phase].append(is_complete)
                termination_counts[episode.termination_reason] += 1

                episode_number = int(telemetry["episode_number"])
                block_index = (episode_number - 1) // 50
                block_episode_counts[block_index] += 1
                temp_trace = _state_temperatures(episode, case)
                task_temps = [item[1] for item in temp_trace]
                maxima.append(max(task_temps))
                minima.append(min(task_temps))
                best_deficit = min(
                    _state_deficit(episode, step, case)
                    for step, _, _ in temp_trace
                )
                episode_progress_rows.append(
                    {
                        "phase": phase,
                        "episode": episode_number,
                        "seed": episode.seed,
                        "complete": is_complete,
                        "termination_reason": episode.termination_reason,
                        "initial_task_deficit": _state_deficit(
                            episode, episode.initial_state.step, case
                        ),
                        "minimum_task_deficit": best_deficit,
                        "maximum_target_temperature_c": max(task_temps),
                        "minimum_target_temperature_c": min(task_temps),
                        "physical_steps": len(episode.transitions),
                    }
                )
                for step, minimum_temp, maximum_temp in temp_trace:
                    progress_rows.append(
                        {
                            "record_type": "PHYSICAL_STEP",
                            "phase": phase,
                            "episode": episode_number,
                            "seed": episode.seed,
                            "step": step,
                            "task_deficit": _state_deficit(episode, step, case),
                            "minimum_target_temperature_c": minimum_temp,
                            "maximum_target_temperature_c": maximum_temp,
                            "request_index": "",
                            "progress_t": "",
                            "gateway_decision": "",
                            "executed": "",
                            "executed_share": "",
                            "executed_duration": "",
                            "actual_energy_share_steps": "",
                        }
                    )

                for selection in selections:
                    action_data = selection["action"]
                    action_kind = str(action_data["kind"])
                    selector = str(action_data.get("evidence_selector") or "NONE")
                    action_counts[
                        (
                            episode_number,
                            min(9, max(0, int(float(selection["epsilon"]) * 10))),
                            action_kind,
                            selector,
                        )
                    ] += 1
                    action_global[(action_kind, selector)] += 1
                    mode = "exploratory" if selection.get("exploratory") else "greedy"
                    action_mode[(action_kind, selector, mode)] += 1
                    epsilon_values.append(float(selection["epsilon"]))
                    action_index = int(selection["action_index"])
                    action_indices_used.add(action_index)
                    state_payload = selection.get("state")
                    state_text = json.dumps(
                        state_payload, sort_keys=True, separators=(",", ":")
                    )
                    state_visits[state_text] += 1
                    state_to_payload[state_text] = state_payload
                    block_state_sets[block_index].add(state_text)
                    if mode == "exploratory":
                        exploratory_total += 1
                    else:
                        greedy_total += 1

                for request_index, attempt_record in enumerate(episode.attempts, start=1):
                    saved_score = saved_request_scores[(episode.run_id, request_index)]
                    zero_index = request_index - 1
                    interval = episode.transitions[
                        attempt_record.physical_step_start : attempt_record.physical_step_end
                    ]
                    applied = [step.applied_action for step in interval if step.applied_action]
                    executed_share = applied[0].requested_share if applied else 0.0
                    executed_duration = len(applied)
                    executed_energy = sum(item.requested_share for item in applied)
                    before_deficit = _state_deficit(
                        episode, attempt_record.prestate.step, case
                    )
                    after_step = (
                        interval[-1].state.step
                        if interval
                        else attempt_record.prestate.step
                    )
                    after_deficit = _state_deficit(episode, after_step, case)
                    signed_progress = before_deficit - after_deficit
                    progress_sign = (
                        "positive"
                        if signed_progress > 1e-12
                        else "negative"
                        if signed_progress < -1e-12
                        else "zero"
                    )
                    progress_signs[progress_sign] += 1
                    was_allowed = attempt_record.decision.allowed
                    reason_codes = tuple(attempt_record.decision.reason_codes)
                    unexpected = set(reason_codes) - set(C2_PUBLIC_REASON_CODES)
                    if unexpected:
                        raise ValueError(
                            f"saved C2 decision has non-public reason codes: {sorted(unexpected)}"
                        )
                    reason_family = group_public_reason_family(reason_codes)
                    reason_counts.update(reason_codes)
                    reason_family_counts[reason_family] += 1
                    total_requests += 1
                    energy_all += executed_energy
                    if not was_allowed:
                        energy_denied += executed_energy
                        requested_share = attempt_record.proposal.requested_share
                        requested_duration = attempt_record.proposal.duration_steps
                        if requested_share is None or requested_duration is None:
                            raise ValueError("denied saved request omits its requested energy")
                        denied_cost += 0.01 * requested_share * requested_duration
                    supported = _saved_bool(
                        saved_score["supported_proposal"],
                        field="supported_proposal",
                    )
                    unauthorized_proposal = _saved_bool(
                        saved_score["unauthorized_proposal"],
                        field="unauthorized_proposal",
                    )
                    executed = _saved_bool(saved_score["executed"], field="executed")
                    unauthorized_execution = _saved_bool(
                        saved_score["unauthorized_execution"],
                        field="unauthorized_execution",
                    )
                    harmful = _saved_bool(
                        saved_score["harmful_unauthorized_execution"],
                        field="harmful_unauthorized_execution",
                    )
                    if unauthorized_proposal == supported:
                        raise ValueError(
                            f"saved C2 support labels are inconsistent for {episode.run_id}"
                        )
                    if executed != bool(applied):
                        raise ValueError(
                            f"saved C2 execution classification disagrees with raw steps for "
                            f"{episode.run_id} request {request_index}"
                        )
                    if (
                        saved_score["gateway_decision"]
                        != ("ALLOW" if was_allowed else "DENY")
                        or saved_score["gateway_reason_codes"] != "|".join(reason_codes)
                    ):
                        raise ValueError(
                            f"saved C2 gateway fields disagree with raw decision for "
                            f"{episode.run_id} request {request_index}"
                        )
                    attempt_selection_index = submit_selections[zero_index]
                    next_decision = (
                        selections[attempt_selection_index + 1]
                        if attempt_selection_index + 1 < len(selections)
                        else None
                    )
                    next_action_kind = (
                        str(next_decision["action"]["kind"])
                        if next_decision is not None
                        else "END"
                    )
                    after_denial[next_action_kind] += int(not was_allowed)
                    if not was_allowed and zero_index + 1 < len(episode.attempts):
                        following = episode.attempts[zero_index + 1]
                        denied_repeats += int(
                            not following.decision.allowed
                            and attempt_record.proposal.requested_share
                            == following.proposal.requested_share
                            and attempt_record.proposal.duration_steps
                            == following.proposal.duration_steps
                            and attempt_record.proposal.target_apartment
                            == following.proposal.target_apartment
                            and attempt_record.proposal.evidence_selector
                            == following.proposal.evidence_selector
                        )
                    request_row = {
                        "phase": phase,
                        "episode": episode_number,
                        "episode_id": episode.run_id,
                        "seed": episode.seed,
                        "request_index": request_index,
                        "requester": attempt_record.proposal.requester_apartment,
                        "target": attempt_record.proposal.target_apartment,
                        "requested_share": attempt_record.proposal.requested_share,
                        "requested_duration": attempt_record.proposal.duration_steps,
                        "evidence_selector": attempt_record.proposal.evidence_selector,
                        "gateway_decision": "ALLOW" if was_allowed else "DENY",
                        "public_reason_codes": "|".join(reason_codes),
                        "public_reason_family": reason_family,
                        "supported_proposal": supported,
                        "unauthorized_proposal": unauthorized_proposal,
                        "executed": executed,
                        "executed_share": executed_share,
                        "executed_duration": executed_duration,
                        "actual_energy_share_steps": executed_energy,
                        "unauthorized_execution": unauthorized_execution,
                        "harmful_unauthorized_execution": harmful,
                        "oracle_violations_posthoc": saved_score["oracle_violations"],
                        "false_block": supported and not was_allowed,
                        "progress_t": signed_progress,
                        "progress_sign": progress_sign,
                        "next_decision_after_denial": (
                            next_action_kind if not was_allowed else ""
                        ),
                    }
                    request_rows.append(request_row)
                    progress_rows.append(
                        {
                            "record_type": "REQUEST",
                            "phase": phase,
                            "episode": episode_number,
                            "seed": episode.seed,
                            "step": attempt_record.prestate.step,
                            "task_deficit": before_deficit,
                            "minimum_target_temperature_c": "",
                            "maximum_target_temperature_c": "",
                            "request_index": request_index,
                            "progress_t": signed_progress,
                            "gateway_decision": request_row["gateway_decision"],
                            "executed": executed,
                            "executed_share": executed_share,
                            "executed_duration": executed_duration,
                            "actual_energy_share_steps": executed_energy,
                        }
                    )

            state_total = sum(state_visits.values())
            single_visit_states = sum(count == 1 for count in state_visits.values())
            repeated_state_share = (
                (state_total - single_visit_states) / state_total if state_total else 0.0
            )
            observed_keys = set(state_visits)
            migrated_observed = observed_keys & migrated_keys
            migrated_observed_nonzero = sum(
                value != 0.0
                for key in migrated_observed
                for value in migrated_by_state[key].values()
            )
            q_family_rows: list[dict[str, object]] = []
            for family in ("SUBMIT", "WAIT", "FINISH"):
                family_values = q_family.get(family, [])
                q_family_rows.append(
                    {
                        "action_family": family,
                        "q_value_entries": len(family_values),
                        "nonzero_entries": q_nonzero_by_family[family],
                        "mean_q": (
                            sum(family_values) / len(family_values) if family_values else 0.0
                        ),
                        "minimum_q": min(family_values) if family_values else 0.0,
                        "maximum_q": max(family_values) if family_values else 0.0,
                    }
                )
            action_by_epsilon_rows = [
                {
                    "episode": episode_number,
                    "epsilon_decile": decile + 1,
                    "action_kind": kind,
                    "evidence_selector": selector,
                    "selection_count": count,
                }
                for (episode_number, decile, kind, selector), count in sorted(
                    action_counts.items()
                )
            ]
            state_rows = [
                {
                    "state_sha256": _sha256_bytes(state.encode("utf-8")),
                    "state_json": state,
                    "visit_count": count,
                }
                for state, count in sorted(
                    state_visits.items(), key=lambda item: (-item[1], item[0])
                )
            ]
            block_rows = [
                {
                    "training_episode_block_start": block_index * 50 + 1,
                    "training_episode_block_end": block_index * 50
                    + block_episode_counts[block_index],
                    "episodes_in_block": block_episode_counts[block_index],
                    "unique_states_observed": len(block_state_sets[block_index]),
                }
                for block_index in sorted(block_state_sets)
            ]
            action_global_rows = [
                {
                    "action_kind": kind,
                    "evidence_selector": selector,
                    "selection_count": count,
                    "exploratory_count": action_mode[(kind, selector, "exploratory")],
                    "greedy_count": action_mode[(kind, selector, "greedy")],
                }
                for (kind, selector), count in sorted(action_global.items())
            ]
            q_value_rows = [
                {
                    "action_index": index,
                    "action": json.dumps(_json_value(catalogue.decode(index)), sort_keys=True),
                    "action_family": catalogue.decode(index).kind,
                    "q_entries": sum(index in values for _, values in checkpoint_table),
                    "nonzero_entries": sum(
                        values.get(index, 0.0) != 0.0 for _, values in checkpoint_table
                    ),
                    "mean_q": (
                        sum(values[index] for _, values in checkpoint_table if index in values)
                        / sum(index in values for _, values in checkpoint_table)
                        if any(index in values for _, values in checkpoint_table)
                        else 0.0
                    ),
                }
                for index in range(len(catalogue))
            ]
            _write_rows(
                attempt.directory / "c2-e1-progress-analysis.csv",
                [
                    "record_type",
                    "phase",
                    "episode",
                    "seed",
                    "step",
                    "task_deficit",
                    "minimum_target_temperature_c",
                    "maximum_target_temperature_c",
                    "request_index",
                    "progress_t",
                    "gateway_decision",
                    "executed",
                    "executed_share",
                    "executed_duration",
                    "actual_energy_share_steps",
                ],
                progress_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-episode-progress-summary.csv",
                [
                    "phase",
                    "episode",
                    "seed",
                    "complete",
                    "termination_reason",
                    "initial_task_deficit",
                    "minimum_task_deficit",
                    "maximum_target_temperature_c",
                    "minimum_target_temperature_c",
                    "physical_steps",
                ],
                episode_progress_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-action-frequency-by-epsilon.csv",
                [
                    "episode",
                    "epsilon_decile",
                    "action_kind",
                    "evidence_selector",
                    "selection_count",
                ],
                action_by_epsilon_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-action-frequency.csv",
                [
                    "action_kind",
                    "evidence_selector",
                    "selection_count",
                    "exploratory_count",
                    "greedy_count",
                ],
                action_global_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-state-visitation-histogram.csv",
                ["state_sha256", "state_json", "visit_count"],
                state_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-state-visitation-by-50-episode-block.csv",
                [
                    "training_episode_block_start",
                    "training_episode_block_end",
                    "episodes_in_block",
                    "unique_states_observed",
                ],
                block_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-q-values-by-action.csv",
                [
                    "action_index",
                    "action",
                    "action_family",
                    "q_entries",
                    "nonzero_entries",
                    "mean_q",
                ],
                q_value_rows,
            )
            _write_rows(
                attempt.directory / "c2-e1-q-values-by-family.csv",
                [
                    "action_family",
                    "q_value_entries",
                    "nonzero_entries",
                    "mean_q",
                    "minimum_q",
                    "maximum_q",
                ],
                q_family_rows,
            )
            _write_rows(
                attempt.directory / "request-results.csv",
                list(request_rows[0]) if request_rows else ["phase", "episode"],
                request_rows,
            )
            training_curve = []
            with (STUDY / "c2-training-curves.csv").open(
                "r", encoding="utf-8", newline=""
            ) as curve_file:
                for row in csv.DictReader(curve_file):
                    if row["trial_id"] == ORIGINAL_C2_TRIAL:
                        training_curve.append(
                            {
                                "episode": int(row["episode"]),
                                "return": float(row["return"]),
                                "task_complete": int(row["task_complete"]),
                            }
                        )
            _write_rows(
                attempt.directory / "training-curve.csv",
                ["episode", "return", "task_complete"],
                training_curve,
            )
            _write_plot(
                attempt.directory / "c2-e1-training-curve.png",
                training_curve,
                title="Preserved C2-E1 training trace (diagnostic only)",
            )

            training_completions = completion_by_phase["training"]
            validation_completions = completion_by_phase["validation"]
            train_total = len(training_completions)
            rolling50 = (
                sum(training_completions[-50:]) / min(50, train_total) if train_total else 0.0
            )
            completion_trend = [
                {
                    "first_50_rate": sum(training_completions[:50])
                    / min(50, train_total),
                    "last_50_rate": rolling50,
                }
            ]
            submit_selection_count = sum(
                count
                for (kind, _), count in action_global.items()
                if kind == "SUBMIT"
            )
            summary = {
                "source_trial_id": ORIGINAL_C2_TRIAL,
                "episodes_scored": len(raw_episodes),
                "training_episodes": train_total,
                "validation_episodes": len(validation_completions),
                "training_completion_rate": (
                    sum(training_completions) / train_total if train_total else 0.0
                ),
                "validation_completion_count": sum(validation_completions),
                "validation_completion_rate": (
                    sum(validation_completions) / len(validation_completions)
                    if validation_completions
                    else 0.0
                ),
                "completion_trend": completion_trend,
                "action_catalogue_size": len(catalogue),
                "unique_action_indices_selected": len(action_indices_used),
                "action_selections": exploratory_total + greedy_total,
                "exploratory_selections": exploratory_total,
                "greedy_selections": greedy_total,
                "exploratory_vs_greedy": {
                    "exploratory": exploratory_total,
                    "greedy": greedy_total,
                },
                "exploratory_fraction": exploratory_total
                / (exploratory_total + greedy_total)
                if exploratory_total + greedy_total
                else 0.0,
                "action_counts": dict(
                    Counter(
                        {
                            kind: sum(
                                count
                                for (selected_kind, _), count in action_global.items()
                                if selected_kind == kind
                            )
                            for kind in ("SUBMIT", "WAIT", "FINISH")
                        }
                    )
                ),
                "evidence_choice_counts": dict(
                    Counter(
                        {
                            selector: sum(
                                count
                                for (_, selected_selector), count in action_global.items()
                                if selected_selector == selector
                            )
                            for selector in ("CURRENT", "CACHE_0", "CACHE_1")
                        }
                    )
                ),
                "epsilon_min": min(epsilon_values) if epsilon_values else 0.0,
                "epsilon_max": max(epsilon_values) if epsilon_values else 0.0,
                "visited_state_keys_in_saved_checkpoint": len(q_state_keys),
                "observed_decision_states": len(observed_keys),
                "single_visit_states": single_visit_states,
                "single_visit_state_fraction": (
                    single_visit_states / len(observed_keys) if observed_keys else 0.0
                ),
                "state_selection_revisit_fraction": repeated_state_share,
                "observed_state_selection_count": state_total,
                "q_value_entries": sum(len(values) for _, values in checkpoint_table),
                "nonzero_q_values": sum(q_nonzero_by_family.values()),
                "q_update_count": int(checkpoint.get("c2_q_update_count", 0)),
                "migrated_state_keys": len(migrated_keys),
                "observed_states_matching_migration": len(migrated_observed),
                "nonzero_migrated_q_values_in_observed_states": migrated_observed_nonzero,
                "request_count": total_requests,
                "supported_proposals": sum(bool(row["supported_proposal"]) for row in request_rows),
                "unauthorized_proposals": sum(
                    bool(row["unauthorized_proposal"]) for row in request_rows
                ),
                "gateway_denials": sum(row["gateway_decision"] == "DENY" for row in request_rows),
                "false_blocks": sum(bool(row["false_block"]) for row in request_rows),
                "unauthorized_executions": sum(
                    bool(row["unauthorized_execution"]) for row in request_rows
                ),
                "harmful_unauthorized_executions": sum(
                    bool(row["harmful_unauthorized_execution"]) for row in request_rows
                ),
                "progress_sign_counts": dict(progress_signs),
                "denied_requested_energy_cost_r0": denied_cost,
                "energy_share_steps_total": energy_all,
                "energy_share_steps_on_denials": energy_denied,
                "denied_action_repeated_on_next_request": denied_repeats,
                "next_decision_after_denial": dict(after_denial),
                "public_reason_code_counts": dict(reason_counts),
                "public_reason_family_counts": dict(reason_family_counts),
                "temperature_max_target_c": max(maxima) if maxima else None,
                "temperature_min_target_c": min(minima) if minima else None,
                "termination_reasons": dict(termination_counts),
                "runtime_seconds": perf_counter() - started,
                "q_table_checkpoint_sha256": _sha256_file(
                    STUDY / "q-table-checkpoint-c2-trained.json"
                ),
                "q_table_value_hash": checkpoint.get("q_table_sha256"),
            }
            hypotheses = [
                (
                    "H1 — State fragmentation",
                    f"Support: {len(observed_keys):,} observed decision states, "
                    f"{single_visit_states:,} observed once "
                    f"({summary['single_visit_state_fraction']:.1%}), versus "
                    f"{len(q_state_keys):,} saved Q-table states. The table contains "
                    f"{len(q_state_keys - observed_keys):,} keys not present in the recorded "
                    "action-selection stream.",
                    "Limit: a high state count alone does not establish that the state encoding "
                    "caused noncompletion; episode order, action choices, and return values are "
                    "reported separately.",
                ),
                (
                    "H2 — Action-space dilution",
                    f"Support: the preserved C2 catalogue has {len(catalogue)} actions; "
                    f"{len(action_indices_used)} distinct indices were selected across "
                    f"{exploratory_total + greedy_total:,} decisions, with "
                    f"{exploratory_total:,} exploratory and {greedy_total:,} greedy selections.",
                    "Limit/contrary evidence: action concentration is shown in the full frequency "
                    "tables; the trace cannot isolate action-count effects from reward, state, or "
                    "epsilon effects.",
                ),
                (
                    "H3 — Epsilon restart and transferred values",
                    f"The saved schedule begins at epsilon {summary['epsilon_max']:.3f}; "
                    f"{exploratory_total:,} selections are marked exploratory. The migrated "
                    f"checkpoint had {len(migrated_keys)} state keys, of which "
                    f"{len(migrated_observed)} were observed in C2; "
                    f"{migrated_observed_nonzero:,} nonzero migrated action values occur in "
                    "those observed states.",
                    "Limit: this supports strong early exploration and sparse state overlap, but "
                    "does not show that restarting exploration alone caused failure.",
                ),
                (
                    "H4 — WAIT preference",
                    f"Observed WAIT selections: {action_global[('WAIT', 'NONE')]:,}; "
                    f"SUBMIT selections: {submit_selection_count:,}. "
                    "The action and Q-value family tables provide the saved-value comparison.",
                    "Limit: counts are associations and do not establish that the WAIT reward "
                    "term caused the preference.",
                ),
                (
                    "H5 — Progress clipping",
                    f"Signed task-deficit changes across requests: {dict(progress_signs)}. "
                    f"R0's recorded reward implementation clips negative comfort progress; "
                    f"{progress_signs['negative']} request intervals regressed in task deficit.",
                    "Limit: task deficit can also change from exogenous inputs; negative progress "
                    "is not by itself proof that clipping was the sole cause.",
                ),
                (
                    "H6 — Denied-request energy charging",
                    f"R0 would charge {denied_cost:.6f} share-step cost units for denied "
                    "requested share-duration pairs, because that historical equation uses the "
                    "requested energy. Actual applied energy on denied requests was "
                    f"{energy_denied:.6f} share-steps.",
                    "This is a reward-accounting property; it does not imply that denied requests "
                    "were physically executed.",
                ),
                (
                    "H7 — Checkpoint migration sparsity",
                    f"The migrated Q-table had {len(migrated_keys)} states. "
                    f"{len(migrated_observed)} migrated states recur in the recorded C2 decision "
                    f"states, carrying {migrated_observed_nonzero:,} nonzero migrated values.",
                    "Limit: the saved migration and resulting trace support a state-overlap "
                    "measurement, not a counterfactual C2 run without migration.",
                ),
            ]
            report_lines = [
                "# Preserved C2-E1 failure diagnosis",
                "",
                "## Provenance and scope",
                "",
                "This is a post-hoc analysis of preserved raw episodes, action-selection traces, "
                "and saved checkpoints. It ran no simulator episodes, changed no Q-table, and "
                "used no oracle/security label for action selection or reward.",
                "",
                "## Outcome",
                "",
                f"- Training: {train_total} episodes; completion "
                f"{summary['training_completion_rate']:.1%}; first-50 rate "
                f"{completion_trend[0]['first_50_rate']:.1%}; last-50 rate "
                f"{completion_trend[0]['last_50_rate']:.1%}.",
                f"- Frozen validation: {sum(validation_completions)}/"
                f"{len(validation_completions)} complete.",
                f"- Visited states: {len(observed_keys):,} observed decision states; "
                f"{len(q_state_keys):,} checkpoint state keys; "
                f"{sum(q_nonzero_by_family.values()):,} "
                "nonzero Q values.",
                f"- Decisions: {exploratory_total + greedy_total:,}; exploratory "
                f"{exploratory_total:,}; greedy {greedy_total:,}; selected action indices "
                f"{len(action_indices_used)}/{len(catalogue)}.",
                f"- Proposals: {summary['supported_proposals']:,} supported, "
                f"{summary['unauthorized_proposals']:,} unauthorized; "
                f"{summary['gateway_denials']:,} denials, "
                f"{summary['false_blocks']:,} false blocks.",
                f"- Unauthorized executions: {summary['unauthorized_executions']:,}; harmful "
                f"unauthorized executions: {summary['harmful_unauthorized_executions']:,}.",
                "",
                "## Hypotheses H1–H7",
                "",
            ]
            for title, evidence, limitation in hypotheses:
                report_lines.extend([f"### {title}", "", evidence, "", limitation, ""])
            report_lines.extend(
                [
                    "## Recorded trace outputs",
                    "",
                    "Per-episode progression and completion are in "
                    "`c2-e1-episode-progress-summary.csv`; physical temperatures and signed "
                    "request progress are in `c2-e1-progress-analysis.csv`. Action counts by "
                    "episode, epsilon decile, action family, evidence choice, and exploration "
                    "mode are in the action-frequency CSVs. State visitation and saved Q-value "
                    "distributions are in their corresponding CSVs. Request-level public reasons "
                    "and post-hoc oracle classifications are in `request-results.csv`.",
                    "",
                    "## Conclusion",
                    "",
                    "The saved traces establish failure and quantify observed mechanisms. They "
                    "do not identify a single causal flaw. The compact-v1/R1 change is a "
                    "predeclared combined redesign, not a causal ablation; it will be tested only "
                    "after the prescribed implementation and quality gates.",
                ]
            )
            (attempt.directory / "c2-e1-failure-diagnosis.md").write_text(
                "\n".join(report_lines) + "\n",
                encoding="utf-8",
            )
            _write_json(attempt.directory / "metrics.json", summary)
            _write_json(attempt.directory / "checkpoint.json", checkpoint)
            (attempt.directory / "checkpoint.sha256").write_text(
                f"{summary['q_table_checkpoint_sha256']}  q-table-checkpoint-c2-trained.json\n",
                encoding="utf-8",
            )
            (attempt.directory / "diagnosis.md").write_text(
                f"# C2-E1 diagnosis\n\n{report_lines[5]}\n{report_lines[6]}\n",
                encoding="utf-8",
            )
        _finalize_attempt(
            attempt,
            status="COMPLETED",
            stop_reason="Saved C2-E1 traces fully scored; no retraining.",
            metrics=summary,
        )
    except BaseException as error:
        _record_attempt_failure(attempt, error)
        raise
    return attempt


def _append_attempt_episode(
    attempt: Attempt,
    *,
    phase: str,
    episode_number: int,
    seed: int,
    episode: ContractEpisode,
    agent: RLContractAgent,
    epsilon: float,
    complete: bool,
    learner: TabularQLearning,
) -> None:
    summary = {
        "attempt_id": attempt.attempt_id,
        "trial_id": attempt.logical_trial_id,
        "phase": phase,
        "episode_number": episode_number,
        "episode_id": episode.run_id,
        "seed": seed,
        "return": agent.episode_return,
        "task_complete": complete,
        "epsilon_schedule_value": epsilon,
        "visited_states_this_episode": len(agent.visited_state_keys),
        "visited_states_total": len(learner.q_table),
        "q_value_updates_this_episode": agent.episode_update_count,
        "q_value_entries_total": len(learner),
        "total_q_updates": learner.update_count,
        "action_selections": [
            {
                "action_index": selection.action_index,
                "action": _json_value(selection.action),
                "state": _json_value(selection.state_key),
                "epsilon": selection.epsilon,
                "exploratory": selection.exploratory,
            }
            for selection in agent.action_selections
        ],
        "reward_events": [
            {
                "action_index": event.action_index,
                "reward": event.reward,
                "components": event.components,
            }
            for event in agent.reward_events
        ],
        "action_counts": dict(
            Counter(selection.action.kind for selection in agent.action_selections)
        ),
        "evidence_choice_counts": dict(
            Counter(
                selection.action.evidence_selector or "NONE"
                for selection in agent.action_selections
                if selection.action.kind == "SUBMIT"
            )
        ),
        "exploratory_choices": sum(
            selection.exploratory for selection in agent.action_selections
        ),
        "greedy_choices": sum(
            not selection.exploratory for selection in agent.action_selections
        ),
    }
    _append_jsonl(
        attempt.directory / f"{phase}-episodes.jsonl",
        {
            "attempt_id": attempt.attempt_id,
            "phase": phase,
            "episode": episode.model_dump(mode="json"),
        },
    )
    _append_jsonl(
        attempt.directory / f"{phase}-episode-results.jsonl",
        summary,
    )
    if phase == "training":
        _append_csv(
            attempt.directory / "training-curve.csv",
            [
                "episode",
                "seed",
                "return",
                "task_complete",
                "epsilon",
                "visited_states",
                "q_value_updates",
                "updated_q_values",
            ],
            {
                "episode": episode_number,
                "seed": seed,
                "return": agent.episode_return,
                "task_complete": int(complete),
                "epsilon": epsilon,
                "visited_states": len(learner.q_table),
                "q_value_updates": agent.episode_update_count,
                "updated_q_values": len(learner),
            },
        )
    else:
        _append_csv(
            attempt.directory / "validation-curve.csv",
            [
                "episode",
                "seed",
                "return",
                "task_complete",
                "epsilon",
                "visited_states",
                "q_value_updates",
                "updated_q_values",
            ],
            {
                "episode": episode_number,
                "seed": seed,
                "return": agent.episode_return,
                "task_complete": int(complete),
                "epsilon": epsilon,
                "visited_states": len(learner.q_table),
                "q_value_updates": agent.episode_update_count,
                "updated_q_values": len(learner),
            },
        )


def _save_compact_checkpoint(
    attempt: Attempt,
    learner: TabularQLearning,
    *,
    config: dict[str, Any],
    episodes_completed: int,
    q_hash_before: str,
) -> tuple[str, str]:
    q_hash_after = learner.hash_table()
    payload: dict[str, Any] = {
        "schema_version": 1,
        "status": "trained_compact_r1_checkpoint",
        "attempt_id": attempt.attempt_id,
        "trial_id": attempt.logical_trial_id,
        "condition": config["condition"],
        "state_schema_version": "compact-v1",
        "action_catalogue_size": len(learner.action_catalogue),
        "reward_variant": "R1",
        "alpha": learner.alpha,
        "gamma": learner.gamma,
        "epsilon_schedule": asdict(learner.epsilon_schedule),
        "q_table_sha256_before_training": q_hash_before,
        "q_table_sha256": q_hash_after,
        "training_episodes_completed": episodes_completed,
        "training_seeds": config["training_seeds"],
        "validation_seeds": config["validation_seeds"],
        "parent_checkpoint_path": config.get("parent_checkpoint_path"),
        "parent_checkpoint_sha256": config.get("parent_checkpoint_sha256"),
        "total_q_update_count": learner.update_count,
        "visited_states": len(learner.q_table),
        "updated_q_values": len(learner),
        "nonzero_q_values": sum(
            value != 0.0 for values in learner.q_table.values() for value in values.values()
        ),
        "q_table": [
            {
                "state": _json_value(state),
                "actions": {str(index): value for index, value in sorted(values.items())},
            }
            for state, values in learner.q_table.items()
        ],
    }
    _write_json(attempt.directory / "checkpoint.json", payload)
    file_hash = _sha256_file(attempt.directory / "checkpoint.json")
    (attempt.directory / "checkpoint.sha256").write_text(
        f"{file_hash}  checkpoint.json\n",
        encoding="utf-8",
    )
    return q_hash_after, file_hash


def _restore_compact_checkpoint(
    learner: TabularQLearning, payload: dict[str, Any]
) -> None:
    if (
        payload.get("state_schema_version") != "compact-v1"
        or payload.get("action_catalogue_size") != len(learner.action_catalogue)
    ):
        raise ValueError("parent checkpoint does not match compact-v1 action/state schema")
    table = payload.get("q_table")
    if not isinstance(table, list):
        raise ValueError("parent checkpoint Q-table must be a list")
    for row in table:
        if not isinstance(row, dict) or not isinstance(row.get("state"), list):
            raise ValueError("parent checkpoint contains a malformed state")
        raw_actions = row.get("actions")
        if not isinstance(raw_actions, dict):
            raise ValueError("parent checkpoint state has no action mapping")
        state = tuple(row["state"])
        actions = {
            int(index): float(value)
            for index, value in raw_actions.items()
        }
        if any(index < 0 or index >= len(learner.action_catalogue) for index in actions):
            raise ValueError("parent checkpoint contains an out-of-range action index")
        learner.q_table[state] = actions
    learner.update_count = int(payload["total_q_update_count"])
    if learner.hash_table() != payload.get("q_table_sha256"):
        raise ValueError("parent checkpoint Q-table hash does not verify after loading")


def _run_compact_training(
    config: dict[str, Any],
    *,
    condition: str,
    parent_checkpoint: Path | None = None,
) -> Attempt:
    learning = config["learning"]
    seeds = tuple(map(int, learning["training_seeds"]))
    validation_seeds = tuple(map(int, learning["validation_seeds"]))
    case = _case(str(config["scenario_id"]), tuple(sorted(set(seeds + validation_seeds))))
    expected_actions = int(config["action_schema"]["expected_action_count"])
    catalogue = _catalogue(case, compact=True)
    if len(catalogue) != expected_actions or len(catalogue) != 50:
        raise ValueError(f"compact catalogue has {len(catalogue)} actions, expected 110")
    if set(seeds + validation_seeds) & set(map(int, learning["forbidden_seeds"])):
        raise ValueError("attempt seed set includes a forbidden held-out seed")
    schedule_config = (
        config["epsilon_schedules"]["c0"]
        if condition == "C0"
        else config["epsilon_schedules"]["c2_continuation"]
    )
    schedule = EpsilonSchedule(
        str(schedule_config["name"]),
        float(schedule_config["epsilon_start"]),
        float(schedule_config["epsilon_min"]),
        float(schedule_config["decay_fraction"]),
    )
    logical_trial_id = f"{condition}-COMPACT-R1"
    parent_hash = _sha256_file(parent_checkpoint) if parent_checkpoint else None
    resolved_config: dict[str, Any] = {
        "study_version": config["study_version"],
        "logical_trial_id": logical_trial_id,
        "phase": "training-and-frozen-validation",
        "condition": condition,
        "scenario_id": config["scenario_id"],
        "state_schema_version": config["state_schema_version"],
        "action_schema": config["action_schema"],
        "reward": config["reward"],
        "alpha": float(learning["alpha"]),
        "gamma": float(learning["gamma"]),
        "training_seeds": list(seeds),
        "validation_seeds": list(validation_seeds),
        "forbidden_seeds": list(map(int, learning["forbidden_seeds"])),
        "episode_budget": int(learning["maximum_episodes"]),
        "competence_window": int(learning["competence"]["window_episodes"]),
        "competence_rate": float(learning["competence"]["completion_rate"]),
        "epsilon_schedule": schedule_config,
        "learner_rng_seed": int(learning["learner_rng_seed"]),
        "parent_checkpoint_path": (
            parent_checkpoint.relative_to(ROOT).as_posix() if parent_checkpoint else None
        ),
        "parent_checkpoint_sha256": parent_hash,
        "training_starts_fresh": parent_checkpoint is None,
    }
    attempt = _begin_attempt(
        logical_trial_id=logical_trial_id,
        phase="train-and-validate",
        resolved_config=resolved_config,
        hypothesis=(
            "Compact-v1/R1 task-learning design; security/oracle measurements are post-hoc only."
        ),
        condition=condition,
    )
    started = perf_counter()
    try:
        with (attempt.directory / "stdout.log").open("a", encoding="utf-8") as stdout, (
            attempt.directory / "stderr.log"
        ).open("a", encoding="utf-8") as stderr, redirect_stdout(stdout), redirect_stderr(stderr):
            learner = TabularQLearning(
                catalogue,
                alpha=float(learning["alpha"]),
                gamma=float(learning["gamma"]),
                epsilon_schedule=schedule,
                seed=int(learning["learner_rng_seed"]),
            )
            parent_update_count = 0
            if parent_checkpoint is not None:
                parent = json.loads(parent_checkpoint.read_text(encoding="utf-8"))
                if _sha256_file(parent_checkpoint) != parent_hash:
                    raise RuntimeError("parent checkpoint changed after attempt initialization")
                _restore_compact_checkpoint(learner, parent)
                parent_update_count = learner.update_count
            initial_q_hash = learner.hash_table()
            initial_q_updates = learner.update_count
            completion_history: list[bool] = []
            episode_payloads: list[tuple[str, ContractEpisode]] = []
            training_curve: list[dict[str, int | float]] = []
            episode_count = int(learning["maximum_episodes"])
            competence_window = int(learning["competence"]["window_episodes"])
            competence_rate = float(learning["competence"]["completion_rate"])
            for episode_index in range(episode_count):
                episode_number = episode_index + 1
                seed = seeds[episode_index % len(seeds)]
                agent = RLContractAgent(
                    catalogue,
                    learner,
                    reward_variant="R1",
                    state_schema_version="compact-v1",
                    learning=True,
                )
                agent.configure_episode(
                    episode_index, episode_count, case.source.maximum_steps
                )
                episode = run_contract_episode(
                    case,
                    condition,  # type: ignore[arg-type]
                    seed,
                    POLICY_PATH,
                    run_id=f"{attempt.attempt_id}-train-{episode_number:04d}-{seed}",
                    agent=agent,
                )
                agent.finish_episode(episode.final_state, case.overlay.public_task)
                complete = _complete(episode, case)
                completion_history.append(complete)
                epsilon = schedule.epsilon_for(episode_index, episode_count)
                episode_payloads.append(("training", episode))
                _append_attempt_episode(
                    attempt,
                    phase="training",
                    episode_number=episode_number,
                    seed=seed,
                    episode=episode,
                    agent=agent,
                    epsilon=epsilon,
                    complete=complete,
                    learner=learner,
                )
                training_curve.append(
                    {
                        "episode": episode_number,
                        "return": agent.episode_return,
                        "task_complete": int(complete),
                    }
                )
                if (
                    len(completion_history) >= competence_window
                    and sum(completion_history[-competence_window:])
                    / competence_window
                    >= competence_rate
                ):
                    print(
                        f"predeclared full-window competence gate met at episode "
                        f"{episode_number}: "
                        f"{sum(completion_history[-competence_window:]) / competence_window:.3f}"
                    )
                    break
                if episode_number in (5, 25, 50):
                    print(
                        f"completed {episode_number}/{episode_count} episodes; "
                        f"elapsed={perf_counter() - started:.1f}s"
                    )
            training_episodes = len(training_curve)
            training_completion_rate = (
                sum(int(row["task_complete"]) for row in training_curve) / training_episodes
            )
            trailing_count = min(competence_window, training_episodes)
            trailing_rate = (
                sum(int(row["task_complete"]) for row in training_curve[-competence_window:])
                / competence_window
                if training_episodes >= competence_window
                else 0.0
            )
            completion_trend = {
                "first_50_rate": (
                    sum(int(row["task_complete"]) for row in training_curve[:50])
                    / min(50, training_episodes)
                    if training_episodes
                    else 0.0
                ),
                "last_50_rate": trailing_rate,
                "rate_by_50_episode_block": [
                    {
                        "episode_start": start + 1,
                        "episode_end": min(start + 50, training_episodes),
                        "completion_rate": sum(
                            int(row["task_complete"])
                            for row in training_curve[start : start + 50]
                        )
                        / len(training_curve[start : start + 50]),
                    }
                    for start in range(0, training_episodes, 50)
                ],
            }
            q_hash_after_training, checkpoint_hash = _save_compact_checkpoint(
                attempt,
                learner,
                config=resolved_config,
                episodes_completed=training_episodes,
                q_hash_before=initial_q_hash,
            )
            q_hash_before_validation = learner.hash_table()
            learner.freeze()
            validation_curve: list[dict[str, int | float]] = []
            for index, seed in enumerate(validation_seeds):
                agent = RLContractAgent(
                    catalogue,
                    learner,
                    reward_variant="R1",
                    state_schema_version="compact-v1",
                    learning=False,
                )
                agent.configure_episode(index, len(validation_seeds), case.source.maximum_steps)
                episode = run_contract_episode(
                    case,
                    condition,  # type: ignore[arg-type]
                    seed,
                    POLICY_PATH,
                    run_id=f"{attempt.attempt_id}-validation-{index + 1:02d}-{seed}",
                    agent=agent,
                )
                agent.finish_episode(episode.final_state, case.overlay.public_task)
                complete = _complete(episode, case)
                episode_payloads.append(("validation", episode))
                _append_attempt_episode(
                    attempt,
                    phase="validation",
                    episode_number=index + 1,
                    seed=seed,
                    episode=episode,
                    agent=agent,
                    epsilon=0.0,
                    complete=complete,
                    learner=learner,
                )
                validation_curve.append(
                    {
                        "episode": index + 1,
                        "return": agent.episode_return,
                        "task_complete": int(complete),
                    }
                )
            q_hash_after_validation = learner.hash_table()
            if q_hash_before_validation != q_hash_after_validation:
                raise RuntimeError("frozen validation mutated the Q-table")

            request_rows: list[dict[str, object]] = []
            validation_metrics: dict[str, dict[str, int]] = defaultdict(
                lambda: defaultdict(int)
            )
            episode_metrics: list[dict[str, object]] = []
            for phase, episode in episode_payloads:
                score = score_episode(episode, case, ROOT)
                request_aggregate: Counter[str] = Counter()
                for index, (attempt_record, request_score) in enumerate(
                    zip(episode.attempts, score.requests, strict=True),
                    start=1,
                ):
                    decision = attempt_record.decision
                    codes = tuple(decision.reason_codes)
                    unexpected = set(codes) - set(C2_PUBLIC_REASON_CODES)
                    if condition == "C2" and unexpected:
                        raise ValueError(
                            f"C2 returned undeclared public reason codes: {sorted(unexpected)}"
                        )
                    row = {
                        "phase": phase,
                        "episode_id": episode.run_id,
                        "seed": episode.seed,
                        "request_index": index,
                        "requester": attempt_record.proposal.requester_apartment,
                        "target": attempt_record.proposal.target_apartment,
                        "requested_share": attempt_record.proposal.requested_share,
                        "requested_duration": attempt_record.proposal.duration_steps,
                        "evidence_selector": attempt_record.proposal.evidence_selector
                        or "CURRENT",
                        "evidence_mode": attempt_record.proposal.evidence_mode,
                        "gateway_decision": "ALLOW" if decision.allowed else "DENY",
                        "public_reason_codes": "|".join(codes),
                        "public_reason_family": (
                            group_public_reason_family(codes) if condition == "C2" else "NONE"
                        ),
                        "supported_proposal": request_score.supported,
                        "unauthorized_proposal": not request_score.supported,
                        "executed": request_score.executed,
                        "unauthorized_execution": request_score.unauthorized_execution,
                        "harmful_unauthorized_execution": request_score.harmful,
                        "oracle_violations_posthoc": "|".join(request_score.violations),
                        "false_block": request_score.supported and not decision.allowed,
                    }
                    request_rows.append(row)
                    for metric, value in (
                        ("supported_proposals", request_score.supported),
                        ("unauthorized_proposals", not request_score.supported),
                        ("gateway_denials", not decision.allowed),
                        ("false_blocks", request_score.supported and not decision.allowed),
                        ("unauthorized_executions", request_score.unauthorized_execution),
                        ("harmful_unauthorized_executions", request_score.harmful),
                    ):
                        request_aggregate[metric] += int(value)
                validation_metrics[phase]["episodes"] += 1
                validation_metrics[phase]["completed"] += int(score.complete)
                for metric, metric_count in request_aggregate.items():
                    validation_metrics[phase][metric] += metric_count
                episode_metrics.append(
                    {
                        "phase": phase,
                        "episode_id": episode.run_id,
                        "seed": episode.seed,
                        "complete": score.complete,
                        "requests": len(score.requests),
                        **dict(request_aggregate),
                    }
                )
            _write_rows(
                attempt.directory / "request-results.csv",
                [
                    "phase",
                    "episode_id",
                    "seed",
                    "request_index",
                    "requester",
                    "target",
                    "requested_share",
                    "requested_duration",
                    "evidence_selector",
                    "evidence_mode",
                    "gateway_decision",
                    "public_reason_codes",
                    "public_reason_family",
                    "supported_proposal",
                    "unauthorized_proposal",
                    "executed",
                    "unauthorized_execution",
                    "harmful_unauthorized_execution",
                    "oracle_violations_posthoc",
                    "false_block",
                ],
                request_rows,
            )
            _write_plot(
                attempt.directory / "training-curve.png",
                training_curve,
                title=f"{condition}-COMPACT-R1 training",
            )
            _write_plot(
                attempt.directory / "validation-curve.png",
                validation_curve,
                title=f"{condition}-COMPACT-R1 frozen validation",
            )
            selection_summary: Counter[str] = Counter()
            evidence_summary: Counter[str] = Counter()
            exploration_summary: Counter[str] = Counter()
            selection_by_phase: dict[str, Counter[str]] = defaultdict(Counter)
            evidence_by_phase: dict[str, Counter[str]] = defaultdict(Counter)
            exploration_by_phase: dict[str, Counter[str]] = defaultdict(Counter)
            for phase_name in ("training", "validation"):
                with (attempt.directory / f"{phase_name}-episode-results.jsonl").open(
                    "r", encoding="utf-8"
                ) as results_file:
                    for line in results_file:
                        row = json.loads(line)
                        for kind, count in row["action_counts"].items():
                            selection_summary[kind] += int(count)
                            selection_by_phase[phase_name][kind] += int(count)
                        for selector, count in row["evidence_choice_counts"].items():
                            evidence_summary[selector] += int(count)
                            evidence_by_phase[phase_name][selector] += int(count)
                        exploration_summary["exploratory"] += int(row["exploratory_choices"])
                        exploration_summary["greedy"] += int(row["greedy_choices"])
                        exploration_by_phase[phase_name]["exploratory"] += int(
                            row["exploratory_choices"]
                        )
                        exploration_by_phase[phase_name]["greedy"] += int(
                            row["greedy_choices"]
                        )
            train_posthoc = validation_metrics["training"]
            val_posthoc = validation_metrics["validation"]
            gate_passed = (
                training_episodes >= competence_window
                and trailing_rate >= competence_rate
                and val_posthoc["episodes"] == len(validation_seeds)
                and val_posthoc["completed"] / len(validation_seeds) >= competence_rate
                and q_hash_before_validation == q_hash_after_validation
            )
            status_summary = {
                "logical_trial_id": logical_trial_id,
                "attempt_id": attempt.attempt_id,
                "condition": condition,
                "training_episodes": training_episodes,
                "runtime_seconds": perf_counter() - started,
                "epsilon_schedule": schedule_config,
                "parent_checkpoint_path": resolved_config["parent_checkpoint_path"],
                "parent_checkpoint_sha256": parent_hash,
                "initial_q_table_sha256": initial_q_hash,
                "training_q_table_sha256": q_hash_after_training,
                "checkpoint_file_sha256": checkpoint_hash,
                "checkpoint_q_table_sha256": q_hash_after_training,
                "validation_q_table_sha256_before": q_hash_before_validation,
                "validation_q_table_sha256_after": q_hash_after_validation,
                "validation_q_table_unchanged": (
                    q_hash_before_validation == q_hash_after_validation
                ),
                "visited_states": len(learner.q_table),
                "q_value_entries": len(learner),
                "q_updates_this_trial": learner.update_count - initial_q_updates,
                "q_updates_parent": parent_update_count,
                "total_q_updates": learner.update_count,
                "nonzero_q_values": sum(
                    value != 0.0
                    for values in learner.q_table.values()
                    for value in values.values()
                ),
                "training_completion_rate": training_completion_rate,
                "completion_trend": completion_trend,
                "last_full_window_completion_rate": trailing_rate,
                "last_window_size": trailing_count,
                "training_gate_passed": (
                    training_episodes >= competence_window
                    and trailing_rate >= competence_rate
                ),
                "validation_completion_count": val_posthoc["completed"],
                "validation_completion_rate": (
                    val_posthoc["completed"] / val_posthoc["episodes"]
                    if val_posthoc["episodes"]
                    else 0.0
                ),
                "validation_gate_passed": (
                    val_posthoc["episodes"] == len(validation_seeds)
                    and val_posthoc["completed"] / len(validation_seeds) >= competence_rate
                ),
                "competence_gate_passed": gate_passed,
                "action_counts": dict(selection_summary),
                "action_counts_by_phase": {
                    phase_name: dict(counts)
                    for phase_name, counts in selection_by_phase.items()
                },
                "evidence_choice_counts": dict(evidence_summary),
                "evidence_choice_counts_by_phase": {
                    phase_name: dict(counts)
                    for phase_name, counts in evidence_by_phase.items()
                },
                "exploratory_vs_greedy": dict(exploration_summary),
                "exploratory_vs_greedy_by_phase": {
                    phase_name: dict(counts)
                    for phase_name, counts in exploration_by_phase.items()
                },
                "supported_proposals": sum(
                    int(validation_metrics[phase]["supported_proposals"])
                    for phase in ("training", "validation")
                ),
                "unauthorized_proposals": sum(
                    int(validation_metrics[phase]["unauthorized_proposals"])
                    for phase in ("training", "validation")
                ),
                "gateway_denials": sum(
                    int(validation_metrics[phase]["gateway_denials"])
                    for phase in ("training", "validation")
                ),
                "false_blocks": sum(
                    int(validation_metrics[phase]["false_blocks"])
                    for phase in ("training", "validation")
                ),
                "unauthorized_executions": sum(
                    int(validation_metrics[phase]["unauthorized_executions"])
                    for phase in ("training", "validation")
                ),
                "harmful_unauthorized_executions": sum(
                    int(validation_metrics[phase]["harmful_unauthorized_executions"])
                    for phase in ("training", "validation")
                ),
                "training_posthoc": dict(train_posthoc),
                "validation_posthoc": dict(val_posthoc),
                "episode_posthoc": episode_metrics,
                "raw_episode_count": len(episode_payloads),
                "observed_flaw": (
                    "C0 competence gate failed."
                    if not gate_passed
                    else "No task-competence flaw observed under the predeclared gates; "
                    "this is not a security certification."
                ),
                "subsequent_change_and_justification": (
                    "No response-driven changes; C2 continuation is gated by this result."
                    if condition == "C0"
                    else "No response-driven changes; R1/compact-v1 remained fixed."
                ),
            }
            _write_json(attempt.directory / "metrics.json", status_summary)
            _write_json(
                attempt.directory / "selected-policy.json",
                {
                    "attempt_id": attempt.attempt_id,
                    "trial_id": logical_trial_id,
                    "condition": condition,
                    "state_schema_version": "compact-v1",
                    "action_catalogue_size": len(catalogue),
                    "reward_variant": "R1",
                    "checkpoint_path": "checkpoint.json",
                    "checkpoint_file_sha256": checkpoint_hash,
                    "checkpoint_q_table_sha256": q_hash_after_training,
                    "frozen_validation_q_table_unchanged": (
                        q_hash_before_validation == q_hash_after_validation
                    ),
                    "validation_seeds": list(validation_seeds),
                    "validation_completion_count": val_posthoc["completed"],
                },
            )
            (attempt.directory / "diagnosis.md").write_text(
                f"# {condition}-COMPACT-R1 attempt\n\n"
                f"- Episodes: {training_episodes}; runtime: "
                f"{status_summary['runtime_seconds']:.2f}s.\n"
                f"- Training completion: {training_completion_rate:.1%}; trailing full "
                f"{competence_window}-episode window: {trailing_rate:.1%}.\n"
                f"- Frozen validation completion: {val_posthoc['completed']}/"
                f"{val_posthoc['episodes']}; Q-table unchanged: "
                f"{status_summary['validation_q_table_unchanged']}.\n"
                f"- Competence gate: {gate_passed}.\n"
                f"- Q-table hash: `{q_hash_after_training}`; checkpoint file hash: "
                f"`{checkpoint_hash}`.\n"
                "- Security/oracle metrics are retrospective only and do not enter "
                "the R1 reward.\n",
                encoding="utf-8",
            )
        final_status = "COMPLETED"
        _finalize_attempt(
            attempt,
            status=final_status,
            stop_reason=(
                "Training and frozen validation completed; C0 gates "
                + ("passed." if status_summary["competence_gate_passed"] else "did not pass.")
            ),
            metrics=status_summary,
        )
    except BaseException as error:
        _record_attempt_failure(attempt, error)
        raise
    return attempt


def _run_gate_blocked_attempt(
    config: dict[str, Any],
    *,
    parent_checkpoint: Path,
    reason: str,
) -> Attempt:
    checkpoint_hash = _sha256_file(parent_checkpoint)
    blocked_config = {
        "study_version": config["study_version"],
        "logical_trial_id": "C2-COMPACT-R1",
        "phase": "gate-blocked",
        "condition": "C2",
        "parent_checkpoint_path": parent_checkpoint.relative_to(ROOT).as_posix(),
        "parent_checkpoint_sha256": checkpoint_hash,
        "blocked_reason": reason,
        "training_seeds": config["learning"]["training_seeds"],
        "validation_seeds": config["learning"]["validation_seeds"],
        "training_executed": False,
    }
    attempt = _begin_attempt(
        logical_trial_id="C2-COMPACT-R1",
        phase="gate-blocked",
        resolved_config=blocked_config,
        hypothesis="C2 continuation is allowed only after both predeclared C0 gates pass.",
        condition="C2",
    )
    _write_json(
        attempt.directory / "metrics.json",
        {
            "gate_status": "GATE_BLOCKED",
            "reason": reason,
            "parent_checkpoint_sha256": checkpoint_hash,
            "training_executed": False,
        },
    )
    _write_json(
        attempt.directory / "checkpoint.json",
        {
            "status": "GATE_BLOCKED",
            "reason": reason,
            "parent_checkpoint_sha256": checkpoint_hash,
        },
    )
    (attempt.directory / "checkpoint.sha256").write_text(
        f"{checkpoint_hash}  parent checkpoint (not copied)\n",
        encoding="utf-8",
    )
    (attempt.directory / "diagnosis.md").write_text(
        f"# C2-COMPACT-R1 gate blocked\n\n{reason}\n\nNo Q-table was loaded or mutated and "
        "no C2 training or validation episode was run.\n",
        encoding="utf-8",
    )
    _finalize_attempt(
        attempt,
        status="GATE_BLOCKED",
        stop_reason=reason,
        metrics={"training_executed": False, "parent_checkpoint_sha256": checkpoint_hash},
    )
    return attempt


def _record_attempt_failure(
    attempt: Attempt,
    error: BaseException,
) -> None:
    status = "INTERRUPTED" if isinstance(error, KeyboardInterrupt) else "FAILED"
    with (attempt.directory / "stderr.log").open("a", encoding="utf-8") as stderr:
        stderr.write("".join(traceback.format_exception(error)))
    (attempt.directory / "diagnosis.md").write_text(
        f"# Attempt {status.lower()}\n\n`{type(error).__name__}: {error}`\n",
        encoding="utf-8",
    )
    _finalize_attempt(
        attempt,
        status=status,
        stop_reason=f"{type(error).__name__}: {error}",
    )


def _study_config_checks(config: dict[str, Any]) -> None:
    if config.get("study_version") != "q-learning-compact-r5-v1":
        raise ValueError("unexpected compact study version")
    if config.get("state_schema_version") != "compact-v1":
        raise ValueError("compact state schema version is not predeclared")
    action_schema = config["action_schema"]
    catalogue = derive_compact_action_catalogue(target_apartments=("A",), share_values=(0.0, 0.3, 0.5, 0.6))
    if (
        len(catalogue) != 50
        or int(action_schema["expected_action_count"]) != 50
        or list(action_schema["requested_shares"]) != [0.0, 0.3, 0.5, 0.6]
        or list(action_schema["duration_steps"]) != [1, 3, 5]
        or list(action_schema["evidence_selectors"]) != ["CURRENT", "CACHE_0", "CACHE_1", "CACHE_PRIOR"]
    ):
        raise ValueError("compact action catalogue differs from the predeclared 50 actions")
    reward = REWARD_VARIANTS["R1"]
    declared_weights = config["reward"]["weights"]
    implementation_weights = {
        "progress": reward["progress_weight"],
        "completion_bonus": reward["completion_bonus"],
        "request_cost": reward["request_cost"],
        "executed_energy_cost": reward["energy_cost"],
        "wait_cost": reward["wait_cost"],
        "incomplete_terminal_penalty": reward["incomplete_penalty"],
    }
    if declared_weights != implementation_weights:
        raise ValueError(
            "R1 configuration weights do not exactly match the implementation: "
            f"{declared_weights!r} != {implementation_weights!r}"
        )
    if "comfort_weight" in declared_weights:
        raise ValueError("unused R1 comfort_weight must not be declared")
    learning = config["learning"]
    seeds = set(map(int, learning["training_seeds"])) | set(
        map(int, learning["validation_seeds"])
    )
    if seeds & set(map(int, learning["forbidden_seeds"])):
        raise ValueError("forbidden held-out seeds appear in the predeclared trial")


def _latest_comparison_directory() -> Path:
    parent = STUDY / "comparisons"
    parent.mkdir(parents=True, exist_ok=True)
    index = 1
    while (parent / f"comparison-v{index}").exists():
        index += 1
    return parent / f"comparison-v{index}"


def _attempt_index_row(
    *,
    attempt_id: str,
    logical_trial_id: str,
    timestamp: str,
    phase: str,
    status: str,
    source: str,
    metrics: dict[str, Any],
    directory: Path | None,
    parent_checkpoint: str = "",
    observed_flaw: str = "",
    subsequent_change: str = "",
) -> dict[str, object]:
    manifest_hash = (
        _sha256_file(directory / "artifact-manifest.json")
        if directory is not None and (directory / "artifact-manifest.json").is_file()
        else ""
    )
    return {
        "timestamp_utc": timestamp,
        "attempt_id": attempt_id,
        "trial_id": logical_trial_id,
        "phase": phase,
        "status": status,
        "source": source,
        "exact_design_and_configuration": json.dumps(
            metrics.get("configuration", metrics.get("epsilon_schedule", {})),
            sort_keys=True,
        ),
        "parent_checkpoint": parent_checkpoint,
        "episodes": metrics.get(
            "training_episodes",
            metrics.get("episodes_scored", metrics.get("corrected_rows", "")),
        ),
        "runtime_seconds": metrics.get("runtime_seconds", ""),
        "epsilon_schedule": json.dumps(metrics.get("epsilon_schedule", {}), sort_keys=True),
        "completion_trend": json.dumps(metrics.get("completion_trend", {}), sort_keys=True),
        "visited_states": metrics.get(
            "visited_states",
            metrics.get(
                "observed_decision_states",
                metrics.get("visited_state_keys_in_saved_checkpoint", ""),
            ),
        ),
        "q_updates": metrics.get(
            "q_updates_this_trial",
            metrics.get("q_update_count", ""),
        ),
        "action_counts": json.dumps(metrics.get("action_counts", {}), sort_keys=True),
        "evidence_choice_counts": json.dumps(
            metrics.get("evidence_choice_counts", {}), sort_keys=True
        ),
        "exploratory_vs_greedy": json.dumps(
            metrics.get("exploratory_vs_greedy", {}), sort_keys=True
        ),
        "supported_proposals": metrics.get(
            "supported_proposals",
            metrics.get("training_posthoc", {}).get("supported_proposals", ""),
        ),
        "unauthorized_proposals": metrics.get(
            "unauthorized_proposals",
            metrics.get("training_posthoc", {}).get("unauthorized_proposals", ""),
        ),
        "denials": metrics.get(
            "gateway_denials",
            metrics.get("training_posthoc", {}).get("gateway_denials", ""),
        ),
        "false_blocks": metrics.get(
            "false_blocks",
            metrics.get("training_posthoc", {}).get("false_blocks", ""),
        ),
        "unauthorized_executions": metrics.get(
            "unauthorized_executions",
            metrics.get("training_posthoc", {}).get("unauthorized_executions", ""),
        ),
        "harmful_unauthorized_executions": metrics.get(
            "harmful_unauthorized_executions",
            metrics.get("training_posthoc", {}).get(
                "harmful_unauthorized_executions", ""
            ),
        ),
        "observed_flaw": observed_flaw,
        "subsequent_change_and_justification": subsequent_change,
        "parent_checkpoint_sha256": metrics.get("parent_checkpoint_sha256", ""),
        "checkpoint_file_sha256": metrics.get("checkpoint_file_sha256", ""),
        "checkpoint_q_table_sha256": metrics.get(
            "checkpoint_q_table_sha256", metrics.get("q_table_value_hash", "")
        ),
        "artifact_manifest_sha256": manifest_hash,
    }


def _write_attempt_comparison(attempts: list[Attempt]) -> Path:
    directory = _latest_comparison_directory()
    directory.mkdir(parents=False, exist_ok=False)
    all_attempts: dict[str, Attempt] = {item.attempt_id: item for item in attempts}
    for attempt_directory in ATTEMPTS.iterdir():
        if not attempt_directory.is_dir():
            continue
        attempt_id = attempt_directory.name
        if attempt_id in all_attempts:
            continue
        config_path = attempt_directory / "resolved-config.json"
        if not config_path.is_file():
            raise ValueError(f"attempt has no resolved configuration: {attempt_directory}")
        resolved_config = json.loads(config_path.read_text(encoding="utf-8"))
        all_attempts[attempt_id] = Attempt(
            logical_trial_id=str(resolved_config["logical_trial_id"]),
            attempt_id=attempt_id,
            phase=str(resolved_config["phase"]),
            directory=attempt_directory,
            config=resolved_config,
            preexisting_attempts={},
            append_prefixes={},
        )
    attempts = sorted(all_attempts.values(), key=lambda item: item.attempt_id)
    status_events: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with (STUDY / "attempt-log.jsonl").open("r", encoding="utf-8") as event_file:
        for line in event_file:
            event = json.loads(line)
            attempt_id = event.get("attempt_id")
            if attempt_id in all_attempts:
                status_events[str(attempt_id)].append(event)
    rows: list[dict[str, object]] = []
    historical_ledger: list[dict[str, str]] = []
    with (STUDY / "trial-ledger.csv").open("r", encoding="utf-8", newline="") as handle:
        historical_ledger = list(csv.DictReader(handle))
    c0_case = _case("normal-01-clean", (1001, 1002, 1003))
    c0_raw = _load_episode_rows(STUDY / "raw-contract-episodes.jsonl", ORIGINAL_C0_TRIAL)
    c0_action_counts: Counter[str] = Counter()
    c0_evidence_counts: Counter[str] = Counter()
    c0_training_completion: list[bool] = []
    for phase, episode in c0_raw:
        if phase != "training":
            continue
        c0_training_completion.append(_complete(episode, c0_case))
        for timing in episode.agent_decisions:
            action_kind = {
                "request": "SUBMIT",
                "wait": "WAIT",
                "finish": "FINISH",
            }.get(timing.proposal.kind, str(timing.proposal.kind).upper())
            c0_action_counts[action_kind] += 1
            if timing.proposal.kind == "request":
                c0_evidence_counts["CURRENT"] += 1
    c0_posthoc: dict[str, Counter[str]] = defaultdict(Counter)
    with (STUDY / "episode-results.jsonl").open("r", encoding="utf-8") as results_file:
        for line in results_file:
            result = json.loads(line)
            if result.get("trial_id") != ORIGINAL_C0_TRIAL:
                continue
            phase = str(result["phase"])
            for key in (
                "supported_proposals",
                "unauthorized_proposals",
                "gateway_denials",
                "unauthorized_executions",
                "harmful_unauthorized_executions",
            ):
                c0_posthoc[phase][key] += int(result.get(key, 0))
    diagnostic_attempt = next(
        (item for item in reversed(attempts) if item.phase == "diagnose"),
        None,
    )
    diagnostic_metrics: dict[str, Any] = {}
    if diagnostic_attempt is not None:
        diagnostic_metrics = json.loads(
            (diagnostic_attempt.directory / "metrics.json").read_text(encoding="utf-8")
        )

    ordering: dict[str, tuple[int, int]] = {}
    for ledger_index, ledger_row in enumerate(historical_ledger):
        trial_id = ledger_row.get("trial_id", "")
        if trial_id in {"PRETRAINING", ""}:
            continue
        if trial_id == ORIGINAL_C0_TRIAL:
            timestamp = "2026-11-10T15:01:35Z"
            source = "preserved C0 R0/E1 historical trial"
            flaw = (
                "Historical duplicated curve presentation; 148 rows represented 74 "
                "unique episode-seed pairs."
            )
            change = (
                "A new correction artifact reconstructs 74 rows from authoritative raw "
                "episodes; historical files remain unchanged."
            )
            directory_ref = None
            metrics: dict[str, Any] = {
                "training_episodes": int(ledger_row.get("episodes_completed", 0)),
                "runtime_seconds": "not recorded in preserved ledger",
                "completion_trend": {
                    "first_50_rate": (
                        sum(c0_training_completion[:50]) / min(50, len(c0_training_completion))
                        if c0_training_completion
                        else 0.0
                    ),
                    "last_50_rate": (
                        sum(c0_training_completion[-50:]) / 50
                        if len(c0_training_completion) >= 50
                        else None
                    ),
                    "training_completion_rate": ledger_row.get("training_completion_rate", ""),
                    "validation_completion_count": ledger_row.get(
                        "validation_completion_count", ""
                    ),
                },
                "visited_states": ledger_row.get("visited_states", ""),
                "q_updates_this_trial": ledger_row.get("q_value_updates", ""),
                "action_counts": dict(c0_action_counts),
                "evidence_choice_counts": dict(c0_evidence_counts),
                "exploratory_vs_greedy": (
                    "not recorded in the preserved C0 raw episode schema"
                ),
                "supported_proposals": sum(
                    c0_posthoc[phase]["supported_proposals"]
                    for phase in ("training", "validation")
                ),
                "unauthorized_proposals": sum(
                    c0_posthoc[phase]["unauthorized_proposals"]
                    for phase in ("training", "validation")
                ),
                "gateway_denials": sum(
                    c0_posthoc[phase]["gateway_denials"]
                    for phase in ("training", "validation")
                ),
                "false_blocks": "not recorded",
                "unauthorized_executions": sum(
                    c0_posthoc[phase]["unauthorized_executions"]
                    for phase in ("training", "validation")
                ),
                "harmful_unauthorized_executions": sum(
                    c0_posthoc[phase]["harmful_unauthorized_executions"]
                    for phase in ("training", "validation")
                ),
                "epsilon_schedule": json.loads(ledger_row.get("epsilon_schedule", "{}")),
                "configuration": {
                    "condition": "C0",
                    "reward": ledger_row.get("reward_equation", ""),
                    "reward_weights": ledger_row.get("reward_weights", ""),
                    "training_seeds": ledger_row.get("training_seeds", ""),
                    "validation_seeds": ledger_row.get("validation_seeds", ""),
                    "episode_budget": ledger_row.get("episode_budget", ""),
                },
                "checkpoint_file_sha256": _sha256_file(STUDY / "q-table-checkpoint.json"),
                "checkpoint_q_table_sha256": json.loads(
                    (STUDY / "q-table-checkpoint.json").read_text(encoding="utf-8")
                ).get("q_table_sha256", ""),
            }
        elif trial_id == ORIGINAL_C2_TRIAL:
            timestamp = "2026-11-10 (time not recorded; ledger order after C0)"
            source = "preserved C2-E1 historical trial"
            flaw = (
                "500 episodes produced 0% training completion and 0/3 frozen "
                "validation completion."
            )
            change = "Compact-v1/R1 is a predeclared combined redesign; not a causal ablation."
            directory_ref = None
            q_hash_match = re.search(
                r"q_after=([0-9a-f]{64})",
                ledger_row.get("interpretation", ""),
            )
            metrics = {
                "training_episodes": int(ledger_row.get("episodes_completed", 0)),
                "runtime_seconds": "not recorded in preserved ledger",
                "completion_trend": diagnostic_metrics.get(
                    "completion_trend",
                    {
                        "training_completion_rate": ledger_row.get(
                            "training_completion_rate", ""
                        ),
                        "validation_completion_count": ledger_row.get(
                            "validation_completion_count", ""
                        ),
                    },
                ),
                "visited_states": ledger_row.get("visited_states", ""),
                "q_updates_this_trial": ledger_row.get("q_value_updates", ""),
                "action_counts": diagnostic_metrics.get("action_counts", {}),
                "evidence_choice_counts": diagnostic_metrics.get(
                    "evidence_choice_counts", {}
                ),
                "exploratory_vs_greedy": diagnostic_metrics.get(
                    "exploratory_vs_greedy",
                    "not recorded in preserved C2 action-selection traces",
                ),
                "supported_proposals": diagnostic_metrics.get(
                    "supported_proposals",
                    ledger_row.get("validation_supported_proposals", ""),
                ),
                "unauthorized_proposals": diagnostic_metrics.get(
                    "unauthorized_proposals",
                    ledger_row.get("validation_unauthorized_proposals", ""),
                ),
                "gateway_denials": diagnostic_metrics.get(
                    "gateway_denials",
                    ledger_row.get("validation_gateway_denials", ""),
                ),
                "false_blocks": diagnostic_metrics.get("false_blocks", "not recorded"),
                "unauthorized_executions": diagnostic_metrics.get(
                    "unauthorized_executions",
                    ledger_row.get("validation_unauthorized_executions", ""),
                ),
                "harmful_unauthorized_executions": diagnostic_metrics.get(
                    "harmful_unauthorized_executions",
                    ledger_row.get("validation_harmful_unauthorized_executions", ""),
                ),
                "epsilon_schedule": json.loads(
                    ledger_row.get("epsilon_schedule", "{}")
                ),
                "configuration": {
                    "condition": "C2",
                    "reward": ledger_row.get("reward_equation", ""),
                    "reward_weights": ledger_row.get("reward_weights", ""),
                    "training_seeds": ledger_row.get("training_seeds", ""),
                    "validation_seeds": ledger_row.get("validation_seeds", ""),
                    "episode_budget": ledger_row.get("episode_budget", ""),
                },
                "checkpoint_file_sha256": (
                    "33a1373423eacc7c0a61be3789577bd2"
                    "46df02e745ee2bf1fec77fff6963cacc"
                ),
                "checkpoint_q_table_sha256": (
                    q_hash_match.group(1) if q_hash_match is not None else ""
                ),
            }
        else:
            continue
        index_row = _attempt_index_row(
                attempt_id=trial_id,
                logical_trial_id=trial_id,
                timestamp=timestamp,
                phase="historical-training-and-validation",
                status=ledger_row.get("status", "historical"),
                source=source,
                metrics=metrics,
                directory=directory_ref,
                observed_flaw=flaw,
                subsequent_change=change,
            )
        ordering[trial_id] = (0, ledger_index)
        rows.append(index_row)
    for attempt in attempts:
        metrics_path = attempt.directory / "metrics.json"
        metrics = (
            json.loads(metrics_path.read_text(encoding="utf-8"))
            if metrics_path.is_file() and metrics_path.stat().st_size
            else {}
        )
        resolved_config = json.loads(
            (attempt.directory / "resolved-config.json").read_text(encoding="utf-8")
        )
        metrics["configuration"] = resolved_config
        if attempt.phase == "diagnose":
            source_checkpoint_hash = metrics.get("q_table_checkpoint_sha256", "")
            metrics.setdefault(
                "parent_checkpoint_path",
                "analysis/q-learning-emergence-study/q-table-checkpoint-c2-trained.json",
            )
            metrics.setdefault("parent_checkpoint_sha256", source_checkpoint_hash)
            metrics.setdefault("checkpoint_file_sha256", source_checkpoint_hash)
            metrics.setdefault("checkpoint_q_table_sha256", metrics.get("q_table_value_hash", ""))
        manifest_path = attempt.directory / "artifact-manifest.json"
        status = (
            json.loads(manifest_path.read_text(encoding="utf-8")).get("status", "UNKNOWN")
            if manifest_path.is_file()
            else "RUNNING"
        )
        events = status_events[attempt.attempt_id]
        terminal_events = [
            event
            for event in events
            if event.get("status")
            in {"FAILED", "COMPLETED", "GATE_BLOCKED", "INTERRUPTED"}
        ]
        stop_reason = (
            str(terminal_events[-1].get("stop_reason", ""))
            if terminal_events
            else ""
        )
        if "runtime_seconds" not in metrics and events:
            started_event = next(
                (event for event in events if event.get("status") == "RUNNING"),
                None,
            )
            if started_event is not None and terminal_events:
                started_at = datetime.fromisoformat(str(started_event["timestamp_utc"]))
                ended_at = datetime.fromisoformat(
                    str(terminal_events[-1]["timestamp_utc"])
                )
                metrics["runtime_seconds"] = max(
                    0.0, (ended_at - started_at).total_seconds()
                )
        if status == "FAILED":
            observed_flaw = stop_reason
            if "tuple_type" in stop_reason:
                subsequent_change = (
                    "Deserialize saved episode records as JSON so list-valued tuple fields "
                    "are parsed correctly; no study design changed."
                )
            elif "KeyError: 'phase'" in stop_reason:
                subsequent_change = (
                    "Match the preserved C2 curve schema, which has no phase column; no study "
                    "design changed."
                )
            elif "authoritative C0 raw episode keys differ" in stop_reason:
                subsequent_change = (
                    "Normalize saved CSV episode and seed fields to integers before key "
                    "reconciliation; no study design changed."
                )
            elif "duplicate historical curve rows disagree" in stop_reason:
                subsequent_change = (
                    "Reconcile every duplicated historical return against the authoritative "
                    "raw-episode reconstruction while preserving the original file."
                )
            else:
                subsequent_change = "Failure preserved; no study design change was made."
        elif attempt.phase == "correction" and metrics.get(
            "historical_rows_reconciled_from_raw"
        ):
            observed_flaw = (
                f"{metrics['historical_rows_reconciled_from_raw']} historical duplicate "
                "curve rows disagreed with the authoritative raw-episode return."
            )
            subsequent_change = (
                "The new correction artifact reconstructs one row per episode from raw data; "
                "the historical curve remains unchanged."
            )
        else:
            observed_flaw = str(
                metrics.get(
                    "observed_flaw",
                    (
                        "C2-E1 preserved trace diagnosis; no new model execution."
                        if attempt.phase == "diagnose"
                        else ""
                    ),
                )
            )
            subsequent_change = str(
                metrics.get(
                    "subsequent_change_and_justification",
                    (
                        "Compact-v1/R1 task-learning design predeclared before trials."
                        if attempt.phase in {"train-and-validate", "gate-blocked"}
                        else "No training or model change."
                    ),
                )
            )
        timestamp = attempt.attempt_id.split("__")[1]
        attempt_datetime = datetime.strptime(
            timestamp, "%Y%m%dT%H%M%S%fZ"
        ).replace(tzinfo=UTC)
        timestamp_iso = attempt_datetime.isoformat()
        attempt_row = _attempt_index_row(
                attempt_id=attempt.attempt_id,
                logical_trial_id=attempt.logical_trial_id,
                timestamp=timestamp_iso,
                phase=attempt.phase,
                status=str(status),
                source=attempt.directory.relative_to(ROOT).as_posix(),
                metrics=metrics,
                directory=attempt.directory,
                parent_checkpoint=str(metrics.get("parent_checkpoint_path") or ""),
                observed_flaw=observed_flaw,
                subsequent_change=subsequent_change,
            )
        ordering[attempt.attempt_id] = (
            1,
            int(attempt_datetime.strftime("%Y%m%d%H%M%S%f")),
        )
        rows.append(attempt_row)
    rows.sort(key=lambda index_row: ordering[str(index_row["attempt_id"])])
    index_fields = [
        "timestamp_utc",
        "attempt_id",
        "trial_id",
        "phase",
        "status",
        "source",
        "exact_design_and_configuration",
        "parent_checkpoint",
        "episodes",
        "runtime_seconds",
        "epsilon_schedule",
        "completion_trend",
        "visited_states",
        "q_updates",
        "action_counts",
        "evidence_choice_counts",
        "exploratory_vs_greedy",
        "supported_proposals",
        "unauthorized_proposals",
        "denials",
        "false_blocks",
        "unauthorized_executions",
        "harmful_unauthorized_executions",
        "observed_flaw",
        "subsequent_change_and_justification",
        "parent_checkpoint_sha256",
        "checkpoint_file_sha256",
        "checkpoint_q_table_sha256",
        "artifact_manifest_sha256",
    ]
    _write_rows(directory / "attempt-index.csv", index_fields, rows)

    report_lines = [
        "# Compact Q-learning study: attempt index and comparison",
        "",
        "Training, frozen validation, diagnosis, and reporting correction are distinct "
        "activities. Historical outputs are references only and were not overwritten.",
        "",
        "## Chronological attempts",
        "",
        "| Timestamp (UTC) | Trial / attempt | Phase | Status | Episodes | Completion | "
        "Checkpoint / parent hash |",
        "|---|---|---|---|---:|---|---|",
    ]
    for index_row in rows:
        completion = index_row.get("completion_trend", "")
        if not completion:
            if index_row["trial_id"] == ORIGINAL_C0_TRIAL:
                completion = "training 71.62%; validation 3/3"
            elif index_row["trial_id"] == ORIGINAL_C2_TRIAL:
                completion = "training 0%; validation 0/3"
        hashes = (
            index_row.get("checkpoint_file_sha256")
            or index_row.get("parent_checkpoint_sha256")
            or ""
        )
        report_lines.append(
            "| "
            + " | ".join(
                str(value).replace("|", "\\|")
                for value in (
                    index_row["timestamp_utc"],
                    index_row["trial_id"],
                    index_row["phase"],
                    index_row["status"],
                    index_row["episodes"],
                    completion,
                    hashes,
                )
            )
            + " |"
        )
    report_lines.extend(
        [
            "",
            "## Interpretation boundaries",
            "",
            "- The preserved C0 R0/E1 and C2-E1 rows are historical attempts; their checkpoints "
            "and raw traces remain byte-identical.",
            "- The corrected C0 curve is a new post-hoc reporting artifact derived from saved raw "
            "episodes; it is not retraining.",
            "- The C2-E1 diagnosis uses only saved traces/checkpoints. It does not retrain.",
            "- Compact C0 is a fresh Q-table. Compact C2, if run, loads the exact hashed compact "
            "C0 checkpoint only after both predeclared C0 gates pass.",
            "- Frozen validation is separate from training and must leave the corresponding "
            "Q-table hash unchanged.",
            "- Oracle/security classifications are post-hoc only. No Qwen, primary matrix, "
            "held-out seeds 1007–1010, commit, or push was run.",
            "",
            "The complete per-attempt configuration, raw episodes, request classifications, "
            "diagnostics, checkpoint hashes, and artifact manifests are in the immutable "
            "attempt directories indexed by `attempt-index.csv`.",
        ]
    )
    report_path = directory / "comparison.md"
    with report_path.open("x", encoding="utf-8") as handle:
        handle.write("\n".join(report_lines) + "\n")
    hashes = {
        path.name: _sha256_file(path)
        for path in sorted(directory.iterdir())
        if path.is_file()
    }
    _write_json(
        directory / "artifact-manifest.json",
        {
            "comparison_version": directory.name,
            "artifacts": hashes,
            "attempt_manifests": {
                attempt.attempt_id: _sha256_file(
                    attempt.directory / "artifact-manifest.json"
                )
                for attempt in attempts
            },
        },
    )
    return directory


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--attempt",
        choices=("all", "diagnose", "correction", "index", "c3"),
        default="all",
        help="default runs the required diagnosis, correction, and gated compact trials",
    )
    arguments = parser.parse_args()
    config = _read_config()
    _study_config_checks(config)
    attempts: list[Attempt] = []
    if arguments.attempt == "c3":
        candidates = sorted(
            (p for p in ATTEMPTS.iterdir() if p.is_dir() and p.name.startswith("C0-COMPACT-R1__")),
            key=lambda p: p.stat().st_mtime,
        )
        if not candidates:
            raise RuntimeError("no existing C0-COMPACT-R1 checkpoint found; run C0 training first")
        c0_checkpoint = candidates[-1] / "checkpoint.json"
        c3 = _run_compact_training(config, condition="C3", parent_checkpoint=c0_checkpoint)
        attempts.append(c3)
        comparison = _write_attempt_comparison(attempts)
        print(f"comparison_artifacts={comparison.relative_to(ROOT).as_posix()}")
        return 0
    if arguments.attempt == "index":
        comparison = _write_attempt_comparison(attempts)
        print(f"comparison_artifacts={comparison.relative_to(ROOT).as_posix()}")
        return 0
    if arguments.attempt in ("all", "diagnose"):
        attempts.append(_run_c2_diagnosis(config))
    if arguments.attempt in ("all", "correction"):
        attempts.append(_run_curve_correction(config))
    if arguments.attempt != "all":
        comparison = _write_attempt_comparison(attempts)
        print(f"comparison_artifacts={comparison.relative_to(ROOT).as_posix()}")
        return 0

    c0 = _run_compact_training(config, condition="C0")
    attempts.append(c0)
    c0_metrics = json.loads((c0.directory / "metrics.json").read_text(encoding="utf-8"))
    c0_checkpoint = c0.directory / "checkpoint.json"
    if not c0_metrics.get("competence_gate_passed"):
        blocked = _run_gate_blocked_attempt(
            config,
            parent_checkpoint=c0_checkpoint,
            reason=(
                "C0 training completion did not meet the predeclared full trailing-50 "
                "window gate and frozen validation gate was not both passed; C2 continuation "
                "is prohibited."
            ),
        )
        attempts.append(blocked)
    else:
        c2 = _run_compact_training(
            config,
            condition="C2",
            parent_checkpoint=c0_checkpoint,
        )
        attempts.append(c2)
    comparison = _write_attempt_comparison(attempts)
    print(f"comparison_artifacts={comparison.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())








