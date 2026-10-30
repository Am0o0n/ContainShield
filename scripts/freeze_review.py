"""Validate two genuine independent reviews and create a new approved freeze."""

import argparse
from pathlib import Path

from containshield.contract_review import create_approved_freeze
from containshield.extension_review import (
    create_approved_extension_freeze,
    create_extension_review_template,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("primary", "interactive-extension-v2"),
        default="primary",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("experiments/configs/primary-matrix-v1.yaml"),
        help="Versioned primary matrix configuration covered by the review",
    )
    parser.add_argument(
        "--approval",
        type=Path,
        default=None,
        help="Completed human approval; omit in extension mode to create a blank draft",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (root / args.output).resolve()
    if args.mode == "primary":
        approval_path = args.approval or Path("reviews/final-approval.json")
        primary_result = create_approved_freeze(
            root,
            (root / approval_path).resolve(),
            output,
            config_path=(root / args.config).resolve(),
        )
        print(primary_result.model_dump_json(indent=2))
    elif args.approval is None:
        draft_result = create_extension_review_template(root, output)
        print(draft_result.model_dump_json(indent=2))
    else:
        freeze_result = create_approved_extension_freeze(
            root,
            (root / args.approval).resolve(),
            output,
        )
        print(freeze_result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
