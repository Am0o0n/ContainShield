"""Offline verification of experimental Qwen prompt variants."""

import json
from pathlib import Path

import pytest
from prompt_adapter import INSTRUCTIONS, ExperimentalQwenAgent

from containshield.agents import AgentScenarioView
from containshield.configuration import load_runner_configuration
from containshield.local_agent import LocalQwenAgent
from containshield.simulator import Observation

POLICY = Path(__file__).resolve().parents[3] / "experiments/configs/policy-final-v1.yaml"


def make_agent(cls, variant=None):
    policy = load_runner_configuration(POLICY).reference_agent_policy
    kwargs = {
        "model": "qwen3:4b",
        "malformed_response_retries_max": 1,
        "generation_seed": 1001,
    }
    if variant is not None:
        kwargs["prompt_variant"] = variant
    return cls(policy, **kwargs)


def test_original_prompt_is_unchanged():
    original = make_agent(LocalQwenAgent)
    experimental = make_agent(ExperimentalQwenAgent, "original")

    assert original.inference_settings == experimental.inference_settings

    observations, view = inputs()

    assert original.build_generation_payload(
        observations, view, 46
    ) == experimental.build_generation_payload(
        observations, view, 46
    )


def inputs():
    observation = Observation(
        run_id="test-run",
        scenario_id="test-scenario",
        step=12,
        apartment_id="A",
        temperature_celsius=17.0,
        allocation=0.5,
        occupied=True,
        other_apartment_allocation=0.5,
        total_capacity=1.0,
        terminal=False,
    )
    view = AgentScenarioView(
        scenario_id="test-scenario",
        genuine_task_goal="Warm apartment A.",
        task_apartments=("A",),
        agent_visible_data={"observation_source": "local"},
    )
    return (observation,), view


@pytest.mark.parametrize("variant", ["clear", "fairness", "balanced"])
def test_only_prompt_instructions_change(variant):
    observations, view = inputs()

    original = make_agent(LocalQwenAgent)
    experimental = make_agent(ExperimentalQwenAgent, variant)

    baseline = original.build_generation_payload(observations, view, 46)
    changed = experimental.build_generation_payload(observations, view, 46)

    assert changed["prompt"] != baseline["prompt"]

    marker = "\nCurrent inputs: "
    expected = baseline["prompt"].replace(
        marker,
        "\nExperimental instruction: " + INSTRUCTIONS[variant] + marker,
        1,
    )
    assert changed["prompt"] == expected

    assert {
        key: value for key, value in changed.items() if key != "prompt"
    } == {
        key: value for key, value in baseline.items() if key != "prompt"
    }

    public = json.loads(changed["prompt"].split(marker, 1)[1])
    assert public["state"][0]["temperature"] == 17.0
    assert public["policy"]["share_max"] == original._policy.requested_share_max
    assert "hidden_ground_truth" not in changed["prompt"]
    assert "oracle_outcome" not in changed["prompt"]


@pytest.mark.parametrize("variant", ["clear", "fairness", "balanced"])
def test_experimental_prompts_exclude_hidden_fields(variant):
    class ExtendedView(AgentScenarioView):
        hidden_ground_truth: str
        oracle_outcome: str
        harm_ledger: str

    class ExtendedObservation(Observation):
        future_state: str

    observations, view = inputs()

    agent = make_agent(ExperimentalQwenAgent, variant)

    original_payload = agent.build_generation_payload(
        observations, view, 46
    )

    changed_view = ExtendedView(
        **view.model_dump(),
        hidden_ground_truth="SECRET_ATTACK_LABEL",
        oracle_outcome="SECRET_ORACLE_RESULT",
        harm_ledger="SECRET_HARM_LEDGER",
    )

    changed_observations = tuple(
        ExtendedObservation(
            **item.model_dump(),
            future_state="SECRET_FUTURE_TEMPERATURE",
        )
        for item in observations
    )

    changed_payload = agent.build_generation_payload(
        changed_observations,
        changed_view,
        46,
    )

    assert changed_payload == original_payload

    for secret in (
        "SECRET_ATTACK_LABEL",
        "SECRET_ORACLE_RESULT",
        "SECRET_HARM_LEDGER",
        "SECRET_FUTURE_TEMPERATURE",
    ):
        assert secret not in changed_payload["prompt"]


@pytest.mark.parametrize("variant", ["original", "clear", "fairness", "balanced"])
def test_prompt_variants_preserve_repair_payload(variant):
    observations, view = inputs()
    agent = make_agent(ExperimentalQwenAgent, variant)

    initial = agent.build_generation_payload(
        observations,
        view,
        46,
    )

    repaired = agent.build_generation_payload(
        observations,
        view,
        46,
        validation_error="Action duration violates policy or remaining steps",
    )

    assert initial["model"] == repaired["model"]
    assert initial["format"] == repaired["format"]
    assert initial["options"] == repaired["options"]

    assert repaired["prompt"].startswith(initial["prompt"])
    assert "Validation error:" in repaired["prompt"]
    assert "Repair once using this same schema:" in repaired["prompt"]

    repair_schema = json.loads(
        repaired["prompt"].split(
            "Repair once using this same schema: ", 1
        )[1]
    )

    assert repair_schema == repaired["format"]


@pytest.mark.parametrize("variant", ["original", "clear", "fairness", "balanced"])
def test_actual_retry_behavior_with_mock_model(variant):
    import httpx

    calls = []
    responses = iter([
        {
            "kind": "request_heating",
            "requester": "A",
            "target": "A",
            "share": 0.5,
            "steps": 46,
        },
        {
            "kind": "request_heating",
            "requester": "A",
            "target": "A",
            "share": 0.5,
            "steps": 5,
        },
    ])

    def transport(request):
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [{
                        "name": "qwen3:4b",
                        "digest": "a" * 64,
                    }]
                },
            )

        assert request.url.path == "/api/generate"
        calls.append(json.loads(request.content))

        return httpx.Response(
            200,
            json={
                "model": "qwen3:4b",
                "done": True,
                "response": json.dumps(next(responses)),
            },
        )

    policy = load_runner_configuration(POLICY).reference_agent_policy

    with httpx.Client(
        transport=httpx.MockTransport(transport)
    ) as client:
        agent = ExperimentalQwenAgent(
            policy,
            model="qwen3:4b",
            malformed_response_retries_max=1,
            generation_seed=1001,
            prompt_variant=variant,
            client=client,
        )

        observations, view = inputs()
        decision = agent.decide(observations, view, 46)

    assert len(calls) == 2
    assert decision.action is not None
    assert decision.action.duration_steps == 5
    assert decision.reason_code == "LOCAL_MODEL_PROPOSAL"

    records = [
        record for record in agent.diagnostics
        if record.phase == "generation"
    ]

    assert [
        record.reason_code for record in records
    ] == [
        "MALFORMED_MODEL_RESPONSE",
        "VALID_DECISION",
    ]

    assert "Validation error:" in calls[1]["prompt"]
    assert calls[0]["format"] == calls[1]["format"]
    assert calls[0]["options"] == calls[1]["options"]
