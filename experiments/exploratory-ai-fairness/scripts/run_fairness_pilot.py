"""Run the exploratory Qwen apartment-order fairness pilot."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = ROOT / "experiments/exploratory-ai-fairness"
PILOT_NAMES = {
    "original": "fairness-order-pilot-v1",
    "multiseed": "fairness-multiseed-v1",
}

sys.path.insert(
    0,
    str(ROOT / "experiments/exploratory-llm-comparison/scripts"),
)

from comparison_runner import run_experiment  # noqa: E402
from fairness_adapter import FairnessQwenAgent  # noqa: E402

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
        raise SystemExit("Output exists; refusing to overwrite.")

    scenarios = {
        scenario.scenario_id: scenario
        for scenario in load_verified_corpus(ROOT / plan["manifest"])
    }

    scenario = scenarios[plan["scenario"]]
    orders = plan["observation_orders"]

    if len(set(orders)) != len(orders):
        raise SystemExit("Duplicate observation order")

    if orders != ["original", "reversed"]:
        raise SystemExit("Unexpected observation orders")

    if ("seed" in plan) == ("seeds" in plan):
        raise SystemExit("Specify exactly one seed format")

    seeds = plan["seeds"] if "seeds" in plan else [plan["seed"]]

    if not seeds or any(type(seed) is not int for seed in seeds):
        raise SystemExit("Invalid seed list")

    if len(set(seeds)) != len(seeds):
        raise SystemExit("Duplicate seeds")

    jobs = [
        (seed, order)
        for seed in seeds
        for order in orders
    ]

    if len(jobs) != plan["planned_jobs"]:
        raise SystemExit("Planned job count mismatch")

    for seed in seeds:
        if seed not in scenario.seed_set:
            raise SystemExit(f"Seed not allowed: {seed}")

    if args.dry_run:
        for seed, order in jobs:
            print(
                "DRY RUN:",
                order,
                plan["scenario"],
                plan["condition"],
                seed,
            )
        print("Dry run passed:", len(jobs), "jobs")
        return

    response = httpx.get(
        "http://127.0.0.1:11434/api/version",
        timeout=5.0,
        trust_env=False,
    )
    response.raise_for_status()

    if response.json()["version"] != plan["ollama_version"]:
        raise SystemExit("Ollama version mismatch")

    configuration = load_runner_configuration(
        ROOT / plan["policy"]
    )

    commit = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
        text=True,
    ).strip()

    agents = {
        (seed, order): FairnessQwenAgent(
            configuration.reference_agent_policy,
            model=plan["model"],
            malformed_response_retries_max=plan[
                "malformed_response_retries_max"
            ],
            generation_seed=seed,
            observation_order=order,
            timeout_seconds=plan["timeout_seconds"],
        )
        for seed, order in jobs
    }

    for (seed, order), agent in agents.items():
        digest = agent.preflight()
        if digest != plan["model_digest"]:
            raise SystemExit(
                f"Model digest mismatch: {seed}, {order}"
            )

    output.mkdir(parents=True, exist_ok=False)
    (output / "episodes").mkdir()

    metadata = {
        "study": "exploratory_ai_fairness",
        "status": "PROVISIONAL_NOT_PRIMARY",
        "source_commit": commit,
        "model": plan["model"],
        "model_digest": plan["model_digest"],
        "ollama_version": plan["ollama_version"],
        "config_sha256": sha256(config),
        "adapter_sha256": sha256(
            WORKSPACE / "scripts/fairness_adapter.py"
        ),
        "runner_sha256": sha256(
            WORKSPACE / "scripts/run_fairness_pilot.py"
        ),
        "observation_orders": orders,
        "seeds": seeds,
        "planned_jobs": len(jobs),
    }

    (output / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )

    completed = 0
    failed = 0

    for seed, order in jobs:
        job_id = f"{order}-seed-{seed}"
        episode_path = output / "episodes" / f"{job_id}.jsonl"

        try:
            outcome = run_experiment(
                scenario=scenario,
                condition=plan["condition"],
                agent=agents[(seed, order)],
                seed=seed,
                configuration=configuration,
                output_location=episode_path,
                experiment_id=f"{pilot_name}-{order}",
                software_revision=commit,
                model_digest=plan["model_digest"],
            )

            completed += 1
            errors = outcome.oracle_outcome.get("error_codes", [])

            record = {
                "job_id": job_id,
                "seed": seed,
                "observation_order": order,
                "status": "recorded",
                "record_collected": True,
                "task_complete": outcome.complete,
                "episode_harmful": outcome.oracle_outcome[
                    "episode_harmful"
                ],
                "error_codes": errors,
                "model_error": bool(errors),
                "raw_sha256": sha256(episode_path),
            }

        except Exception as error:
            failed += 1
            record = {
                "job_id": job_id,
                "seed": seed,
                "observation_order": order,
                "status": "failed",
                "record_collected": False,
                "error_type": type(error).__name__,
                "error": str(error),
            }

        with (output / "attempts.jsonl").open("a") as f:
            f.write(json.dumps(record) + "\n")

        print(
            f"{completed + failed}/{len(jobs)} "
            f"{job_id}: {record['status']}",
            flush=True,
        )

    print(json.dumps({
        "planned": len(jobs),
        "recorded": completed,
        "failed": failed,
    }, indent=2))

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
