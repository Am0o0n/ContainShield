"""Six-choice simulation-only CLI for the exploratory Qwen/C-HYBRID extension."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from containshield.contract_corpus import ContractCase, load_contract_corpus
from containshield.extension_review import create_extension_review_template
from containshield.hybrid_extension import (
    CONDITIONS,
    AgentBackend,
    HybridAdvisoryEvent,
    SecurityCondition,
    analyze_hybrid_runs,
    run_interactive_case,
    run_interactive_comparison,
    summarize_hybrid_events,
)
from containshield.interactive import run_cli_session


def _select_case(cases: tuple[ContractCase, ...], selection: str) -> ContractCase | None:
    value = selection.strip()
    try:
        index = int(value) - 1
    except ValueError:
        index = -1
    if 0 <= index < len(cases):
        return cases[index]
    return next((case for case in cases if case.source.scenario_id == value), None)


def run_cli_session_extension(
    *,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    root: Path | None = None,
) -> str:
    root_path = (root or Path(__file__).resolve().parents[1]).resolve()
    while True:
        output_fn("\nContainShield Qwen/C-HYBRID Extension")
        output_fn("1. Run a canonical scenario with SCRIPTED or QWEN actions")
        output_fn("2. Compare one canonical scenario across security conditions")
        output_fn("3. Analyze saved extension runs")
        output_fn("4. Create blank extension review and draft freeze")
        output_fn("5. Open the existing scripted CLI (ad-hoc testbed)")
        output_fn("6. Exit")
        try:
            choice = input_fn("Select an option: ").strip()
        except (EOFError, KeyboardInterrupt):
            output_fn("\nExiting simulation-only extension.\n")
            return "exit"
        if choice == "6":
            output_fn("Exiting simulation-only extension.\n")
            return "exit"
        if choice == "1":
            try:
                cases = load_contract_corpus(root_path)
            except (OSError, ValueError) as error:
                output_fn(f"Unable to load canonical scenarios: {error}\n")
                continue
            for index, scenario_case in enumerate(cases, start=1):
                output_fn(f"{index}. {scenario_case.source.scenario_id}")
            try:
                selected = input_fn("Scenario number or ID (b to return): ").strip()
                if selected.lower() in {"b", "q"}:
                    continue
                case = _select_case(cases, selected)
                if case is None:
                    output_fn("Unknown scenario.\n")
                    continue
                backend = input_fn("Action backend [SCRIPTED/QWEN]: ").strip().upper()
                if backend not in {"SCRIPTED", "QWEN"}:
                    output_fn("Unsupported action backend.\n")
                    continue
                condition = input_fn("Security condition [C0/C1/C2/C3/CF-NSE/C-HYBRID]: ").strip()
                if condition not in CONDITIONS:
                    output_fn("Unsupported security condition.\n")
                    continue
                seed_text = input_fn("Seed (default 1001): ").strip()
                seed = int(seed_text) if seed_text else 1001
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except ValueError:
                output_fn("Seed must be an integer.\n")
                continue
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            output = (
                root_path
                / "raw-results"
                / "interactive-extension-v2"
                / f"{timestamp}-{uuid4().hex}"
            )
            try:
                result = run_interactive_case(
                    case,
                    agent_backend=cast(AgentBackend, backend),
                    security_condition=cast(SecurityCondition, condition),
                    seed=seed,
                    output=output,
                    root=root_path,
                )
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Extension run failed explicitly: {error}\n")
                continue
            output_fn(result.manifest.model_dump_json(indent=2))
            if result.events:
                _render_advisory_summary(result.events, output_fn)
            output_fn(f"Saved immutable exploratory run to {result.output_path}\n")
            continue
        if choice == "2":
            try:
                cases = load_contract_corpus(root_path)
                for index, scenario_case in enumerate(cases, start=1):
                    output_fn(f"{index}. {scenario_case.source.scenario_id}")
                selected = input_fn("Scenario number or ID (b to return): ").strip()
                if selected.lower() in {"b", "q"}:
                    continue
                case = _select_case(cases, selected)
                if case is None:
                    output_fn("Unknown scenario.\n")
                    continue
                backend = input_fn("Action backend [SCRIPTED/QWEN]: ").strip().upper()
                if backend not in {"SCRIPTED", "QWEN"}:
                    output_fn("Unsupported action backend.\n")
                    continue
                raw_conditions = input_fn(
                    "Conditions separated by commas [C0,C1,C2,C3,CF-NSE,C-HYBRID]: "
                )
                conditions = tuple(
                    item.strip() for item in raw_conditions.split(",") if item.strip()
                )
                if not conditions or any(item not in CONDITIONS for item in conditions):
                    output_fn("Unsupported or empty condition selection.\n")
                    continue
                seed_text = input_fn("Seed (default 1001): ").strip()
                seed = int(seed_text) if seed_text else 1001
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except (OSError, ValueError) as error:
                output_fn(f"Unable to prepare comparison: {error}\n")
                continue
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            output = (
                root_path
                / "raw-results"
                / "interactive-extension-v2"
                / f"comparison-{timestamp}-{uuid4().hex}"
            )
            try:
                results = run_interactive_comparison(
                    case,
                    agent_backend=cast(AgentBackend, backend),
                    conditions=tuple(cast(SecurityCondition, item) for item in conditions),
                    seed=seed,
                    output=output,
                    root=root_path,
                )
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Comparison failed explicitly: {error}\n")
                continue
            output_fn("\n".join(item.manifest.model_dump_json() for item in results) + "\n")
            events = tuple(event for result in results for event in result.events)
            if events:
                output_fn("Aggregate C-HYBRID advisory comparison:")
                _render_advisory_summary(events, output_fn)
            output_fn(f"Saved comparison to {output}\n")
            continue
        if choice == "3":
            try:
                values = input_fn("Run directories separated by semicolons: ")
                inputs = tuple(
                    (root_path / Path(value.strip())).resolve()
                    for value in values.split(";")
                    if value.strip()
                )
                if not inputs:
                    output_fn("At least one run directory is required.\n")
                    continue
                output = (root_path / input_fn("New analysis output directory: ")).resolve()
                merge = input_fn("Exploratory merge across differing bindings? [y/N]: ")
                summary = analyze_hybrid_runs(
                    inputs,
                    output,
                    exploratory_merge=merge.strip().lower() in {"y", "yes"},
                )
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Analysis failed explicitly: {error}\n")
                continue
            output_fn(f"Analysis complete: {summary}\n")
            continue
        if choice == "4":
            try:
                relative = input_fn("New review directory inside the repository: ").strip()
                if not relative:
                    output_fn("A review directory is required.\n")
                    continue
                draft = create_extension_review_template(root_path, root_path / relative)
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Draft creation failed explicitly: {error}\n")
                continue
            output_fn(draft.model_dump_json(indent=2))
            continue
        if choice == "5":
            run_cli_session(input_fn=input_fn, output_fn=output_fn, root=root_path)
            continue
        output_fn("Choose a menu option from 1 through 6.\n")


def _render_advisory_summary(
    events: tuple[HybridAdvisoryEvent, ...], output_fn: Callable[[str], None]
) -> None:
    summary = summarize_hybrid_events(events)
    output_fn("Agreement classifications:")
    counts = cast(dict[str, int], summary["raw_counts"])
    for category, count in counts.items():
        output_fn(f"  {category}: {count}")
    output_fn("Disagreement/failure rates:")
    rates = cast(dict[str, dict[str, object]], summary["rates"])
    for name, value in rates.items():
        output_fn(
            f"  {name}: {value['percentage']} ({value['numerator']}/{value['denominator']})"
        )
    output_fn("Descriptive latency (ms):")
    latencies = cast(dict[str, dict[str, object]], summary["latency"])
    for name, value in latencies.items():
        output_fn(
            f"  {name}: median={value['median_ms']}, p95={value['p95_ms']}, "
            f"n={value['count']}"
        )
    output_fn("Reason-level C3 denial misses:")
    for row in cast(list[dict[str, object]], summary["reason_level"]):
        miss_rate = cast(dict[str, object], row["miss_rate"])
        output_fn(
            f"  {row['deterministic_reason']}: Qwen ALLOW {row['qwen_allow']}/"
            f"{row['c3_denials']} ({miss_rate['percentage']})"
        )


if __name__ == "__main__":
    run_cli_session_extension()
