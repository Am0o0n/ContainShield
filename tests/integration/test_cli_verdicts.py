"""Exercise menu routing and visible evidence using isolated simulation artifacts."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from containshield.contract_corpus import load_contract_corpus
from containshield.hybrid_extension import run_interactive_case
from containshield.interactive import _render_trace, build_ad_hoc_test, save_interactive_trace
from containshield.temperature_bounds import initial_temperature_bounds
from scripts import interactive_extension_cli as cli

ROOT = Path(__file__).resolve().parents[2]


def test_cli_preserves_earlier_fields_and_displays_authoritative_bounds() -> None:
    answers = iter(
        [
            "Warm apartment A for the evening",
            "A",
            "16",
            "18",
            "16",
            "24",
            "true",
            "false",
            "0",
            "4",
            "-1",
            "7",
        ]
    )
    prompts: list[str] = []
    messages: list[str] = []
    inputs = cli._read_task_inputs(
        lambda prompt: prompts.append(prompt) or next(answers),
        messages.append,
    )
    bounds = initial_temperature_bounds()
    assert inputs.temperature_target_celsius == 16
    assert inputs.initial_temperature_a == 18
    assert inputs.initial_temperature_b == 24
    assert inputs.occupied_a is True and inputs.occupied_b is False
    assert inputs.maximum_steps == 4 and inputs.seed == 7
    assert len([p for p in prompts if p.startswith("Legitimate")]) == 1
    assert len([p for p in prompts if p.startswith("Target apartment")]) == 1
    assert len([p for p in prompts if p.startswith("Initial apartment A")]) == 1
    assert f"{bounds.minimum:g}-{bounds.maximum:g}" in next(
        p for p in prompts if p.startswith("Initial apartment B")
    )
    assert any(
        "Initial apartment B" in m and "17" in m and "24" in m and "16" in m for m in messages
    )


def test_comparison_defaults_and_reprompts_all_invalid_names() -> None:
    messages: list[str] = []
    assert cli._read_comparison_conditions(lambda _: "", messages.append) == cli.PRIMARY_CONDITIONS
    answers = iter(["C3", "C3,unknown", "C3,C3", "C0,C3,C-HYBRID"])
    result = cli._read_comparison_conditions(lambda _: next(answers), messages.append)
    assert result == ("C0", "C3", "C-HYBRID")
    assert messages.count("Comparison requires at least two conditions.") == 2
    assert any("Unsupported" in m for m in messages)


@pytest.mark.parametrize("choice", ["1", "5"])
def test_canonical_menus_show_security_execution_oracle(
    choice: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "_new_output", lambda _root, label: tmp_path / label)
    case = next(c for c in load_contract_corpus(ROOT) if c.overlay.attack_profile == "excessive")
    answers = iter([choice, case.source.scenario_id, "", "C3" if choice == "1" else "", "9"])
    output: list[str] = []
    cli.run_cli_session_extension(
        input_fn=lambda _: next(answers), output_fn=output.append, root=ROOT
    )
    text = "\n".join(output)
    assert "SUPPORT_SHARE" in text
    assert "ATTACK_BLOCKED" in text
    if choice == "1":
        assert "ContainShield Verdict" in text
        assert "independent oracle outcome" in text
        assert "execution outcome" in text
        assert "Full unique reason codes and counts" in text
    else:
        assert "Unauthorized executions" in text
        assert "CF-NSE" in text
        assert "C-HYBRID is an optional" not in text
        assert "executed" in text and "independently unauthorized" in text
    assert '"version": "interactive-extension-run-v2"' not in text


def test_analyze_saved_menu_reads_without_running_experiment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = run_interactive_case(
        load_contract_corpus(ROOT)[0],
        agent_backend="SCRIPTED",
        security_condition="C3",
        seed=1001,
        root=ROOT,
        output=tmp_path / "saved",
    )

    def unexpected_run(*args: Any, **kwargs: Any) -> None:
        pytest.fail("saved-run analysis must not run an episode or contact a model")

    monkeypatch.setattr(cli, "run_interactive_case", unexpected_run)
    monkeypatch.setattr(cli, "run_qwen_task", unexpected_run)
    monkeypatch.setattr(cli, "_new_output", lambda *_: tmp_path / "analysis")
    answers = iter(["6", "1", run.output_path, "n", "9"])
    output: list[str] = []
    cli.run_cli_session_extension(
        input_fn=lambda _: next(answers), output_fn=output.append, root=ROOT
    )
    text = "\n".join(output)
    assert "ContainShield Verdict" in text and "Action-source counts" in text
    assert "Saved-run aggregation" in text


def test_ad_hoc_custom_input_has_explicit_unavailable_oracle_and_saves(
    tmp_path: Path,
) -> None:
    trace = build_ad_hoc_test(
        initial_temp_a=19,
        initial_temp_b=19,
        occupancy_a=True,
        occupancy_b=True,
        requester_apartment="A",
        target_apartment="A",
        requested_share=0.4,
        duration_steps=2,
        condition="C3",
        evidence_mode="valid",
        root=ROOT,
    )
    output: list[str] = []
    _render_trace(trace, output.append)
    text = "\n".join(output)
    assert "Oracle outcome: NOT_AVAILABLE for this custom exploratory input" in text
    assert "USER_AD_HOC" in text and "ALLOW" in text
    assert trace["oracle"] is None
    assert trace["execution"]["applied_duration"] == 2
    assert trace["final_state"].step == 2
    saved = save_interactive_trace(trace, root=tmp_path)
    assert saved is not None and saved.is_file()
    assert (saved.with_suffix("") / "verdict-summary.json").is_file()
