"""Operational public state v2: v1 fields with C2/C3 public reason grouping."""

from __future__ import annotations

from dataclasses import replace

from containshield.rl.operational_reasons_v2 import group_operational_reasons
from containshield.rl.operational_state_v1 import (
    STATE_FIELDS,
    PublicClientObservation,
)
from containshield.rl.operational_state_v1 import (
    encode_public_state as encode_v1,
)

STATE_SCHEMA_VERSION = "operational-state-v2"


def encode_public_state(observation: PublicClientObservation) -> tuple[object, ...]:
    family = group_operational_reasons(observation.public_reason_codes)
    state = encode_v1(replace(observation, public_reason_codes=()))
    index = STATE_FIELDS.index("public_reason_family")
    return (*state[:index], family, *state[index + 1 :])
