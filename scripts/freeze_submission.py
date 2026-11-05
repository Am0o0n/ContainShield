"""Record an explicit human-review attestation, or verify the current submission freeze."""

from __future__ import annotations

import argparse
from pathlib import Path

from containshield.submission_review import (
    DEFAULT_SUBMISSION_REVIEW,
    create_submission_review,
    submission_review_status,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, default=DEFAULT_SUBMISSION_REVIEW.parent)
    parser.add_argument("--reviewer", action="append", default=[])
    parser.add_argument("--date", dest="review_date")
    parser.add_argument("--attestation-file", type=Path)
    parser.add_argument("--dataset", type=Path, action="append", default=[])
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    output = args.output if args.output.is_absolute() else root / args.output
    if args.verify:
        status = submission_review_status(root, output / "freeze-manifest.json")
        print(status.model_dump_json(indent=2))
        return 0 if status.human_approved else 1
    if len(args.reviewer) != 2 or not args.review_date or args.attestation_file is None:
        parser.error("creation requires two --reviewer names, --date and --attestation-file")
    attestation_path = args.attestation_file
    if not attestation_path.is_absolute():
        attestation_path = root / attestation_path
    try:
        freeze = create_submission_review(
            root,
            output,
            reviewers=(args.reviewer[0], args.reviewer[1]),
            review_date=args.review_date,
            attestation=attestation_path.read_text(encoding="utf-8"),
            dataset_paths=tuple(args.dataset),
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(freeze.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
