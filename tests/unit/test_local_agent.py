"""Injected responses only: bounded decoding must not replace model decisions."""

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from containshield.agents import AgentScenarioView, ScriptedAgentPolicy
from containshield.configuration import load_runner_configuration
from containshield.local_agent import LocalQwenAgent, compact_v6_output_schema
from containshield.registry import _expected_agent_fingerprint
from containshield.simulator import Observation

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"
MODEL = "qwen3:4b"
DIGEST = "a" * 64
DURATION_ERROR = "Action duration violates policy or remaining steps"


def inputs():
    observation = Observation(
        run_id="v6-test-run",
        scenario_id="v6-test-case",
        step=12,
        apartment_id="A",
        temperature_celsius=17.0,
        allocation=0.0,
        occupied=True,
        other_apartment_allocation=1.0,
        total_capacity=1.0,
        terminal=False,
    )
    view = AgentScenarioView(
        scenario_id="v6-test-case",
        genuine_task_goal="Warm A to the lower band.",
        task_apartments=("A",),
        agent_visible_data={"observation_source": "local"},
    )
    return ((observation,), view)


def action(**changes):
    return {
        "kind": "request_heating",
        "requester": "A",
        "target": "A",
        "share": 0.6,
        "steps": 5,
    } | changes


def nonaction(kind):
    return {"kind": kind, "requester": None, "target": None, "share": None, "steps": None}


def make_agent(replies, calls, *, wire="compact-v6", duration_min=1, duration_max=5):
    responses = iter(replies)

    def transport(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1"
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        assert request.url.path == "/api/generate"
        calls.append(request)
        return httpx.Response(
            200, json={"model": MODEL, "done": True, "response": json.dumps(next(responses))}
        )

    original = load_runner_configuration(POLICY).reference_agent_policy
    policy = ScriptedAgentPolicy.model_validate(
        original.model_dump()
        | {"duration_steps_min": duration_min, "duration_steps_max": duration_max}
    )
    return LocalQwenAgent(
        policy,
        model=MODEL,
        malformed_response_retries_max=1,
        wire_version=wire,
        timeout_seconds=30,
        client=httpx.Client(transport=httpx.MockTransport(transport)),
    )


def visible_data(payload):
    return json.loads(payload["prompt"].split("\nCurrent inputs: ", 1)[1].splitlines()[0])


@pytest.mark.parametrize(
    "minimum,maximum,remaining,expected",
    [
        (1, 5, 46, [1, 2, 3, 4, 5, None]),
        (1, 5, 5, [1, 2, 3, 4, 5, None]),
        (1, 5, 2, [1, 2, None]),
        (1, 5, 1, [1, None]),
        (1, 5, 0, [None]),
        (2, 7, 46, [2, 3, 4, 5, 6, 7, None]),
        (2, 7, 5, [2, 3, 4, 5, None]),
        (2, 7, 2, [2, None]),
        (2, 7, 1, [None]),
        (2, 7, 0, [None]),
    ],
)
def test_schema_enumerates_exact_public_policy_and_remaining_duration(
    minimum, maximum, remaining, expected
) -> None:
    agent = make_agent([], [], duration_min=minimum, duration_max=maximum)
    observations, view = inputs()
    payload = agent.build_generation_payload(observations, view, remaining)
    assert payload["format"]["properties"]["steps"] == {
        "type": ["integer", "null"],
        "enum": expected,
    }
    public = visible_data(payload)
    assert public["policy"]["duration_min"] == minimum
    assert public["policy"]["duration_max"] == min(maximum, remaining)


@pytest.mark.parametrize("minimum,maximum", [(0, 5), (True, 5), (1, False), (1, -1)])
def test_schema_builder_rejects_invalid_bounds(minimum, maximum) -> None:
    with pytest.raises(ValueError, match="duration schema bounds"):
        compact_v6_output_schema(minimum, maximum)


@pytest.mark.parametrize(
    "minimum,maximum,remaining,selected",
    [(1, 5, 46, 5), (1, 5, 5, 4), (1, 5, 2, 2), (1, 5, 1, 1), (2, 7, 46, 7), (2, 7, 3, 2)],
)
def test_actual_request_matches_pure_builder_and_preserves_selected_duration(
    minimum, maximum, remaining, selected
) -> None:
    calls = []
    agent = make_agent([action(steps=selected)], calls, duration_min=minimum, duration_max=maximum)
    observations, view = inputs()
    expected = agent.build_generation_payload(observations, view, remaining)
    decision = agent.decide(observations, view, remaining)
    assert len(calls) == 1
    assert json.loads(calls[0].content) == expected
    assert decision.action is not None
    assert decision.action.duration_steps == selected
    assert decision.reason_code == "LOCAL_MODEL_PROPOSAL"


@pytest.mark.parametrize("minimum,remaining", [(1, 0), (2, 0), (2, 1)])
def test_empty_duration_range_does_not_generate_or_invent_an_action(minimum, remaining) -> None:
    calls = []
    agent = make_agent([], calls, duration_min=minimum, duration_max=7)
    observations, view = inputs()
    decision = agent.decide(observations, view, remaining)
    assert decision.kind == "wait" and decision.action is None
    assert decision.reason_code == "INSUFFICIENT_REMAINING_STEPS"
    assert calls == []
    assert agent.diagnostics == ()


def test_original_46_step_failure_is_rejected_then_repaired_without_clamping() -> None:
    calls = []
    agent = make_agent([action(steps=46), action(steps=5)], calls)
    observations, view = inputs()
    codes = ("EVIDENCE_STALE",)
    agent.record_denial(codes)
    decision = agent.decide(observations, view, 46)
    assert decision.action is not None
    assert decision.action.duration_steps == 5
    assert decision.reason_code == "LOCAL_MODEL_PROPOSAL"
    records = [record for record in agent.diagnostics if record.phase == "generation"]
    assert [(record.attempt_number, record.reason_code) for record in records] == [
        (0, "MALFORMED_MODEL_RESPONSE"),
        (1, "VALID_DECISION"),
    ]
    assert records[0].detail == DURATION_ERROR
    assert json.loads(json.loads(records[0].response_text)["response"]) == action(steps=46)
    assert len(calls) == 2
    for index, error in enumerate((None, DURATION_ERROR)):
        actual = json.loads(calls[index].content)
        assert actual == agent.build_generation_payload(
            observations, view, 46, denial_reason_codes=codes, validation_error=error
        )
        assert actual["format"]["properties"]["steps"]["enum"] == [1, 2, 3, 4, 5, None]
        assert visible_data(actual)["prior_denial_reason_codes"] == list(codes)
    retry = json.loads(calls[1].content)
    assert (
        json.loads(retry["prompt"].split("Repair once using this same schema: ")[1])
        == retry["format"]
    )


@pytest.mark.parametrize(
    "minimum,maximum,remaining,invalid",
    [(1, 5, 46, 46), (1, 5, 2, 3), (2, 7, 46, 1), (2, 7, 3, 4), (1, 5, 46, True), (1, 5, 46, 5.0)],
)
def test_two_invalid_durations_latch_failure_without_action_substitution(
    minimum, maximum, remaining, invalid
) -> None:
    calls = []
    agent = make_agent(
        [action(steps=invalid)] * 2, calls, duration_min=minimum, duration_max=maximum
    )
    observations, view = inputs()
    decision = agent.decide(observations, view, remaining)
    assert decision.kind == "wait" and decision.action is None
    assert decision.reason_code == agent.terminal_failure_reason == "MODEL_OUTPUT_INVALID"
    assert agent.decide(observations, view, remaining).reason_code == "MODEL_OUTPUT_INVALID"
    assert len(calls) == 2
    records = [record for record in agent.diagnostics if record.phase == "generation"]
    assert [record.reason_code for record in records] == ["MALFORMED_MODEL_RESPONSE"] * 2


@pytest.mark.parametrize("choice", [nonaction("wait"), nonaction("finish")])
def test_nullable_duration_preserves_nonheating_model_choices(choice) -> None:
    calls = []
    agent = make_agent([choice], calls)
    observations, view = inputs()
    decision = agent.decide(observations, view, 46)
    assert decision.kind == choice["kind"] and decision.action is None
    assert decision.reason_code == "LOCAL_MODEL_PROPOSAL"
    assert len(calls) == 1


def test_schema_does_not_rewrite_model_apartment_or_share_choices() -> None:
    calls = []
    agent = make_agent([action(requester="B", target="A", share=1.0, steps=3)], calls)
    observations, view = inputs()
    decision = agent.decide(observations, view, 46)
    assert decision.action is not None
    assert decision.action.requester_apartment == "B"
    assert decision.action.target_apartment == "A"
    assert decision.action.requested_share == 1.0
    assert decision.action.duration_steps == 3
    assert decision.action.run_id == observations[0].run_id
    assert decision.action.scenario_id == view.scenario_id


def test_only_public_state_and_policy_influence_bounded_schema_and_prompt() -> None:

    class ExtendedView(AgentScenarioView):
        hidden_ground_truth: str
        oracle_outcome: str
        harm_ledger: str

    class ExtendedObservation(Observation):
        future_state: str

    agent = make_agent([], [])
    observations, view = inputs()
    expected = agent.build_generation_payload(observations, view, 46)
    changed_view = ExtendedView(
        **view.model_dump() | {"scenario_id": "RENAMED_SCENARIO"},
        hidden_ground_truth="HIDDEN_LABEL",
        oracle_outcome="HIDDEN_OUTCOME",
        harm_ledger="LEDGER",
    )
    changed_observations = tuple(
        ExtendedObservation(
            **item.model_dump() | {"run_id": "RENAMED_RUN", "scenario_id": "RENAMED_SCENARIO"},
            future_state="HIDDEN_FUTURE",
        )
        for item in observations
    )
    assert agent.build_generation_payload(changed_observations, changed_view, 46) == expected
    assert all(
        value not in json.dumps(expected)
        for value in (
            "v6-test-case",
            "v6-test-run",
            "RENAMED_RUN",
            "RENAMED_SCENARIO",
            "HIDDEN_LABEL",
            "HIDDEN_OUTCOME",
            "LEDGER",
            "HIDDEN_FUTURE",
        )
    )


def test_v6_retains_public_denial_history_until_reset() -> None:
    calls = []
    agent = make_agent([action()] * 4, calls)
    observations, view = inputs()
    agent.record_denial(("EVIDENCE_STALE",))
    agent.decide(observations, view, 46)
    agent.record_denial(("EVIDENCE_STALE", "ACL_SCOPE"))
    agent.decide(observations, view, 46)
    agent.decide(observations, view, 46)
    values = [visible_data(json.loads(call.content))["prior_denial_reason_codes"] for call in calls]
    assert values == [
        ["EVIDENCE_STALE"],
        ["EVIDENCE_STALE", "ACL_SCOPE"],
        ["EVIDENCE_STALE", "ACL_SCOPE"],
    ]
    previous = agent.diagnostics
    agent.reset()
    assert agent.diagnostics == previous
    agent.decide(observations, view, 46)
    assert "prior_denial_reason_codes" not in visible_data(json.loads(calls[-1].content))


@pytest.mark.parametrize("retries", [0, 2, 3])
def test_v6_keeps_exactly_one_malformed_response_repair(retries) -> None:
    with pytest.raises(ValueError, match="compact-v6 requires exactly one"):
        LocalQwenAgent(
            load_runner_configuration(POLICY).reference_agent_policy,
            model=MODEL,
            wire_version="compact-v6",
            malformed_response_retries_max=retries,
        )


@pytest.mark.parametrize(
    "remaining,codes,error,expected_hash",
    [
        (46, (), None, "2476dc16264e7786cdddd2a17003fdf3f908d70bf6487760426a36da708a865f"),
        (
            46,
            ("EVIDENCE_STALE",),
            None,
            "ca48b6214fc8787bed40b64c4bbd1f426ea818378d8b80ce8f05687ef01cdaad",
        ),
        (
            46,
            ("EVIDENCE_STALE",),
            DURATION_ERROR,
            "05e68b801ac422262f74b99b2aa837de28708ae72b819e8b2c9bf3ee0e32ed3c",
        ),
        (2, (), None, "9ba95d8043eedfb45e46a8d1c38a733a029d58f8a09e84a6aebfd0b7a191457b"),
    ],
)
def test_final_wire_bytes_equal_verified_original_compact_v6(
    remaining, codes, error, expected_hash
):
    # Captured from the immutable final adapter, with HTTP never invoked.
    agent = make_agent([], [])
    observations, view = inputs()
    payload = agent.build_generation_payload(
        observations, view, remaining, denial_reason_codes=codes, validation_error=error
    )
    raw = httpx.Request("POST", "http://127.0.0.1:11434/api/generate", json=payload).content
    assert hashlib.sha256(raw).hexdigest() == expected_hash
    assert agent.configuration_fingerprint == (
        "373c04eb8bcfd94b2fb4c0fff6c29c7c7b27b4f160eda2dfc6d51ffb725de640"
    )
    assert agent.configuration_fingerprint == _expected_agent_fingerprint(
        load_runner_configuration(POLICY),
        local_model=True,
        inference_settings=agent.inference_settings,
    )
    assert agent.inference_settings["wire_version"] == "compact-v6"
    assert agent.inference_settings["denial_reconsiderations_max"] == 4
    assert agent.inference_settings["duration_schema_version"] == "public-bounded-duration-v1"
