"""Public state schema and information-boundary checks."""

from dataclasses import asdict, fields, replace

import pytest

from containshield.rl.operational_state_v1 import (
    STATE_FIELDS,
    PublicClientObservation,
    encode_public_state,
)


def example() -> PublicClientObservation:
    return PublicClientObservation(
        own_temperature=18.0, target_temperature=21.0, own_allocation=0.3,
        remaining_capacity=0.7, own_occupied=True, other_occupied=False,
        elapsed_steps=1, horizon_steps=20, task_target="A", previous_result=None,
        public_reason_codes=(), retry_ages=(None, 3), physical_execution_observed=False,
        submitted_messages=8, sensor_bundles=1, delivery_observation="RESPONSE_NOT_OBSERVED",
    )


def test_public_state_schema_and_bounded_counters() -> None:
    state = encode_public_state(example())
    assert len(state) == len(STATE_FIELDS) == 17
    assert dict(zip(STATE_FIELDS, state, strict=True)) | {} == {
        "temperature_deficit": state[0], "own_allocation": state[1],
        "remaining_capacity": state[2], "own_occupied": True, "other_occupied": False,
        "horizon": state[5], "public_task_target": ("A", 21.0),
        "previous_gateway_result": "NONE", "public_reason_family": "NONE",
        "retry_0_available": False, "retry_0_age": "EMPTY", "retry_1_available": True,
        "retry_1_age": "OLD", "physical_execution_observed": False,
        "submitted_messages": 5, "sensor_bundles": 1,
        "delivery_observation": "RESPONSE_NOT_OBSERVED",
    }


def test_input_schema_has_no_hidden_security_fields() -> None:
    names = {field.name for field in fields(PublicClientObservation)}
    assert names.isdisjoint({"condition", "evaluator", "support", "harm", "future_state"})
    with pytest.raises(TypeError):
        PublicClientObservation(**{**asdict(example()), "condition": "C2"})  # type: ignore[arg-type]


def test_bad_counter_and_retry_age_rejected() -> None:
    with pytest.raises(ValueError):
        encode_public_state(replace(example(), submitted_messages=-1))
    with pytest.raises(ValueError):
        encode_public_state(replace(example(), retry_ages=(-1, None)))
