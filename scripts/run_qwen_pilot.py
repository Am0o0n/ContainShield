"""Run only the separately reported, predeclared 36-job optional compact-v6 pilot."""

import argparse
import json
from pathlib import Path

from containshield.execution_lease import keep_system_awake
from containshield.qwen_pilot import run_pilot


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--wire-version", choices=("compact-v6",), default="compact-v6")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("the optional pilot output directory must be new")
    receipt = args.output.with_name(args.output.name + "-host-runtime.jsonl")
    with keep_system_awake(receipt) as lease:
        lease.checkpoint("before-pilot")
        result = run_pilot(Path(__file__).resolve().parents[1], args.config, args.output)
        lease.checkpoint("after-pilot")
    print(json.dumps(result))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
