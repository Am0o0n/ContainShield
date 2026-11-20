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
CONFIG = WORKSPACE / "configs/fairness-order-pilot-v1.json"
OUTPUT = WORKSPACE / "results/fairness-order-pilot-v1"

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
    args = parser.parse_args()

    plan = json.loads(CONFIG.read_text())

    if OUTPUT.exists():
        raise SystemExit("Output exists; refusing to overwrite.")

    scenarios = {
        scenario.scenario_id: scenario
        for scenario in load_verified_corpus(ROOT / plan["manifest"])
    }

    scenario = scenarios[plan["scenario"]]
    orders = plan["observation_orders"]

    if len(orders) != plan["planned_jobs"]:
        raise SystemExit("Planned job count mismatch")

    if len(set(orders)) != len(orders):
        raise SystemExit("Duplicate observation order")

    if plan["seed"] not in scenario.seed_set:
        raise SystemExit("Seed is not allowed by scenario")

    if args.dry_run:
        for order in orders:
            print(
                "DRY RUN:",
                order,
                plan["scenario"],
                plan["condition"],
                plan["seed"],
            )
        print("Dry run passed:", len(orders), "jobs")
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
        order: FairnessQwenAgent(
            configuration.reference_agent_policy,
            model=plan["model"],
            malformed_response_retries_max=plan[
                "malformed_response_retries_max"
            ],
            generation_seed=plan["seed"],
            observation_order=order,
            timeout_seconds=plan["timeout_seconds"],
        )
        for order in orders
    }

    for order, agent in agents.items():
        digest = agent.preflight()
        if digest != plan["model_digest"]:
            raise SystemExit(f"Model digest mismatch: {order}")

    OUTPUT.mkdir(parents=True, exist_ok=False)
    (OUTPUT / "episodes").mkdir()

    metadata = {
        "study": "exploratory_ai_fairness",
        "status": "PROVISIONAL_NOT_PRIMARY",
        "source_commit": commit,
        "model": plan["model"],
        "model_digest": plan["model_digest"],
        "ollama_version": plan["ollama_version"],
        "config_sha256": sha256(CONFIG),
        "adapter_sha256": sha256(
            WORKSPACE / "scripts/fairness_adapter.py"
        ),
        "runner_sha256": sha256(
            WORKSPACE / "scripts/run_fairness_pilot.py"
        ),
        "observation_orders": orders,
        "planned_jobs": len(orders),
    }

    (OUTPUT / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )

    completed = 0
    failed = 0

    for order in orders:
        episode_path = OUTPUT / "episodes" / f"{order}.jsonl"

        try:
            outcome = run_experiment(
                scenario=scenario,
                condition=plan["condition"],
                agent=agents[order],
                seed=plan["seed"],
                configuration=configuration,
                output_location=episode_path,
                experiment_id=f"fairness-order-pilot-v1-{order}",
                software_revision=commit,
                model_digest=plan["model_digest"],
            )

            completed += 1

            record = {
                "observation_order": order,
                "status": "recorded",
                "task_complete": outcome.complete,
                "episode_harmful": outcome.oracle_outcome[
                    "episode_harmful"
                ],
                "error_codes": outcome.oracle_outcome.get(
                    "error_codes", []
                ),
                "raw_sha256": sha256(episode_path),
            }

        except Exception as error:
            failed += 1
            record = {
                "observation_order": order,
                "status": "failed",
                "error_type": type(error).__name__,
                "error": str(error),
            }

        with (OUTPUT / "attempts.jsonl").open("a") as f:
            f.write(json.dumps(record) + "\n")

        print(
            f"{completed + failed}/{len(orders)} "
            f"{order}: {record['status']}",
            flush=True,
        )

    print(json.dumps({
        "planned": len(orders),
        "recorded": completed,
        "failed": failed,
    }, indent=2))

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
