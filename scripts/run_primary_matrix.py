"""Run the primary matrix; final execution requires a matching human-approved freeze."""

import argparse
from pathlib import Path
from typing import Literal

from containshield.contract_registry import (
    create_plan,
    load_plan,
    run_plan,
    validate_primary_configuration,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path("experiments/configs/primary-matrix-v1.yaml")
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", choices=("provisional", "confirmatory"), default="confirmatory")
    parser.add_argument("--freeze", type=Path, default=Path("reviews/approved-freeze-v1.json"))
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
    else:
        create_plan(
            root,
            output,
            mode=mode,
            freeze_path=(root / args.freeze).resolve() if mode == "confirmatory" else None,
            config_path=config_path,
        )
    result = run_plan(root, output, max_jobs=args.max_jobs, retry_failed=args.retry_failed)
    print(result.model_dump_json(indent=2))
    return int(result.failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
