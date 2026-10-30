"""Compare one canonical case across explicitly selected extension conditions."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import cast

from containshield.contract_corpus import load_contract_corpus
from containshield.hybrid_extension import (
    CONDITIONS,
    AgentBackend,
    SecurityCondition,
    run_interactive_comparison,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario-id", required=True)
    parser.add_argument("--agent-backend", choices=("SCRIPTED", "QWEN"), required=True)
    parser.add_argument(
        "--security-condition",
        choices=CONDITIONS,
        action="append",
        required=True,
        help="repeat to select the conditions to compare",
    )
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    root = args.root.resolve()
    output = args.output.resolve() if args.output.is_absolute() else (root / args.output).resolve()
    if output.exists():
        parser.error("comparison output must be new; extension runs are never overwritten")
    cases = load_contract_corpus(root)
    case = next((item for item in cases if item.source.scenario_id == args.scenario_id), None)
    if case is None:
        parser.error(f"unknown scenario ID: {args.scenario_id}")
    results = run_interactive_comparison(
        case,
        agent_backend=cast(AgentBackend, args.agent_backend),
        conditions=tuple(cast(SecurityCondition, item) for item in args.security_condition),
        seed=args.seed,
        output=output,
        root=root,
    )
    print(
        json.dumps(
            [item.manifest.model_dump(mode="json") for item in results],
            sort_keys=True,
        )
    )
    return 0 if all(item.manifest.status == "COMPLETE" for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
