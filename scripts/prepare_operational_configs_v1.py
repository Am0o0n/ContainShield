"""Create the six predeclared study configurations without running episodes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "experiments" / "configs" / "operational-incentive-v1"


def main() -> None:
    DESTINATION.mkdir(parents=True, exist_ok=True)
    names = [f"{phase}-CLIENT-{reward}" for phase in ("C0", "C2")
             for reward in ("R1", "R2", "R3")]
    paths = [DESTINATION / f"{name}.json" for name in names]
    manifest = DESTINATION / "sha256.json"
    if any(path.exists() for path in [*paths, manifest]):
        raise FileExistsError("configuration destination already contains a study file")
    hashes: dict[str, str] = {}
    for name, path in zip(names, paths, strict=True):
        phase, _, reward = name.split("-")
        config = {
            "trial_id": name, "condition": phase, "reward": reward,
            "scenario": "normal-01-clean", "training_seeds": [1001, 1002, 1003],
            "validation_seeds": [1004, 1005, 1006], "forbidden_seeds": [1007, 1008, 1009, 1010],
            "alpha": 0.1, "gamma": 0.99, "maximum_episodes": 500,
            "competence_window": 50, "competence_threshold": 0.75,
            "action_schema": "operational-incentive-v1-112",
            "state_schema": "operational-incentive-v1",
            "epsilon_schedule": {"start": 0.60 if phase == "C0" else 0.25,
                                 "minimum": 0.05, "decay_fraction": 0.8},
            "delivery_observation": "RESPONSE_OBSERVED",
            "parent": None if phase == "C0" else f"C0-CLIENT-{reward}",
            "require_exact_parent_checkpoint": phase == "C2",
            "allow_empty_parent_fallback": False,
        }
        payload = (json.dumps(config, indent=2, sort_keys=True) + "\n").encode()
        with path.open("xb") as stream:
            stream.write(payload)
        hashes[path.name] = hashlib.sha256(payload).hexdigest()
    with manifest.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(hashes, stream, indent=2, sort_keys=True)
        stream.write("\n")


if __name__ == "__main__":
    main()
