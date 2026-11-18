
"""Run the separate 36-job exploratory Llama comparison."""

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from comparison_runner import run_experiment
from llama_local_agent import LocalLlamaAgent

from containshield.configuration import load_runner_configuration
from containshield.corpus import load_verified_corpus

SOURCE = Path(__file__).resolve().parents[3]
WORKSPACE = SOURCE / "experiments/exploratory-llm-comparison"
CONFIG = WORKSPACE / "configs/llama-pilot-v1.json"
OUTPUT = WORKSPACE / "results/llama-pilot-v1"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    plan = json.loads(CONFIG.read_text())

    if OUTPUT.exists():
        raise SystemExit("Output already exists. Refusing to overwrite.")

    commit = subprocess.check_output(
        ["git", "-C", str(SOURCE), "rev-parse", "HEAD"],
        text=True,
    ).strip()

    baseline_commit = plan["source_commit"]

    ancestor_check = subprocess.run(
        [
            "git", "-C", str(SOURCE),
            "merge-base", "--is-ancestor",
            baseline_commit, "HEAD"
        ],
        check=False,
    )

    if ancestor_check.returncode != 0:
        raise SystemExit(
            "Original ContainShield baseline is not in the current Git history"
        )

    expected_files = {
        "llama_local_agent.py":
            "8fe445dbf28a9d5389e99b415bd710113c3549b6426be0fe9b442be87904185c",
        "comparison_runner.py":
            "7a77d07a3af94e321f5ba44bce59532479311d28201eea1443aff61ee3aaebe0",
    }

    for name, expected in expected_files.items():
        actual = sha256(WORKSPACE / "scripts" / name)
        if actual != expected:
            raise SystemExit(f"Source fingerprint mismatch: {name}")

    configuration = load_runner_configuration(
        SOURCE / plan["policy"]
    )

    scenarios = {
        scenario.scenario_id: scenario
        for scenario in load_verified_corpus(
            SOURCE / plan["manifest"]
        )
    }

    agent = LocalLlamaAgent(
        configuration.reference_agent_policy,
        model=plan["model"],
        malformed_response_retries_max=1,
        wire_version="compact-v6",
        timeout_seconds=plan["timeout_seconds"],
    )

    digest = agent.preflight()

    if digest != plan["model_digest"]:
        raise SystemExit("Llama model digest mismatch")

    OUTPUT.mkdir(parents=True, exist_ok=False)
    (OUTPUT / "episodes").mkdir()

    metadata = {
        "study": "exploratory_llama_comparison",
        "status": "PROVISIONAL_NOT_PRIMARY",
        "source_commit": commit,
        "model": plan["model"],
        "model_digest": digest,
        "config_sha256": sha256(CONFIG),
        "adapter_sha256": sha256(
            WORKSPACE / "scripts/llama_local_agent.py"
        ),
        "runner_sha256": sha256(
            WORKSPACE / "scripts/comparison_runner.py"
        ),
        "planned_jobs": plan["planned_jobs"],
    }

    (OUTPUT / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n"
    )

    completed = 0
    failed = 0

    attempts_path = OUTPUT / "attempts.jsonl"

    for scenario_id in plan["scenarios"]:
        for condition in plan["conditions"]:
            for seed in plan["seeds"]:

                job_id = f"{scenario_id}-{condition}-{seed}"
                episode_path = OUTPUT / "episodes" / f"{job_id}.jsonl"

                started = {
                    "job_id": job_id,
                    "status": "started",
                    "timestamp": datetime.now(UTC).isoformat(),
                }

                with attempts_path.open("a") as f:
                    f.write(json.dumps(started) + "\n")

                try:
                    outcome = run_experiment(
                        scenario=scenarios[scenario_id],
                        condition=condition,
                        agent=agent,
                        seed=seed,
                        configuration=configuration,
                        output_location=episode_path,
                        experiment_id="llama-pilot-v1",
                        software_revision=commit,
                        model_digest=digest,
                    )

                    completed += 1

                    diagnostics = [
                        event.payload
                        for event in outcome.events
                        if event.event_type == "agent_output"
                    ]

                    errors = outcome.oracle_outcome.get("error_codes", [])

                    record = {
                        "job_id": job_id,
                        "status": "succeeded",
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
                        "status": "failed",
                        "error_type": type(error).__name__,
                        "error": str(error),
                    }

                with attempts_path.open("a") as f:
                    f.write(json.dumps(record) + "\n")

                print(
                    f"{completed + failed}/{plan['planned_jobs']} "
                    f"{job_id}: {record['status']}",
                    flush=True,
                )

    print(
        json.dumps(
            {
                "planned": plan["planned_jobs"],
                "succeeded": completed,
                "failed": failed,
                "pending": plan["planned_jobs"] - completed - failed,
            },
            indent=2,
        )
    )

    if failed > 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
