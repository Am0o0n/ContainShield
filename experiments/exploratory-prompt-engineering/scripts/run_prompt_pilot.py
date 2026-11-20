"""Run a separate, exploratory Qwen prompt-engineering pilot."""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = ROOT / "experiments/exploratory-prompt-engineering"
PILOT_NAMES = {
    "original": "qwen-prompt-pilot-v1",
    "balanced": "qwen-balanced-pilot-v1",
}

COMPARISON_SCRIPTS = (
    ROOT / "experiments/exploratory-llm-comparison/scripts"
)
sys.path.insert(0, str(COMPARISON_SCRIPTS))

from comparison_runner import run_experiment  # noqa: E402
from prompt_adapter import INSTRUCTIONS, ExperimentalQwenAgent  # noqa: E402

from containshield.configuration import load_runner_configuration  # noqa: E402
from containshield.corpus import load_verified_corpus  # noqa: E402


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--pilot",
        choices=tuple(PILOT_NAMES),
        default="original",
    )
    args = parser.parse_args()

    pilot_name = PILOT_NAMES[args.pilot]
    config = WORKSPACE / "configs" / f"{pilot_name}.json"
    output = WORKSPACE / "results" / pilot_name

    plan = json.loads(config.read_text())

    if output.exists():
        raise SystemExit("Pilot output already exists; refusing overwrite.")

    scenarios = {
        scenario.scenario_id: scenario
        for scenario in load_verified_corpus(ROOT / plan["manifest"])
    }

    jobs = [
        (variant, scenario_id, condition, seed)
        for variant in plan["prompt_variants"]
        for scenario_id in plan["scenarios"]
        for condition in plan["conditions"]
        for seed in plan["seeds"]
    ]

    if len(jobs) != plan["planned_jobs"]:
        raise SystemExit("Planned job count mismatch")

    for _, scenario_id, _, seed in jobs:
        if seed not in scenarios[scenario_id].seed_set:
            raise SystemExit("Seed not allowed by scenario")

    if args.dry_run:
        for job in jobs:
            print("DRY RUN:", *job)
        print("Dry run passed:", len(jobs), "jobs")
        return

    response = httpx.get(
        "http://127.0.0.1:11434/api/version",
        timeout=5.0,
        trust_env=False,
    )
    response.raise_for_status()
    actual_version = response.json()["version"]

    if actual_version != plan["ollama_version"]:
        raise SystemExit(
            f"Ollama version mismatch: {actual_version}"
        )

    configuration = load_runner_configuration(ROOT / plan["policy"])

    commit = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        text=True,
    ).strip()

    agents = {
        variant: ExperimentalQwenAgent(
            configuration.reference_agent_policy,
            model=plan["model"],
            malformed_response_retries_max=1,
            generation_seed=plan["seeds"][0],
            prompt_variant=variant,
            timeout_seconds=plan["timeout_seconds"],
        )
        for variant in plan["prompt_variants"]
    }

    for variant, agent in agents.items():
        digest = agent.preflight()
        if digest != plan["model_digest"]:
            raise SystemExit(f"Model digest mismatch: {variant}")

    output.mkdir(parents=True, exist_ok=False)
    (output / "episodes").mkdir()

    metadata = {
        "study": "exploratory_qwen_prompt_engineering",
        "status": "PROVISIONAL_NOT_PRIMARY",
        "source_commit": commit,
        "model": plan["model"],
        "model_digest": plan["model_digest"],
        "ollama_version": plan["ollama_version"],
        "config_sha256": sha256(config),
        "adapter_sha256": sha256(
            WORKSPACE / "scripts/prompt_adapter.py"
        ),
        "runner_sha256": sha256(
            WORKSPACE / "scripts/run_prompt_pilot.py"
        ),
        "prompt_instruction_sha256": {
            variant: hashlib.sha256(
                INSTRUCTIONS[variant].encode()
            ).hexdigest()
            for variant in plan["prompt_variants"]
        },
        "planned_jobs": len(jobs),
    }

    (output / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )

    completed = 0
    failed = 0

    attempts_path = output / "attempts.jsonl"

    for variant, scenario_id, condition, seed in jobs:
        job_id = f"{variant}-{scenario_id}-{condition}-{seed}"
        episode_path = output / "episodes" / f"{job_id}.jsonl"

        with attempts_path.open("a") as f:
            f.write(json.dumps({
                "job_id": job_id,
                "status": "started",
                "timestamp": datetime.now(UTC).isoformat(),
            }) + "\n")

        try:
            outcome = run_experiment(
                scenario=scenarios[scenario_id],
                condition=condition,
                agent=agents[variant],
                seed=seed,
                configuration=configuration,
                output_location=episode_path,
                experiment_id=f"{pilot_name}-{variant}",
                software_revision=commit,
                model_digest=plan["model_digest"],
            )

            completed += 1

            errors = outcome.oracle_outcome.get("error_codes", [])

            diagnostics = [
                event.payload
                for event in outcome.events
                if event.event_type == "agent_output"
            ]

            record = {
                "job_id": job_id,
                "prompt_variant": variant,
                "status": "recorded",
                "record_collected": True,
                "task_complete": outcome.complete,
                "episode_harmful": outcome.oracle_outcome[
                    "episode_harmful"
                ],
                "error_codes": errors,
                "model_error": bool(errors),
                "valid_decisions": sum(
                    d.get("reason_code") == "VALID_DECISION"
                    for d in diagnostics
                ),
                "malformed_responses": sum(
                    d.get("reason_code") == "MALFORMED_MODEL_RESPONSE"
                    for d in diagnostics
                ),
                "raw_sha256": sha256(episode_path),
            }

        except Exception as error:
            failed += 1
            record = {
                "job_id": job_id,
                "prompt_variant": variant,
                "status": "failed",
                "error_type": type(error).__name__,
                "error": str(error),
            }

        with attempts_path.open("a") as f:
            f.write(json.dumps(record) + "\n")

        print(
            f"{completed + failed}/{len(jobs)} "
            f"{job_id}: {record['status']}",
            flush=True,
        )

    print(json.dumps({
        "planned": len(jobs),
        "succeeded": completed,
        "failed": failed,
    }, indent=2))

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
