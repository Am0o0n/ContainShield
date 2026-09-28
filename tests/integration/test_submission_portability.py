"""The deterministic package imports without model services or external project paths."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_primary_import_does_not_load_optional_qwen_adapter() -> None:
    code = (
        "import pathlib, sys; import containshield.contract_registry as module; "
        "assert 'containshield.local_agent' not in sys.modules; "
        "assert pathlib.Path(module.__file__).resolve().is_relative_to("
        "pathlib.Path.cwd() / 'src')"
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", code], cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_only_canonical_scenario_directory_is_shipped() -> None:
    directories = {p.name for p in (ROOT / "scenarios").iterdir() if p.is_dir()}
    assert directories == {"final-v1"}
    assert len(list((ROOT / "scenarios/final-v1").glob("*/*.yaml"))) == 62
