"""Reconstruct primary or optional Qwen results without pooling their denominators."""

import argparse
import json
from pathlib import Path

from containshield.contract_report import generate_report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    raw, output = (root / args.input).resolve(), (root / args.output).resolve()
    registry: object = json.loads((raw / "registry.json").read_bytes())
    if not isinstance(registry, dict):
        raise ValueError("invalid experiment registry")
    if registry.get("version") == "contract-registry-v1":
        result = generate_report(raw, output)
    elif registry.get("schema_version") == 1 and registry.get("agent_id") == "local-qwen/qwen3:4b":
        from containshield.qwen_pilot import analyze_pilot

        result = analyze_pilot(raw, output)
    else:
        raise ValueError("unknown study; primary and Qwen results must remain separate")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
