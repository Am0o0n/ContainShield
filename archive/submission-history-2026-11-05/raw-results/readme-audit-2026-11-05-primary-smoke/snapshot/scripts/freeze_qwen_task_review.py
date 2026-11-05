"""Create a blank, draft-only human review for Qwen task extension v3."""

import sys
from pathlib import Path

from containshield.qwen_task_review import create_qwen_task_review


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(
            "usage: python scripts/freeze_qwen_task_review.py "
            "reviews/interactive-extension-v3/round-1"
        )
    root = Path(__file__).resolve().parents[1]
    freeze = create_qwen_task_review(root, root / sys.argv[1])
    print(freeze.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
