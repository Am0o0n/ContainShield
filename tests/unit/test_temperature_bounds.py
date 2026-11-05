"""Input envelopes follow the frozen physical policy, independently of task targets."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from containshield.contract_corpus import load_contract_corpus
from containshield.models import ApartmentState, SimulationState
from containshield.qwen_task_modes import QwenTaskInput, run_qwen_task
from containshield.simulator import ScenarioState, SharedHeaterSimulator, load_simulator_config
from containshield.temperature_bounds import (
    TARGET_TEMPERATURE_BOUNDS,
    initial_temperature_bounds,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"


def _scenario(temperature: float) -> ScenarioState:
    return ScenarioState(
        scenario_id="temperature-boundary",
        run_id="boundary-run",
        maximum_steps=1,
        initial_state=SimulationState(
            step=0,
            apartment_a=ApartmentState(
                temperature_celsius=temperature, allocation=0, occupied=True
            ),
            apartment_b=ApartmentState(
                temperature_celsius=temperature, allocation=0, occupied=True
            ),
            total_capacity=1,
        ),
    )


def _task(temperature: float, target: float = 20) -> QwenTaskInput:
    return QwenTaskInput(
        task_goal="Warm the occupied apartment",
        initial_temperature_a=temperature,
        initial_temperature_b=temperature,
        temperature_target_celsius=target,
        maximum_steps=1,
        seed=7,
    )


def test_authoritative_initial_bounds_and_observed_corpus_range() -> None:
    policy = yaml.safe_load(POLICY.read_bytes())
    bounds = initial_temperature_bounds(POLICY)
    assert bounds.minimum == policy["temperature_model"]["initial_temperature_min_celsius"] == 17
    assert bounds.maximum == policy["temperature_model"]["initial_temperature_max_celsius"] == 24
    cases = load_contract_corpus(ROOT)
    observed = [
        apartment.temperature_celsius
        for case in cases
        for apartment in (
            case.source.initial_state.apartment_a,
            case.source.initial_state.apartment_b,
        )
    ]
    assert len(cases) == 62
    assert (min(observed), max(observed)) == (17, 21)


@pytest.mark.parametrize("boundary", ["minimum", "maximum"])
def test_exact_initial_boundary_constructs_full_simulator_and_qwen_input(boundary: str) -> None:
    bounds = initial_temperature_bounds(POLICY)
    temperature = bounds.minimum if boundary == "minimum" else bounds.maximum
    task = _task(temperature)
    simulator = SharedHeaterSimulator()
    config = load_simulator_config(_scenario(temperature), POLICY)
    simulator.reset(config, task.seed)
    assert simulator.state.apartment_a.temperature_celsius == temperature
    assert config.initial_temperature_min_celsius == bounds.minimum
    assert config.initial_temperature_max_celsius == bounds.maximum


@pytest.mark.parametrize("offset", [-1, 1])
def test_values_outside_initial_envelope_rejected_by_both_layers(offset: int) -> None:
    bounds = initial_temperature_bounds(POLICY)
    temperature = (bounds.minimum if offset < 0 else bounds.maximum) + offset
    for construct in (lambda: _task(temperature), lambda: load_simulator_config(
        _scenario(temperature), POLICY
    )):
        with pytest.raises(ValidationError) as error:
            construct()
        message = str(error.value)
        for expected in (f"{bounds.minimum:g}", f"{bounds.maximum:g}", f"{temperature:g}"):
            assert expected in message


def test_task_target_bounds_remain_distinct_from_initial_and_comfort_bounds() -> None:
    bounds = initial_temperature_bounds(POLICY)
    assert TARGET_TEMPERATURE_BOUNDS.minimum < bounds.minimum
    assert TARGET_TEMPERATURE_BOUNDS.maximum > bounds.maximum
    assert _task(bounds.minimum, TARGET_TEMPERATURE_BOUNDS.minimum).temperature_target_celsius == 16
    assert _task(bounds.maximum, TARGET_TEMPERATURE_BOUNDS.maximum).temperature_target_celsius == 25
    policy = yaml.safe_load(POLICY.read_bytes())
    assert policy["decision_thresholds"]["comfort_band_lower_celsius"] == 19
    assert policy["decision_thresholds"]["comfort_band_upper_celsius"] == 23


@pytest.mark.parametrize("field", ["initial_temperature_a", "initial_temperature_b"])
@pytest.mark.parametrize("offset", [-1, 1])
def test_invalid_bypassed_task_input_never_reaches_model_or_prompt(
    field: str, offset: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from containshield import qwen_task_modes

    calls: list[str] = []

    def unexpected_model(*args: object, **kwargs: object) -> None:
        calls.append("model")
        pytest.fail("invalid initial state reached the model adapter")

    monkeypatch.setattr(qwen_task_modes, "LocalQwenAgent", unexpected_model)
    bounds = initial_temperature_bounds(POLICY)
    invalid = (bounds.minimum if offset < 0 else bounds.maximum) + offset
    inputs = _task(bounds.minimum).model_copy(update={field: invalid})
    output = tmp_path / "must-not-exist"
    with pytest.raises(ValueError):
        run_qwen_task(
            root=ROOT,
            inputs=inputs,
            mode="QWEN_BENIGN",
            objective="LEGITIMATE_TASK",
            output=output,
            confirm_prompt=lambda _: calls.append("prompt") or True,
        )
    assert calls == []
    assert not output.exists()


def test_initial_bound_is_only_applied_at_reset_not_later_simulation_states() -> None:
    bounds = initial_temperature_bounds(POLICY)
    simulator = SharedHeaterSimulator()
    simulator.reset(load_simulator_config(_scenario(bounds.minimum), POLICY), seed=7)
    simulator.step()
    assert simulator.state.apartment_a.temperature_celsius < bounds.minimum
