"""Collect paired C3/shadow-Qwen hidden cases or independently reanalyze saved evidence."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import cast

from containshield.hybrid_evaluation import analyze_hybrid_evidence, collect_hidden_hybrid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new exclusive output directory")
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument(
        "--maximum-advisories-per-scenario", type=int,
        help="explicit prefix sample; default queries every presentation in all six episodes",
    )
    parser.add_argument(
        "--analyze-only", type=Path, action="append",
        help="repeat saved collection/canonical run paths; makes no model calls",
    )
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    try:
        if args.analyze_only:
            if args.maximum_advisories_per_scenario is not None:
                parser.error("advice limits apply only to new collection")
            result = analyze_hybrid_evidence(root, tuple(args.analyze_only), args.output)
        else:
            result = collect_hidden_hybrid(
                root, args.output, seed=args.seed,
                maximum_advisories_per_scenario=args.maximum_advisories_per_scenario,
            )
    except (FileExistsError, ValueError, OSError) as error:
        parser.error(str(error))
    scenarios = cast(list[object], result["scenarios"])
    print(f"{result['status']}: {len(scenarios)} scenario rows; output={args.output}")
    return int(result.get("all_paired_trajectories_equal") is False)


if __name__ == "__main__":
    raise SystemExit(main())
