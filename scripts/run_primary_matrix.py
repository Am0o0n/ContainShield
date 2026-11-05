"""Run the primary matrix; final execution requires a matching contract snapshot."""

import argparse
from pathlib import Path
from typing import Literal

from containshield.contract_registry import (
    DEFAULT_MATRIX_CONFIG,
    create_plan,
    load_plan,
    run_plan,
    validate_primary_configuration,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path(DEFAULT_MATRIX_CONFIG)
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", choices=("provisional", "confirmatory"), default="confirmatory")
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--max-jobs", type=int)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    validate_primary_configuration(root, (root / args.config).resolve())
    config_path = (root / args.config).resolve()
    config_relative = config_path.relative_to(root).as_posix()
    output = (root / args.output).resolve()
    mode: Literal["provisional", "confirmatory"] = (
        "provisional" if args.mode == "provisional" else "confirmatory"
    )
    if args.resume:
        plan = load_plan(output, live_root=root)
        if plan.mode != mode:
            parser.error("resume mode must match the immutable plan")
        if plan.matrix_config_path != config_relative:
            parser.error("resume configuration must match the immutable plan")
        if args.snapshot is not None:
            snapshot_relative = (root / args.snapshot).resolve().relative_to(root).as_posix()
            if plan.contract_snapshot_path != snapshot_relative:
                parser.error("resume contract snapshot must match the immutable plan")
    else:
        if mode == "confirmatory" and args.snapshot is None:
            parser.error("confirmatory execution requires --snapshot")
        create_plan(
            root,
            output,
            mode=mode,
            config_path=config_path,
            contract_snapshot_path=(root / args.snapshot).resolve()
            if args.snapshot is not None
            else None,
        )
    result = run_plan(root, output, max_jobs=args.max_jobs, retry_failed=args.retry_failed)
    print(result.model_dump_json(indent=2))
    return int(result.failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
