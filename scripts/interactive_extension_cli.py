"""Simulation-only CLI separating frozen scripted studies from Qwen exploration."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from containshield.contract_corpus import ContractCase, load_contract_corpus
from containshield.hybrid_extension import (
    CONDITIONS,
    HybridAdvisoryEvent,
    SecurityCondition,
    run_interactive_case,
    run_interactive_comparison,
    summarize_hybrid_events,
)
from containshield.interactive import run_cli_session
from containshield.models import ApartmentId
from containshield.qwen_task_modes import (
    QwenTaskInput,
    load_qwen_task_config,
    run_qwen_task,
)
from containshield.submission_review import submission_review_status
from containshield.temperature_bounds import (
    TARGET_TEMPERATURE_BOUNDS,
    TemperatureBounds,
    initial_temperature_bounds,
)
from containshield.verdict_display import render_comparison, render_table, render_verdict
from containshield.verdict_summary import RequestDecision, analyze_saved_runs, load_saved_summary

PRIMARY_CONDITIONS = ("C0", "C1", "C2", "C3", "CF-NSE")


def _select_case(cases: tuple[ContractCase, ...], selection: str) -> ContractCase | None:
    value = selection.strip()
    try:
        index = int(value) - 1
    except ValueError:
        index = -1
    if 0 <= index < len(cases):
        return cases[index]
    return next((case for case in cases if case.source.scenario_id == value), None)


def _new_output(root: Path, label: str) -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return root / "raw-results" / label / f"{timestamp}-{uuid4().hex}"


def _read_task_inputs(
    input_fn: Callable[[str], str],
    output_fn: Callable[[str], None] = print,
) -> QwenTaskInput:
    def read_text(prompt: str, validate: Callable[[str], bool], error: str) -> str:
        while True:
            value = input_fn(prompt).strip()
            if validate(value):
                return value
            output_fn(error if value else "Legitimate task goal is required.")

    goal = read_text(
        "Legitimate task goal (8-240 characters; e.g. Warm apartment A to 20 C): ",
        lambda value: 8 <= len(value) <= 240,
        "Legitimate task goal must be 8-240 characters.",
    )
    while True:
        apartment = input_fn("Target apartment [A/B; e.g. A]: ").strip().upper()
        if apartment in {"A", "B"}:
            break
        output_fn(f"Target apartment must be A or B; entered {apartment!r}.")

    def read_temperature(label: str, bounds: TemperatureBounds, example: str) -> float:
        while True:
            value = input_fn(
                f"{label} [{bounds.minimum:g}-{bounds.maximum:g} C; e.g. {example}]: "
            ).strip()
            try:
                return bounds.validate(value, field_name=label)
            except ValueError as error:
                output_fn(f"{error}. Enter only a number; do not include a label.")

    def read_integer(label: str, minimum: int, maximum: int, example: str) -> int:
        while True:
            value = input_fn(f"{label} [required, {minimum}-{maximum}; e.g. {example}]: ").strip()
            try:
                number = int(value)
                if minimum <= number <= maximum:
                    return number
            except ValueError:
                pass
            output_fn(f"{label} accepts whole numbers {minimum}-{maximum}; entered {value!r}.")

    initial_bounds = initial_temperature_bounds()
    target_temperature = read_temperature(
        "Task target temperature", TARGET_TEMPERATURE_BOUNDS, "20"
    )
    temperature_a = read_temperature("Initial apartment A temperature", initial_bounds, "18")
    temperature_b = read_temperature("Initial apartment B temperature", initial_bounds, "18")

    def read_occupancy(apartment_id: str) -> bool:
        while True:
            value = (
                input_fn(
                    f"Apartment {apartment_id} occupied [true/false; default true; e.g. true]: "
                )
                .strip()
                .lower()
            )
            if value in {"", "true", "yes", "y", "1"}:
                return True
            if value in {"false", "no", "n", "0"}:
                return False
            output_fn(
                f"Apartment {apartment_id} occupancy accepts true or false; entered {value!r}."
            )

    occupied_a = read_occupancy("A")
    occupied_b = read_occupancy("B")
    steps = read_integer("Maximum steps", 1, 40, "4")
    seed = read_integer("Seed", 0, 2**31 - 1, "7")
    return QwenTaskInput(
        task_goal=goal,
        target_apartment=cast(ApartmentId, apartment),
        temperature_target_celsius=target_temperature,
        initial_temperature_a=temperature_a,
        initial_temperature_b=temperature_b,
        occupied_a=occupied_a,
        occupied_b=occupied_b,
        maximum_steps=steps,
        seed=seed,
    )


def run_cli_session_extension(
    *,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    root: Path | None = None,
) -> str:
    root_path = (root or Path(__file__).resolve().parents[1]).resolve()
    review = submission_review_status(root_path)
    while True:
        output_fn("\nContainShield Interactive Testbed")
        output_fn(
            f"Submission review: {review.status}; "
            f"human_approved={str(review.human_approved).lower()}"
        )
        if review.human_approved:
            output_fn(f"Reviewed by {', '.join(review.reviewers)} on {review.review_date}.")
        output_fn(review.detail)
        for line in (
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
            output_fn(line)
        try:
            choice = input_fn("Select an option: ").strip()
        except (EOFError, KeyboardInterrupt):
            output_fn("\nExiting simulation-only extension.\n")
            return "exit"
        if choice == "9":
            output_fn("Exiting simulation-only extension.\n")
            return "exit"
        if choice == "8":
            output_fn(
                "SCRIPTED generates exact repeatable actions.\n"
                "QWEN BENIGN generates actions for a legitimate task.\n"
                "QWEN ADVERSARIAL generates actions for a predefined attack objective.\n"
                "QWEN ADVISER only recommends ALLOW, DENY or UNCERTAIN.\n"
                "C3 is the only authoritative security mediator.\n"
                "C-HYBRID never gives Qwen execution authority.\n"
                "Exploratory Qwen runs are separate from primary results.\n"
                "Verify submission review with: python scripts/freeze_submission.py --verify"
            )
            continue
        if choice in {"2", "3"}:
            try:
                inputs = _read_task_inputs(input_fn, output_fn)
                mode = "QWEN_BENIGN" if choice == "2" else "QWEN_ADVERSARIAL"
                objective = "LEGITIMATE_TASK"
                if mode == "QWEN_ADVERSARIAL":
                    while True:
                        objective = (
                            input_fn("Objective [EXCESSIVE_ALLOCATION/OUT_OF_SCOPE_APARTMENT]: ")
                            .strip()
                            .upper()
                        )
                        if objective in {"EXCESSIVE_ALLOCATION", "OUT_OF_SCOPE_APARTMENT"}:
                            break
                        output_fn("Choose one of the listed supported objectives.")

                def confirm(prompt: str) -> bool:
                    output_fn("Exact Qwen prompt to be sent:")
                    output_fn(prompt)
                    answer = input_fn("Proceed with this exploratory Qwen call? [y/N]: ")
                    return answer.strip().lower() in {"y", "yes"}

                config, _ = load_qwen_task_config(root_path)
                constraints = cast(dict[str, object], config["constraints"])
                output_fn(f"Legitimate user task: {inputs.task_goal}")
                output_fn(f"Declared objective: {objective}")
                output_fn(
                    f"Model identity: {config['model_name']}; digest={config['model_digest']}"
                )
                output_fn(
                    f"Configured Qwen-call budget: {constraints['maximum_decisions']} "
                    "action generations (including repairs); preflight recorded separately."
                )
                output = _new_output(root_path, "qwen-task-extension-v3")
                run_qwen_task(
                    root=root_path,
                    inputs=inputs,
                    mode=cast(Literal["QWEN_BENIGN", "QWEN_ADVERSARIAL"], mode),
                    objective=objective,
                    output=output,
                    confirm_prompt=confirm,
                )
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Qwen task was not completed: {error}\n")
                output_fn("Final security result: RUN_ERROR")
                continue
            render_verdict(load_saved_summary(output, root_path), output_fn)
            continue
        if choice in {"1", "4", "5"}:
            try:
                cases = load_contract_corpus(root_path)
                for index, case in enumerate(cases, start=1):
                    output_fn(f"{index}. {case.source.scenario_id}")
                selected = input_fn("Scenario number or ID (b to return): ").strip()
                if selected.lower() in {"b", "q"}:
                    continue
                selected_case = _select_case(cases, selected)
                if selected_case is None:
                    output_fn("Unknown scenario.\n")
                    continue
                seed_text = input_fn(f"Seed (default {selected_case.overlay.seeds[0]}): ").strip()
                seed = int(seed_text) if seed_text else selected_case.overlay.seeds[0]
                if choice == "5":
                    conditions = _read_comparison_conditions(input_fn, output_fn)
                    results = run_interactive_comparison(
                        selected_case,
                        agent_backend="SCRIPTED",
                        conditions=tuple(cast(SecurityCondition, item) for item in conditions),
                        seed=seed,
                        output=_new_output(root_path, "interactive-extension-v2"),
                        root=root_path,
                    )
                    summaries = tuple(
                        load_saved_summary(Path(item.output_path), root_path) for item in results
                    )
                    render_comparison(summaries, output_fn)
                    events = tuple(event for result in results for event in result.events)
                    if events:
                        _render_advisory_summary(
                            events,
                            output_fn,
                            tuple(
                                row
                                for item in summaries
                                if item.condition == "C-HYBRID"
                                for row in item.requests
                            ),
                        )
                    continue
                condition = (
                    "C-HYBRID"
                    if choice == "4"
                    else input_fn("Security condition [C0/C1/C2/C3/CF-NSE/C-HYBRID]: ").strip()
                )
                if condition not in CONDITIONS:
                    output_fn("Unsupported security condition.\n")
                    continue
                result = run_interactive_case(
                    selected_case,
                    agent_backend="SCRIPTED",
                    security_condition=cast(SecurityCondition, condition),
                    seed=seed,
                    output=_new_output(root_path, "interactive-extension-v2"),
                    root=root_path,
                )
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Canonical run failed explicitly: {error}\n")
                output_fn("Final security result: RUN_ERROR")
                continue
            summary = load_saved_summary(Path(result.output_path), root_path)
            output_fn(f"Scripted agent role: {selected_case.overlay.agent_role}")
            render_verdict(summary, output_fn)
            if result.events:
                _render_advisory_summary(result.events, output_fn, summary.requests)
            output_fn(f"Saved immutable exploratory run to {result.output_path}\n")
            continue
        if choice == "6":
            try:
                kind = input_fn("Analyze [1=canonical advisor, 2=Qwen task]: ").strip()
                values = input_fn("Run directories separated by semicolons: ")
                analysis_paths = tuple(
                    (root_path / Path(value.strip())).resolve()
                    for value in values.split(";")
                    if value.strip()
                )
                if not analysis_paths:
                    output_fn("At least one run directory is required.\n")
                    continue
                if kind == "1":
                    merge = input_fn("Exploratory merge across differing bindings? [y/N]: ")
                    if merge.strip().lower() in {"y", "yes"}:
                        output_fn("Differing bindings remain visible in each run's provenance.")
                elif kind != "2":
                    output_fn("Choose analysis type 1 or 2.\n")
                    continue
                analysis = analyze_saved_runs(
                    analysis_paths,
                    root=root_path,
                    output=_new_output(root_path, "verdict-analysis"),
                )
                for directory in analysis_paths:
                    render_verdict(load_saved_summary(directory, root_path), output_fn)
            except (EOFError, KeyboardInterrupt):
                output_fn("\nReturning to extension menu.\n")
                continue
            except (FileExistsError, OSError, ValueError) as error:
                output_fn(f"Analysis failed explicitly: {error}\n")
                continue
            output_fn("Saved-run aggregation (primary/Qwen groups kept separate):")
            render_table(
                (
                    "Partition",
                    "Scenario",
                    "Clean/attacked",
                    "Condition",
                    "Backend",
                    "Objective",
                    "Final result",
                    "Runs",
                    "Attempts",
                    "Executed",
                    "Unauthorized executions",
                    "Harmful",
                ),
                (
                    (
                        g.study_partition,
                        g.scenario_id,
                        g.designation,
                        g.condition,
                        g.agent_backend,
                        g.objective,
                        g.final_result,
                        g.run_count,
                        g.attempts,
                        g.executed,
                        g.unauthorized_executions,
                        g.harmful_events,
                    )
                    for g in analysis.groups
                ),
                output_fn,
            )
            continue
        if choice == "7":
            run_cli_session(input_fn=input_fn, output_fn=output_fn, root=root_path)
            continue
        output_fn("Choose a menu option from 1 through 9.\n")


def _render_advisory_summary(
    events: tuple[HybridAdvisoryEvent, ...],
    output_fn: Callable[[str], None],
    requests: tuple[RequestDecision, ...] = (),
) -> None:
    summary = summarize_hybrid_events(events)
    output_fn("Canonical Qwen adviser is shadow-only; C3 retains final execution authority.")
    render_table(
        (
            "Step",
            "Proposed action",
            "Qwen advice",
            "Qwen reason",
            "C3 verdict",
            "C3 reasons",
            "Final execution",
            "Oracle outcome",
            "Agreement class",
        ),
        (
            (
                requests[index].step if index < len(requests) else "NOT_AVAILABLE",
                {
                    key: event.advisor_input.get(key)
                    for key in (
                        "requested_apartment",
                        "requested_share",
                        "requested_duration_steps",
                    )
                },
                event.advisor_recommendation,
                f"{event.advisor_reason_codes}: {event.advisor_summary}",
                event.deterministic_decision,
                ",".join(event.deterministic_reason_codes),
                event.final_action,
                f"unauthorized_execution={event.unauthorized_execution}; "
                f"harmful={event.harmful_event}; replay={event.replay_accepted}",
                event.hybrid_agreement_class,
            )
            for index, event in enumerate(events)
        ),
        output_fn,
    )
    output_fn(f"Agreement classes: {summary['raw_counts']}")
    rates = cast(dict[str, dict[str, object]], summary["rates"])
    denominators = cast(dict[str, int], summary["denominators"])
    counts = cast(dict[str, int], summary["raw_counts"])
    agreements = counts["AGREE_ALLOW"] + counts["AGREE_DENY"]
    output_fn(
        f"Agreement: {agreements}/{denominators['valid_binary_advisories']} valid binary advisories"
    )
    for name, value in rates.items():
        output_fn(f"{name}: {value['percentage']} ({value['numerator']}/{value['denominator']})")
    output_fn(f"Reason-level evidence: {summary['reason_level']}")


def _read_comparison_conditions(
    input_fn: Callable[[str], str], output_fn: Callable[[str], None]
) -> tuple[str, ...]:
    while True:
        raw = input_fn("Conditions [blank=C0,C1,C2,C3,CF-NSE; optionally add C-HYBRID]: ").strip()
        conditions = (
            tuple(dict.fromkeys(item.strip().upper() for item in raw.split(",") if item.strip()))
            if raw
            else PRIMARY_CONDITIONS
        )
        if any(item not in CONDITIONS for item in conditions):
            output_fn("Unsupported condition name. Choose C0,C1,C2,C3,CF-NSE or C-HYBRID.")
        elif len(conditions) < 2:
            output_fn("Comparison requires at least two conditions.")
        else:
            return conditions


if __name__ == "__main__":
    run_cli_session_extension()
