"""Validate two genuine independent reviews and create a new approved freeze."""

import argparse
from pathlib import Path

from containshield.contract_review import create_approved_freeze


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("experiments/configs/primary-matrix-v1.yaml"),
        help="Versioned primary matrix configuration covered by the review",
    )
    parser.add_argument("--approval", type=Path, default=Path("reviews/final-approval.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    result = create_approved_freeze(
        root,
        (root / args.approval).resolve(),
        (root / args.output).resolve(),
        config_path=(root / args.config).resolve(),
    )
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
