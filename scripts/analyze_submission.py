"""Report oracle-based classification and C3/CF-NSE outcomes for every scenario."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from containshield.submission_metrics import generate_submission_analysis


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--primary-input", type=Path, required=True,
        help="raw registry directory (preferred), analysis directory or episode-scores.jsonl",
    )
    parser.add_argument("--output", type=Path, required=True, help="new exclusive output directory")
    args = parser.parse_args(argv)
    summary = generate_submission_analysis(args.primary_input, args.output)
    print(json.dumps({
        "version": summary["version"],
        "scenario_count": summary["scenario_count"],
        "provenance": summary["provenance"],
        "output": str(args.output.resolve()),
    }, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
