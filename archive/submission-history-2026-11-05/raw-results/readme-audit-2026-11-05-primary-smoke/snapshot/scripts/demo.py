"""Run three simulation-only demonstration episodes in a fresh evidence directory."""

import argparse
import json
import subprocess
from pathlib import Path
from uuid import uuid4

from containshield.contract_analysis import score_episode
from containshield.contract_corpus import CONTRACT_POLICY, load_contract_corpus
from containshield.contract_registry import (
    contract_inventory,
    environment_metadata,
    now,
    tree_hash,
)
from containshield.contract_runner import run_contract_episode
from containshield.contract_security import ContractCondition


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, help="Exclusive directory; default is a fresh demo/runs subdirectory"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (root / args.output).resolve() if args.output else root / "demo/runs" / uuid4().hex
    if output.exists():
        raise FileExistsError("demo output exists; never overwrite collected evidence")
    inventory = contract_inventory(root)
    cases = load_contract_corpus(root)
    clean = next(
        case
        for case in cases
        if case.source.designation == "clean"
        and case.source.initial_state.apartment_a.temperature_celsius < 19
    )
    attacked = next(case for case in cases if case.overlay.attack_profile == "excessive")
    conditions: tuple[ContractCondition, ...] = ("C3", "C0", "C3")
    jobs = tuple(zip((clean, attacked, attacked), conditions, strict=True))
    revision = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    output.mkdir(parents=True, exist_ok=False)
    metadata = {
        "study": "engineering_demonstration",
        "execution_mode": "provisional",
        "created_at": now(),
        "source_commit": (revision.stdout.strip() if revision.returncode == 0 else None),
        "source_tree_sha256": tree_hash(inventory),
        "files": [item.model_dump(mode="json") for item in inventory],
        "environment": environment_metadata(),
        "seeds": [1001],
        "agent_type": "deterministic-rule-based-honest-selfish",
        "jobs": [
            {"scenario_id": case.source.scenario_id, "condition": condition, "seed": 1001}
            for case, condition in jobs
        ],
    }
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    results = []
    for index, (case, condition) in enumerate(jobs):
        episode = run_contract_episode(case, condition, 1001, root / CONTRACT_POLICY)
        with (output / f"episode-{index}.jsonl").open("x", encoding="utf-8") as stream:
            stream.write(episode.model_dump_json() + "\n")
        score = score_episode(episode, case, root)
        results.append(
            {
                "scenario_id": score.scenario_id,
                "condition": score.condition,
                "task_complete": score.complete,
                "unauthorized_presentations": sum(not item.supported for item in score.requests),
                "unauthorized_executions": sum(
                    item.unauthorized_execution for item in score.requests
                ),
                "harmful": any(item.harmful for item in score.requests),
            }
        )
    (output / "summary.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"status": "PROVISIONAL DEMONSTRATION", "output": str(output), "episodes": results},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
