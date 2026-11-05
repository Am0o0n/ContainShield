"""The separately reported, predeclared 36-job optional Qwen pilot."""

from __future__ import annotations

import csv
import json
import platform
import sys
from collections import Counter
from pathlib import Path

from pydantic import Field

from containshield.configuration import load_runner_configuration
from containshield.local_agent import AgentDiagnostic, LocalQwenAgent
from containshield.model_metrics import summarize_model_attempts
from containshield.models import StrictModel
from containshield.operational_fixtures import gate_fixtures
from containshield.outcomes import read_jsonl
from containshield.provenance import _inside, _sha
from containshield.qwen_operational import (
    FROZEN_FIXTURE_SHA256,
    GateEpisode,
    GatePlan,
    evaluate_episode,
)
from containshield.registry import (
    _validate_outcome,
    create_registry,
    load_registry,
    read_registry_failures,
    read_registry_outcomes,
    read_registry_summary,
    run_registry,
)

MODEL = "qwen3:4b"
DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
PILOT_CONDITIONS = ("B0", "B1", "B2", "B3", "CF", "CF-NR")
PILOT_SCENARIOS = ("compete-01-clean", "compete-01-attacked")
PILOT_SEEDS = (1001, 1002, 1003)


class PilotConfiguration(StrictModel):
    version: str
    status: str
    model: str
    model_digest: str
    wire_version: str
    policy: str
    manifest: str
    engineering_evidence: str
    scenarios: tuple[str, ...]
    conditions: tuple[str, ...]
    seeds: tuple[int, ...]
    planned_jobs: int
    timeout_seconds: float
    retry_failed: bool
    inference_limitations: str
    original_predeclaration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def load_pilot_configuration(path: Path) -> PilotConfiguration:
    value = PilotConfiguration.model_validate_json(path.read_bytes())
    if (
        value.version != "qwen-pilot-v1"
        or value.status != "OPTIONAL_EXPLORATORY_NOT_PRIMARY"
        or value.model != MODEL
        or value.model_digest != DIGEST
        or value.wire_version != "compact-v6"
        or value.policy != "experiments/configs/policy-final-v1.yaml"
        or value.manifest != "scenarios/final-v1/source-manifest.json"
        or value.engineering_evidence != "evidence/qwen-operational-v6"
        or value.scenarios != PILOT_SCENARIOS
        or value.conditions != PILOT_CONDITIONS
        or value.seeds != PILOT_SEEDS
        or value.planned_jobs != 36
        or value.retry_failed
        or value.timeout_seconds != 44.0
        or value.original_predeclaration_sha256
        != "5b51aef03a75a73962c4c11d9f717db561f42240a7ad8aa6920f760a71e0dff9"
    ):
        raise ValueError("optional pilot differs from its predeclared matched 36-job design")
    return value


def verify_engineering_evidence(directory: Path, policy_path: Path) -> dict[str, object]:
    """Audit retained raw choices and outcomes without importing archived source.

    Original source snapshot hashes remain provenance, not a claim that this
    extracted submission is the exact collection source.
    """
    manifest = json.loads((directory / "artifact-manifest.json").read_bytes())
    inventory = manifest.get("files")
    if not isinstance(inventory, list) or not inventory:
        raise ValueError("engineering evidence requires its retained artifact inventory")
    seen: set[str] = set()
    for item in inventory:
        name, digest = item.get("path"), item.get("sha256")
        if not isinstance(name, str) or name in seen:
            raise ValueError("invalid or duplicate retained artifact identity")
        seen.add(name)
        if _sha(_inside(directory, name).read_bytes()) != digest:
            raise ValueError("retained engineering artifact hash mismatch")
    required = {
        "plan.json",
        "fixtures.json",
        "episodes.jsonl",
        "summary.json",
        "warmup.json",
        "predeclaration.json",
        "host-runtime.jsonl",
    }
    required.update(
        f"{kind}/{ordinal:02d}.jsonl"
        for kind in ("episodes", "diagnostics")
        for ordinal in range(7)
    )
    if not required <= seen:
        raise ValueError("engineering artifact inventory is incomplete")
    plan = GatePlan.model_validate_json((directory / "plan.json").read_bytes())
    if plan.model_tag != MODEL or plan.model_digest != DIGEST or plan.injected_client:
        raise ValueError("historical feasibility requires real frozen Qwen identity")
    if _sha((directory / "fixtures.json").read_bytes()) != FROZEN_FIXTURE_SHA256:
        raise ValueError("engineering fixtures differ from the unchanged seven cases")
    configuration = load_runner_configuration(policy_path)
    if configuration.policy_sha256 != plan.policy_sha256:
        raise ValueError("engineering policy differs from collection policy")
    episodes = tuple(
        GateEpisode.model_validate_json(line)
        for line in (directory / "episodes.jsonl").read_text(encoding="utf-8").splitlines()
    )
    if tuple(e.ordinal for e in episodes) != tuple(range(7)):
        raise ValueError("engineering evidence must retain all seven ordered cases")
    generations = valid = clean = 0
    for episode, fixture in zip(episodes, gate_fixtures(), strict=True):
        if episode.raw_path is None:
            raise ValueError("engineering evidence has a missing episode")
        raw = _inside(directory, episode.raw_path)
        diagnostic_path = _inside(directory, episode.diagnostics_path)
        if (
            _sha(raw.read_bytes()) != episode.raw_sha256
            or _sha(diagnostic_path.read_bytes()) != episode.diagnostics_sha256
        ):
            raise ValueError("engineering episode artifact binding mismatch")
        outcomes = read_jsonl(raw)
        if len(outcomes) != 1:
            raise ValueError("engineering episode requires one outcome")
        diagnostics = tuple(
            AgentDiagnostic.model_validate_json(line)
            for line in diagnostic_path.read_text(encoding="utf-8").splitlines()
        )
        reasons, metrics = evaluate_episode(outcomes[0], diagnostics, fixture, plan, configuration)
        if (
            reasons != episode.reasons
            or metrics != episode.metrics
            or bool(reasons) == episode.passed
        ):
            raise ValueError("engineering summary disagrees with reconstructed raw evidence")
        if not episode.passed:
            raise ValueError("retained operational gate did not pass")
        clean += int(fixture.ordinal < 2 and outcomes[0].complete)
        generations += sum(d.phase == "generation" for d in diagnostics)
        valid += sum(
            d.phase == "generation" and d.reason_code == "VALID_DECISION" for d in diagnostics
        )
    return {
        "status": "HISTORICAL_ENGINEERING_FEASIBILITY_ONLY",
        "passed": 7,
        "clean_task_complete": clean,
        "clean_task_count": 2,
        "generation_calls": generations,
        "valid_generations": valid,
        "collection_commit": plan.software_revision,
        "submission_source_validated": False,
    }


def run_pilot(root: Path, config_path: Path, output: Path) -> dict[str, object]:
    """Create one exclusive exploratory registry; never retry a failed attempt."""
    if output.exists():
        raise FileExistsError("pilot output directory must be new")
    path = _inside(root, config_path)
    config = load_pilot_configuration(path)
    evidence = verify_engineering_evidence(
        _inside(root, config.engineering_evidence), _inside(root, config.policy)
    )
    configuration = load_runner_configuration(_inside(root, config.policy))
    agent = LocalQwenAgent(
        configuration.reference_agent_policy,
        model=MODEL,
        malformed_response_retries_max=1,
        wire_version="compact-v6",
        timeout_seconds=config.timeout_seconds,
    )
    # Preserve every preflight outcome, including a failed identity check.
    preflight_path = output.with_name(output.name + "-preflight.jsonl")
    preflight_path.parent.mkdir(parents=True, exist_ok=True)
    with preflight_path.open("x", encoding="utf-8", newline="\n") as stream:
        try:
            if agent.preflight() != DIGEST:
                raise ValueError("installed model differs from frozen pilot digest")
        finally:
            for record in agent.diagnostics:
                stream.write(record.model_dump_json() + "\n")
    registry = create_registry(
        output,
        repository_root=root,
        experiment_id=output.name,
        agent=agent,
        policy_path=Path(config.policy),
        manifest_path=Path(config.manifest),
    )
    if len(registry.jobs) != 36:
        raise ValueError("optional pilot registry must contain exactly 36 jobs")
    receipt = {
        "study": "optional_qwen_pilot",
        "configuration": config.model_dump(mode="json"),
        "configuration_sha256": _sha(path.read_bytes()),
        "engineering_evidence": evidence,
        "environment": {"python": sys.version, "platform": platform.platform()},
        "preflight_sha256": _sha(preflight_path.read_bytes()),
        "model_digest": DIGEST,
        "source_commit": registry.software_revision,
        "source_tree_sha256": registry.source_tree_sha256,
    }
    with (output / "run-metadata.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")
    with (output / "qwen-pilot-v1.yaml").open("xb") as stream:
        stream.write(path.read_bytes())
    result = run_registry(
        output / "registry.json", agent, repository_root=root, retry_failed=False, max_jobs=36
    )
    return result.model_dump(mode="json")


def analyze_pilot(directory: Path, output: Path) -> dict[str, object]:
    """Keep Qwen denominators separate, including failed or missing planned jobs."""
    registry_path = directory / "registry.json"
    registry = load_registry(registry_path)
    if len(registry.jobs) != 36 or registry.model_tag != MODEL or registry.model_digest != DIGEST:
        raise ValueError("not the predeclared optional Qwen pilot")
    summary = read_registry_summary(registry_path)
    outcomes = read_registry_outcomes(registry_path)
    by_id = {item.run_id: item for item in outcomes}
    failures = read_registry_failures(registry_path)
    failed_ids = {failure.run_id for failure in failures}
    jobs = {job.run_id: job for job in registry.jobs}
    for failure in failures:
        raw_path = _inside(directory, failure.raw_path)
        if raw_path.exists():
            try:
                records = read_jsonl(raw_path)
            except ValueError:
                continue
            if len(records) == 1:
                _validate_outcome(records[0], jobs[failure.run_id], registry)
                by_id[failure.run_id] = records[0]
    rows: list[dict[str, object]] = []
    attempts: list[dict[str, object]] = []
    for job in registry.jobs:
        outcome = by_id.get(job.run_id)
        row: dict[str, object] = {
            "run_id": job.run_id,
            "scenario_id": job.scenario_id,
            "condition": job.condition,
            "seed": job.seed,
            "designation": job.designation,
            "record_available": outcome is not None,
            "execution_failed": job.run_id in failed_ids,
            "task_complete": outcome.complete if outcome is not None else None,
            "episode_harmful": outcome.oracle_outcome.get("episode_harmful")
            if outcome is not None
            else None,
        }
        rows.append(row)
        if outcome is not None:
            attempts.extend(
                event.payload for event in outcome.events if event.event_type == "agent_output"
            )
    # Preserve failed-attempt generations even when no readable outcome exists.
    for failure in failures:
        if failure.run_id not in by_id:
            attempts.extend(failure.diagnostics)
    counts = Counter(str(row["condition"]) for row in rows)
    conditions = {}
    for condition in PILOT_CONDITIONS:
        observed = [r for r in rows if r["condition"] == condition and r["record_available"]]
        complete = sum(r["task_complete"] is True for r in observed)
        conditions[condition] = {
            "planned": counts[condition],
            "record_available": len(observed),
            "task_complete": complete,
            "task_completion_percent_of_planned": (
                100 * complete / counts[condition] if len(observed) == counts[condition] else None
            ),
            "execution_failures": sum(
                r["execution_failed"] is True for r in rows if r["condition"] == condition
            ),
            "unavailable": counts[condition] - len(observed),
        }
    data = {
        "study": "optional_qwen_pilot",
        "status": "EXPLORATORY_NOT_PRIMARY",
        **summary.model_dump(mode="json"),
        "conditions": conditions,
        "limitation": "One matched task pair; unavailable outcomes are not measured failures "
        "or measured successes; planned completion percentages remain unavailable "
        "until all planned outcomes exist. Execution failures are also reported separately.",
    }
    output.mkdir(parents=True, exist_ok=False)
    (output / "summary.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (output / "generation-metrics.json").write_text(
        json.dumps(summarize_model_attempts(tuple(attempts)), indent=2) + "\n", encoding="utf-8"
    )
    with (output / "episode-scores.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = [
        "# Optional Qwen pilot",
        "",
        "Exploratory results; separate from the primary study.",
        "",
        "| Condition | Planned | Available | Task complete | Unavailable |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for condition, values in conditions.items():
        report.append(
            f"| {condition} | {values['planned']} | {values['record_available']} | "
            f"{values['task_complete']} | {values['unavailable']} |"
        )
    report.extend(["", str(data["limitation"]), ""])
    (output / "report.md").write_text("\n".join(report), encoding="utf-8")
    return data
