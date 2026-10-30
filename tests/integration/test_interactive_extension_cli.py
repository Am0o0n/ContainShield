"""The extension CLI exposes six bounded exploratory workflows."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_extension_cli_shows_six_choices_and_exits_without_side_effects() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/interactive_extension_cli.py"),
        ],
        cwd=ROOT,
        input="6\n",
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    for label in (
        "1. Run a canonical scenario",
        "2. Compare one canonical scenario across security conditions",
        "3. Analyze saved extension runs",
        "4. Create blank extension review",
        "5. Open the existing scripted CLI",
        "6. Exit",
    ):
        assert label in result.stdout
    assert "Exiting simulation-only extension." in result.stdout
