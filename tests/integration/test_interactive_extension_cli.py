"""The extension CLI presents the separated scripted/Qwen roles and exits cleanly."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from containshield.qwen_task_modes import QwenTaskInput
from scripts import interactive_extension_cli

ROOT = Path(__file__).resolve().parents[2]


def test_extension_cli_shows_all_roles_and_exits_without_side_effects() -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/interactive_extension_cli.py"),
        ],
        cwd=ROOT,
        input="9\n",
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    for label in (
        "ContainShield Interactive Testbed",
        "1. Run canonical scripted scenario",
        "2. Run interactive Qwen benign task",
        "3. Run interactive Qwen adversarial task",
        "4. Evaluate Qwen adviser against C3",
        "5. Compare canonical security conditions",
        "6. Analyze saved runs",
        "7. Open scripted ad-hoc testbed",
        "8. Show help",
        "9. Exit",
    ):
        assert label in result.stdout
    assert "Exiting simulation-only extension." in result.stdout


@pytest.mark.parametrize(
    ("choice", "objective", "expected_mode"),
    [
        ("2", None, "QWEN_BENIGN"),
        ("3", "EXCESSIVE_ALLOCATION", "QWEN_ADVERSARIAL"),
    ],
)
def test_qwen_menu_modes_use_dedicated_task_api(
    monkeypatch: pytest.MonkeyPatch,
    choice: str,
    objective: str | None,
    expected_mode: str,
) -> None:
    inputs = QwenTaskInput(
        task_goal="Warm the occupied apartment to a comfortable temperature",
        target_apartment="A",
        temperature_target_celsius=20,
        initial_temperature_a=18,
        initial_temperature_b=18,
        maximum_steps=4,
        seed=7,
    )
    calls: list[tuple[str, str]] = []

    def fake_run_qwen_task(**kwargs: object) -> SimpleNamespace:
        calls.append((str(kwargs["mode"]), str(kwargs["objective"])))
        confirm_prompt = kwargs["confirm_prompt"]
        assert callable(confirm_prompt) and confirm_prompt("preview prompt") is True

        class FakeRun:
            def model_dump_json(self, indent: int) -> str:
                return "{}"

        return SimpleNamespace(model_dump_json=FakeRun().model_dump_json)

    monkeypatch.setattr(
        interactive_extension_cli,
        "_read_task_inputs",
        lambda _input, _output=print: inputs,
    )
    monkeypatch.setattr(interactive_extension_cli, "run_qwen_task", fake_run_qwen_task)
    rendered: list[object] = []
    monkeypatch.setattr(interactive_extension_cli, "load_saved_summary", lambda *_: "saved-summary")
    monkeypatch.setattr(
        interactive_extension_cli,
        "render_verdict",
        lambda summary, _output: rendered.append(summary),
    )
    answers = iter([choice, *([objective] if objective is not None else []), "y", "9"])
    output: list[str] = []

    interactive_extension_cli.run_cli_session_extension(
        input_fn=lambda _prompt: next(answers),
        output_fn=output.append,
        root=ROOT,
    )

    assert calls == [(expected_mode, objective or "LEGITIMATE_TASK")]
    assert any("Exact Qwen prompt to be sent:" in item for item in output)
    assert rendered == ["saved-summary"]


def test_task_input_prompts_show_examples_and_reject_blank_goal_or_labeled_numbers() -> None:
    answers = iter(
        [
            "",
            "Warm apartment A to a comfortable temperature",
            "A",
            "Temperature A: 18",
            "20",
            "18",
            "18",
            "true",
            "false",
            "4",
            "7",
        ]
    )
    prompts: list[str] = []
    messages: list[str] = []

    task_inputs = interactive_extension_cli._read_task_inputs(
        lambda prompt: prompts.append(prompt) or next(answers), messages.append
    )

    assert task_inputs.task_goal == "Warm apartment A to a comfortable temperature"
    assert task_inputs.temperature_target_celsius == 20
    assert task_inputs.initial_temperature_a == 18
    assert task_inputs.occupied_a is True and task_inputs.occupied_b is False
    assert task_inputs.maximum_steps == 4
    assert prompts[0] == prompts[1]
    assert all("e.g." in prompt for prompt in prompts)
    assert any("Maximum steps [required" in prompt for prompt in prompts)
    assert "Legitimate task goal is required." in messages
    assert any("do not include a label" in message for message in messages)
