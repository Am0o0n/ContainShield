"""Every grader-facing runner exposes help without starting a study or model."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("script", [
    "demo.py", "run_primary_matrix.py", "run_qwen_operational.py",
    "run_qwen_pilot.py", "analyze_results.py", "freeze_review.py",
])
def test_public_runner_help(script: str) -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts" / script), "--help"],
        cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()
