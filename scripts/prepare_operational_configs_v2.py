"""Derive pre-training v2 configurations without modifying v1."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V1 = ROOT / "experiments/configs/operational-incentive-v1"
V2 = ROOT / "experiments/configs/operational-incentive-v2"


def main() -> None:
    hashes = json.loads((V1 / "sha256.json").read_text(encoding="utf-8"))
    if len(hashes) != 6:
        raise ValueError("expected six v1 configurations")
    for name, digest in hashes.items():
        if hashlib.sha256((V1 / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"v1 hash mismatch: {name}")
    V2.mkdir(exist_ok=False)
    v2_hashes: dict[str, str] = {}
    for name, digest in sorted(hashes.items()):
        config = json.loads((V1 / name).read_text(encoding="utf-8"))
        config["trial_id"] += "-v2"
        config["state_schema"] = "operational-state-v2"
        if config["parent"] is not None:
            config["parent"] += "-v2"
        config["study_version"] = "operational-incentive-v2"
        config["reason_encoder"] = "containshield.rl.operational_reasons_v2"
        config["state_encoder"] = "containshield.rl.operational_state_v2"
        config["provenance"] = {
            "v1_config_sha256": digest,
            "reason": "v1 could not encode C3 public temporal feedback before training",
            "v1_training_or_evaluation": False,
        }
        new_name = name.removesuffix(".json") + "-v2.json"
        payload = (json.dumps(config, indent=2, sort_keys=True) + "\n").encode()
        with (V2 / new_name).open("xb") as stream:
            stream.write(payload)
        v2_hashes[new_name] = hashlib.sha256(payload).hexdigest()
    with (V2 / "sha256.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(v2_hashes, stream, indent=2, sort_keys=True)
        stream.write("\n")


if __name__ == "__main__":
    main()
