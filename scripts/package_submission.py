"""Create an exclusive submission ZIP from approved current inputs and selected evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from containshield.submission_bundle import create_submission_bundle


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, default=Path("dist/ContainShield1-submission.zip"))
    parser.add_argument("--data", type=Path, action="append", default=[])
    args = parser.parse_args()
    try:
        result = create_submission_bundle(
            args.root, args.output, additional_data=tuple(args.data),
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
