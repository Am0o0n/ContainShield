"""Analyze saved exploratory interactive-extension-v2 runs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from containshield.hybrid_extension import analyze_hybrid_runs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--exploratory-merge",
        action="store_true",
        help="allow exploratory pooling across differing source/config bindings",
    )
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("analysis output must be new; derived evidence is never overwritten")
    summary = analyze_hybrid_runs(
        tuple(args.input),
        args.output,
        exploratory_merge=args.exploratory_merge,
    )
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
