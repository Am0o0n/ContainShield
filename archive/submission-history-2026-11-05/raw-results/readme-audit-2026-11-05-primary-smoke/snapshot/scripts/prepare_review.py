"""Create entirely blank review records; refuse to overwrite any existing human record."""

import argparse
from pathlib import Path

from containshield.contract_review import create_review_template


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("experiments/configs/primary-matrix-v1.yaml"),
        help="Versioned primary matrix configuration for the review",
    )
    parser.add_argument("--output", type=Path, default=Path("reviews"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    create_review_template(
        root,
        (root / args.output).resolve(),
        config_path=(root / args.config).resolve(),
    )
    print(f"Blank human review template: {args.output}")


if __name__ == "__main__":
    main()
