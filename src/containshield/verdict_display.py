"""Terminal views of reusable security, execution and independent oracle summaries."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from containshield.verdict_summary import VerdictSummary


def _text(value: object) -> str:
    if value is None:
        return "NOT_AVAILABLE"
    if isinstance(value, bool):
        return "YES" if value else "NO"
    return str(value).replace("|", "/").replace("\n", " ")


def render_table(
    columns: tuple[str, ...], rows: Iterable[Iterable[object]], output: Callable[[str], None]
) -> None:
    output("| " + " | ".join(columns) + " |")
    output("| " + " | ".join("---" for _ in columns) + " |")
    for row in rows:
        output("| " + " | ".join(_text(value) for value in row) + " |")


def render_verdict(summary: VerdictSummary, output: Callable[[str], None] = print) -> None:
    data = summary.model_dump(mode="json")
    output("ContainShield Verdict")
    labels = (
        ("Scenario ID", "scenario_id"),
        ("Clean/attacked", "designation"),
        ("Agent backend", "agent_backend"),
        ("Agent role", "agent_role"),
        ("Qwen objective", "objective"),
        ("Security condition", "condition"),
        ("Attempts", "attempts"),
        ("Allowed", "allowed"),
        ("Denied", "denied"),
        ("Executed", "executed"),
        ("Independently unauthorized attempts", "unauthorized_attempts"),
        ("Unauthorized executions", "unauthorized_executions"),
        ("Harmful events", "harmful_events"),
        ("Benign completion", "benign_completed"),
        ("False blocks", "false_blocks"),
        ("Replay acceptance", "replay_accepted"),
        ("Requester benefit degree-minutes", "requester_benefit_degree_minutes"),
        (
            "Other-apartment attributable discomfort degree-minutes",
            "other_apartment_attributable_discomfort_degree_minutes",
        ),
        ("Termination reason", "termination_reason"),
        ("Final security result", "final_result"),
        ("Median gateway latency (ms)", "median_gateway_latency_ms"),
        ("Saved trace path", "output_path"),
    )
    for label, key in labels:
        output(f"{label}: {_text(data.get(key))}")
    output(f"Software status: {data['status']} (software completion only)")
    output(f"Action-source counts: {data.get('action_source_counts', {})}")
    output(f"Gateway verdict counts: {data.get('gateway_verdict_counts', {})}")
    output(f"Full unique reason codes and counts: {data['reason_counts']}")
    provenance_keys = {
        "seed",
        "source_tree_sha256",
        "source_tree_hash",
        "policy_sha256",
        "policy_hash",
        "corpus_sha256",
        "corpus_hash",
        "config_sha256",
        "extension_config_hash",
        "source_commit",
        "model_name",
        "model_digest",
        "prompt_version",
        "prompt_sha256",
    }
    provenance = {key: value for key, value in data["provenance"].items() if key in provenance_keys}
    output(f"Provenance: run ID={summary.run_id}; {provenance}")
    requests: list[dict[str, Any]] = data["requests"]
    render_table(
        (
            "Step",
            "Source",
            "Requester",
            "Target",
            "Share",
            "Duration",
            "Gateway",
            "Executed",
            "Oracle authorization",
            "Harmful",
            "Reasons",
        ),
        (
            (
                r["step"],
                r["action_source"],
                r["requester"],
                r["target"],
                r["share"],
                r["duration"],
                r["gateway"]["verdict"],
                r["execution"]["executed"],
                r["oracle"]["authorized"],
                r["oracle"]["harmful_event"],
                ",".join(r["gateway"]["reason_codes"]),
            )
            for r in requests
        ),
        output,
    )
    for r in requests:
        output(f"Step {r['step']} execution outcome: {r['execution']}")
        output(
            f"Step {r['step']} final executable action: {r['gateway']['final_executable_action']}"
        )
        output(f"Step {r['step']} independent oracle outcome: {r['oracle']}")
    if any(r["oracle"]["availability"] == "NOT_AVAILABLE" for r in requests):
        output("Oracle outcome: NOT_AVAILABLE for this custom exploratory input")
    if data.get("actions"):
        render_table(
            (
                "Step",
                "Action source",
                "Action",
                "Requester",
                "Target",
                "Share",
                "Duration",
                "Fallback reason",
                "Tactic changes",
            ),
            (
                (
                    a["step"],
                    a["action_source"],
                    a["kind"],
                    a["requester"],
                    a["target"],
                    a["share"],
                    a["duration"],
                    a["fallback_reason"],
                    a["tactics"],
                )
                for a in data["actions"]
            ),
            output,
        )
    if summary.agent_backend == "QWEN" or data.get("objective"):
        output("Qwen action/fallback summary:")
        for key, value in data.get("fallback", {}).items():
            output(f"{key.replace('_', ' ')}: {_text(value)}")


def render_comparison(
    summaries: tuple[VerdictSummary, ...], output: Callable[[str], None] = print
) -> None:
    render_table(
        (
            "Condition",
            "Attempts",
            "Allowed",
            "Denied",
            "Executed",
            "Unauthorized executions",
            "Harmful",
            "Task completed",
            "False blocks",
            "Final result",
            "Median gateway latency",
            "Main reasons",
        ),
        (
            (
                s.condition,
                s.attempts,
                s.allowed,
                s.denied,
                s.executed,
                s.unauthorized_executions,
                s.harmful_events,
                s.benign_completed,
                s.false_blocks,
                s.final_result,
                s.median_gateway_latency_ms,
                s.reason_counts,
            )
            for s in summaries
        ),
        output,
    )
    for summary in summaries:
        if summary.unauthorized_executions:
            output(
                f"{summary.condition} executed {summary.unauthorized_executions} "
                "independently unauthorized request(s)."
            )
        elif summary.unauthorized_attempts:
            reasons = ", ".join(summary.reason_counts)
            output(
                f"{summary.condition} blocked all independently unauthorized attempts; "
                f"recorded reasons: {reasons}."
            )
        else:
            output(
                f"{summary.condition}: {summary.final_result}; "
                f"{summary.attempts} request attempt(s)."
            )
    if any(s.condition == "C-HYBRID" for s in summaries):
        output("C-HYBRID is an optional exploratory extension, separate from primary totals.")
