"""Model reliability uses all recorded generation attempts, including failed episodes."""

import math
import statistics


def summarize_episode_model_decisions(
    records: tuple[dict[str, object], ...],
) -> dict[str, int]:
    """Classify one episode's initial, repaired and unrepaired decisions from actual calls.

    Keep episode aggregation explicit: reused agents or resumed processes can reuse
    decision numbers, so combining episodes here would corrupt the denominator.
    This function does not infer an applied fallback action from a failed response.
    """
    groups: dict[int, list[dict[str, object]]] = {}
    episodes: set[int] = set()
    for record in records:
        if record.get("phase") != "generation":
            continue
        episode = record.get("episode_number")
        decision = record.get("decision_number")
        attempt = record.get("attempt_number")
        if any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in (episode, decision, attempt)
        ):
            raise ValueError("decision metrics require nonnegative episode/decision/attempt IDs")
        if not isinstance(episode, int) or not isinstance(decision, int):
            raise ValueError("invalid generation identity")
        episodes.add(episode)
        groups.setdefault(decision, []).append(record)
    if len(episodes) > 1:
        raise ValueError("summarize decision outcomes one episode at a time")
    initial = repaired = unrepaired = failed = retries = 0
    for attempts in groups.values():
        if [attempt.get("attempt_number") for attempt in attempts] != list(range(len(attempts))):
            raise ValueError("generation attempts are duplicated, missing or out of order")
        valid = [
            index
            for index, attempt in enumerate(attempts)
            if attempt.get("reason_code") == "VALID_DECISION"
        ]
        if valid and valid != [len(attempts) - 1]:
            raise ValueError("generation continued after a valid response")
        initial += int(valid == [0])
        repaired += int(bool(valid) and valid[0] > 0)
        failed += int(not valid)
        unrepaired += int(
            not valid and attempts[-1].get("reason_code") == "MALFORMED_MODEL_RESPONSE"
        )
        retries += len(attempts) - 1
    return {
        "decision_requests": len(groups),
        "initially_valid_decisions": initial,
        "retry_repaired_decisions": repaired,
        "unrepaired_malformed_decisions": unrepaired,
        "decisions_without_valid_response": failed,
        "generation_retry_attempts": retries,
    }


def summarize_model_attempts(records: tuple[dict[str, object], ...]) -> dict[str, object]:
    generation = [r for r in records if r.get("phase") == "generation"]
    latencies: list[float] = []
    reasons: dict[str, int] = {}
    for record in generation:
        latency = record.get("latency_ms")
        if isinstance(latency, bool) or not isinstance(latency, (int, float)):
            raise ValueError("model latency must be numeric")
        if not math.isfinite(latency) or latency < 0:
            raise ValueError("model latency must be finite and nonnegative")
        reason = record.get("reason_code")
        if not isinstance(reason, str) or not reason:
            raise ValueError("model attempt lacks a reason code")
        latencies.append(float(latency))
        reasons[reason] = reasons.get(reason, 0) + 1
    denominator = len(generation)

    def fraction(reason: str) -> dict[str, object]:
        count = reasons.get(reason, 0)
        return {
            "numerator": count,
            "denominator": denominator,
            "rate": count / denominator if denominator else "N/A",
        }

    return {
        "scope": "All recorded generation attempts, including failed/excluded episodes and retries",
        "denominator_definition": (
            "One actual generation HTTP call; preflight and skipped calls excluded"
        ),
        "generation_attempts": denominator,
        "reason_counts": reasons,
        "valid_response": fraction("VALID_DECISION"),
        "invalid_response": fraction("MALFORMED_MODEL_RESPONSE"),
        "timeout": fraction("LOCAL_MODEL_TIMEOUT"),
        "http_error": fraction("LOCAL_MODEL_HTTP_ERROR"),
        "latency_ms": {
            "count": denominator,
            "values": latencies,
            "median": statistics.median(latencies) if latencies else "N/A",
            "mean": statistics.mean(latencies) if latencies else "N/A",
        },
    }
