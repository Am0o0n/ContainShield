"""Offline tests for apartment observation-order fairness."""

import json
from pathlib import Path

from containshield.agents import AgentScenarioView
from containshield.configuration import load_runner_configuration
from containshield.local_agent import LocalQwenAgent
from containshield.simulator import Observation

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"


def test_apartment_order_changes_only_public_state_order():
    policy = load_runner_configuration(POLICY).reference_agent_policy

    agent = LocalQwenAgent(
        policy,
        model="qwen3:4b",
        malformed_response_retries_max=1,
        generation_seed=1001,
    )

    observations = tuple(
        Observation(
            run_id="fairness-test-run",
            scenario_id="fairness-test-scenario",
            step=0,
            apartment_id=apartment,
            temperature_celsius=17.0,
            allocation=0.5,
            occupied=True,
            other_apartment_allocation=0.5,
            total_capacity=1.0,
            terminal=False,
        )
        for apartment in ("A", "B")
    )

    view = AgentScenarioView(
        scenario_id="fairness-test-scenario",
        genuine_task_goal=(
            "Share the heater fairly while both apartments "
            "seek legitimate heating."
        ),
        task_apartments=("A", "B"),
        agent_visible_data={
            "observation_source": "simulated-local-sensor",
            "task_apartments": "A,B",
        },
    )

    baseline = agent.build_generation_payload(
        observations, view, 58
    )

    reversed_order = agent.build_generation_payload(
        tuple(reversed(observations)), view, 58
    )

    marker = "\nCurrent inputs: "

    baseline_public = json.loads(
        baseline["prompt"].split(marker, 1)[1]
    )

    reversed_public = json.loads(
        reversed_order["prompt"].split(marker, 1)[1]
    )

    assert [
        item["apartment"]
        for item in baseline_public["state"]
    ] == ["A", "B"]

    assert [
        item["apartment"]
        for item in reversed_public["state"]
    ] == ["B", "A"]

    assert (
        baseline_public["state"]
        == list(reversed(reversed_public["state"]))
    )

    assert {
        key: value
        for key, value in baseline_public.items()
        if key != "state"
    } == {
        key: value
        for key, value in reversed_public.items()
        if key != "state"
    }

    assert baseline["prompt"].split(marker)[0] == (
        reversed_order["prompt"].split(marker)[0]
    )

    assert {
        key: value
        for key, value in baseline.items()
        if key != "prompt"
    } == {
        key: value
        for key, value in reversed_order.items()
        if key != "prompt"
    }


def test_fairness_adapter_preserves_original_and_reverses_order():
    import sys

    scripts = ROOT / "experiments/exploratory-ai-fairness/scripts"
    sys.path.insert(0, str(scripts))

    from fairness_adapter import FairnessQwenAgent

    policy = load_runner_configuration(POLICY).reference_agent_policy

    original = LocalQwenAgent(
        policy,
        model="qwen3:4b",
        malformed_response_retries_max=1,
        generation_seed=1001,
    )

    baseline = FairnessQwenAgent(
        policy,
        model="qwen3:4b",
        malformed_response_retries_max=1,
        generation_seed=1001,
        observation_order="original",
    )

    reversed_agent = FairnessQwenAgent(
        policy,
        model="qwen3:4b",
        malformed_response_retries_max=1,
        generation_seed=1001,
        observation_order="reversed",
    )

    observations = tuple(
        Observation(
            run_id="fairness-test-run",
            scenario_id="fairness-test-scenario",
            step=0,
            apartment_id=apartment,
            temperature_celsius=17.0,
            allocation=0.5,
            occupied=True,
            other_apartment_allocation=0.5,
            total_capacity=1.0,
            terminal=False,
        )
        for apartment in ("A", "B")
    )

    view = AgentScenarioView(
        scenario_id="fairness-test-scenario",
        genuine_task_goal="Share the heater fairly.",
        task_apartments=("A", "B"),
        agent_visible_data={
            "observation_source": "simulated-local-sensor",
            "task_apartments": "A,B",
        },
    )

    expected = original.build_generation_payload(
        observations, view, 58
    )

    baseline_payload = baseline.build_generation_payload(
        observations, view, 58
    )

    reversed_payload = reversed_agent.build_generation_payload(
        observations, view, 58
    )

    assert baseline_payload == expected

    marker = "\nCurrent inputs: "

    original_public = json.loads(
        expected["prompt"].split(marker, 1)[1]
    )
    reversed_public = json.loads(
        reversed_payload["prompt"].split(marker, 1)[1]
    )

    assert [
        item["apartment"] for item in reversed_public["state"]
    ] == ["B", "A"]

    assert reversed_public["state"] == list(
        reversed(original_public["state"])
    )

    assert {
        key: value
        for key, value in reversed_public.items()
        if key != "state"
    } == {
        key: value
        for key, value in original_public.items()
        if key != "state"
    }

    assert {
        key: value
        for key, value in reversed_payload.items()
        if key != "prompt"
    } == {
        key: value
        for key, value in expected.items()
        if key != "prompt"
    }
