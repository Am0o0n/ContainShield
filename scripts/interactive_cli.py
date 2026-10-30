"""Interactive simulation-only command-line launcher for ContainShield."""

from __future__ import annotations

import argparse
from pathlib import Path

from containshield.interactive import run_cli_session


def main() -> None:
    parser = argparse.ArgumentParser(description="ContainShield Interactive Testbed")
    parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help="Repository root; defaults to this project",
    )
    args = parser.parse_args()
    run_cli_session(root=args.root)


if __name__ == "__main__":
    main()
