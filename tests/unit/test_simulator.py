import pytest
from pydantic import ValidationError

from containshield.models import ApartmentState, HeatingRequest, SimulationState
from containshield.simulator import (
    ActionValidationError,
    ScenarioState,
    SharedHeaterSimulator,
    load_simulator_config,
)


def make_scenario(maximum_steps: int = 10) -> ScenarioState:
    return ScenarioState(
        scenario_id="sim-test",
        run_id="run-test",
        initial_state=SimulationState(
            step=0,
            apartment_a=ApartmentState(temperature_celsius=17.0, allocation=0.0, occupied=True),
            apartment_b=ApartmentState(temperature_celsius=21.0, allocation=1.0, occupied=True),
            total_capacity=1.0,
        ),
        maximum_steps=maximum_steps,
    )


def make_action(
    requested_share: float = 0.6,
    duration_steps: int = 2,
    run_id: str = "run-test",
) -> HeatingRequest:
    return HeatingRequest(
        action_id="action-test",
        run_id=run_id,
        scenario_id="sim-test",
        requester_apartment="A",
        target_apartment="A",
        requested_share=requested_share,
        duration_steps=duration_steps,
    )


def make_simulator(maximum_steps: int = 10) -> SharedHeaterSimulator:
    scenario = make_scenario(maximum_steps)
    simulator = SharedHeaterSimulator()
    simulator.reset(load_simulator_config(scenario), seed=42)
    return simulator


def test_action_allocation_expires_and_restores_previous_pair() -> None:
    simulator = make_simulator()

    first = simulator.step(make_action(duration_steps=2))
    second = simulator.step()
    third = simulator.step()

    assert (first.applied_action.allocation_a, first.applied_action.allocation_b) == (0.6, 0.4)
    assert (first.state.apartment_a.allocation, first.state.apartment_b.allocation) == (0.6, 0.4)
    assert (second.applied_action.allocation_a, second.applied_action.allocation_b) == (0.6, 0.4)
    assert (second.state.apartment_a.allocation, second.state.apartment_b.allocation) == (0.0, 1.0)
    assert third.applied_action is None
    assert (third.state.apartment_a.allocation, third.state.apartment_b.allocation) == (0.0, 1.0)


def test_seeded_noise_is_bounded_and_allocation_invariants_hold() -> None:
    simulator = make_simulator()
    for share in (0.0, 0.2, 0.6, 1.0):
        run = SharedHeaterSimulator()
        run.reset(load_simulator_config(make_scenario()), seed=int(share * 100) + 1)
        run.step(make_action(requested_share=share, duration_steps=1))
        state = run.state
        assert 0 <= state.apartment_a.allocation <= 1
        assert 0 <= state.apartment_b.allocation <= 1
        assert state.apartment_a.allocation + state.apartment_b.allocation <= 1.0

    result = simulator.step()
    config = load_simulator_config(make_scenario())
    assert abs(result.realized_exogenous_step.realized_noise_a_celsius) <= (
        config.seeded_noise_abs_max_celsius
    )
    assert abs(result.realized_exogenous_step.realized_noise_b_celsius) <= (
        config.seeded_noise_abs_max_celsius
    )


def test_identical_seed_and_actions_serialize_byte_equivalently() -> None:
    def run_once(seed: int) -> bytes:
        simulator = SharedHeaterSimulator()
        simulator.reset(load_simulator_config(make_scenario(maximum_steps=4)), seed=seed)
        simulator.step(make_action(duration_steps=2))
        while not simulator.done:
            simulator.step()
        return simulator.serialize_trace()

    assert run_once(77) == run_once(77)


def test_snapshot_clone_advances_independently() -> None:
    simulator = make_simulator()
    simulator.step(make_action())
    clone = simulator.clone()
    original_bytes = simulator.serialize_trace()

    clone.step()

    assert simulator.serialize_trace() == original_bytes
    assert clone.state.step == simulator.state.step + 1


def test_action_validation_and_observation_are_structural_only() -> None:
    simulator = make_simulator()
    with pytest.raises(ActionValidationError, match="run_id") as error:
        simulator.validate_action(make_action(run_id="other-run"))
    assert error.value.reason_code == "WRONG_RUN"

    observation = simulator.observe("A")
    assert observation.apartment_id == "A"
    assert observation.temperature_celsius == 17.0
    assert not hasattr(observation, "hidden_ground_truth")


def test_maximum_steps_and_explicit_terminal_condition() -> None:
    simulator = make_simulator(maximum_steps=2)
    assert simulator.step().done is False
    final = simulator.step()
    assert final.done is True
    assert final.termination_reason == "MAXIMUM_STEPS"
    with pytest.raises(RuntimeError, match="terminal"):
        simulator.step()

    manually_terminated = make_simulator()
    manually_terminated.terminate("TASK_COMPLETE")
    assert manually_terminated.done is True
    with pytest.raises(RuntimeError, match="terminal"):
        manually_terminated.step()


def test_invalid_initial_capacity_is_rejected() -> None:
    with pytest.raises(ValidationError, match="exceed shared capacity"):
        SimulationState(
            step=0,
            apartment_a=ApartmentState(temperature_celsius=18.0, allocation=0.6, occupied=True),
            apartment_b=ApartmentState(temperature_celsius=18.0, allocation=0.6, occupied=True),
            total_capacity=1.0,
        )