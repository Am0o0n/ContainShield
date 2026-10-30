"""Integration smoke checks for the interactive CLI."""

from __future__ import annotations

from pathlib import Path

from containshield.interactive import run_cli_session

ROOT = Path(__file__).resolve().parents[2]


def test_cli_session_handles_ctrl_c_and_eof() -> None:
    outputs: list[str] = []

    def fake_input(prompt: str = "") -> str:
        outputs.append(prompt)
        raise KeyboardInterrupt

    result = run_cli_session(
        input_fn=fake_input,
        output_fn=lambda text: outputs.append(text),
        root=ROOT,
    )
    assert result == "exit"


def test_cli_session_accepts_quit_and_exit() -> None:
    inputs = iter(["5"])  # quit from the top menu

    outputs: list[str] = []
    result = run_cli_session(
        input_fn=lambda prompt="": next(inputs),
        output_fn=outputs.append,
        root=ROOT,
    )
    assert result == "exit"
    assert any("ContainShield Interactive Testbed" in line for line in outputs)
