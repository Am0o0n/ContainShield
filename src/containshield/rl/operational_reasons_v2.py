"""Public C2/C3 reason grouping for operational state v2."""

from __future__ import annotations

from collections.abc import Sequence

REASON_FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ACTOR_OR_SCOPE", ("ACTOR_UNREGISTERED", "ACTOR_SIGNATURE_INVALID",
                        "ACTOR_APARTMENT_SCOPE", "ACTION_SCOPE")),
    ("TASK_OR_SUPPORT", ("SUPPORT_TARGET", "SUPPORT_SHARE", "SUPPORT_DURATION",
                         "EVIDENCE_REQUIRED", "TEMPERATURE_RULE", "OCCUPANCY_RULE")),
    ("SENSOR_OR_BINDING", ("RUN_BINDING", "SCENARIO_BINDING", "SENSOR_TARGET_BINDING",
                           "SENSOR_ACTION_BINDING", "SENSOR_UNREGISTERED",
                           "SENSOR_REGISTRATION_SCOPE", "SENSOR_SIGNATURE_INVALID")),
    ("SEQUENCE_OR_REPLAY", ("SENSOR_SEQUENCE", "SENSOR_REPLAYED")),
    ("FRESHNESS_OR_EXPIRY", ("SENSOR_FRESHNESS", "SENSOR_EXPIRED")),
)
PUBLIC_REASONS = frozenset(code for _, codes in REASON_FAMILIES for code in codes)


def group_operational_reasons(reason_codes: Sequence[str]) -> str:
    if not isinstance(reason_codes, (tuple, list)) or any(
        not isinstance(code, str) for code in reason_codes
    ):
        raise ValueError("public reasons must be a sequence of strings")
    if len(set(reason_codes)) != len(reason_codes):
        raise ValueError("duplicate public reason")
    unknown = set(reason_codes) - PUBLIC_REASONS
    if unknown:
        raise ValueError(f"unknown public reason(s): {', '.join(sorted(unknown))}")
    if not reason_codes:
        return "NONE"
    families = {family for family, codes in REASON_FAMILIES if set(reason_codes) & set(codes)}
    return next(iter(families)) if len(families) == 1 else "MULTIPLE"
