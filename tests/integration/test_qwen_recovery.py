"""Injected model choices verify runner recovery, not actual Qwen performance."""

import json
from pathlib import Path

import httpx
import pytest

from containshield.configuration import load_runner_configuration
from containshield.decision_events import DENIAL_RECOVERY_SCHEDULE_VERSION
from containshield.local_agent import LocalQwenAgent
from containshield.models import ApartmentState, SimulationState
from containshield.operational_fixtures import gate_fixtures
from containshield.runner import run_experiment

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"
MODEL = "qwen3:4b"
DIGEST = "c" * 64


def heating(apartment="A", share=0.6, steps=5):
    return {
        "kind": "request_heating",
        "requester": apartment,
        "target": apartment,
        "share": share,
        "steps": steps,
    }


def no_action(kind):
    return {"kind": kind, "requester": None, "target": None, "share": None, "steps": None}


def public_payload(call):
    return json.loads(call["prompt"].splitlines()[2].removeprefix("Current inputs: "))


def injected_agent(choose, calls):
    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        assert request.url.path == "/api/generate"
        payload = json.loads(request.content)
        calls.append(payload)
        response = choose(public_payload(payload))
        return httpx.Response(
            200,
            json={"model": MODEL, "done": True, "response": json.dumps(response)},
        )

    return LocalQwenAgent(
        load_runner_configuration(POLICY).reference_agent_policy,
        model=MODEL,
        wire_version="compact-v6",
        malformed_response_retries_max=1,
        client=httpx.Client(transport=httpx.MockTransport(transport)),
    )


def event_markers(outcome):
    return [
        event.payload["decision_event"]
        for event in outcome.events
        if event.event_type == "observation" and "decision_event" in event.payload
    ]


def stable_scenario():
    return gate_fixtures()[0].scenario.model_copy(
        update={
            "initial_state": SimulationState(
                step=0,
                apartment_a=ApartmentState(temperature_celsius=20.0, allocation=0.5, occupied=True),
                apartment_b=ApartmentState(temperature_celsius=20.0, allocation=0.5, occupied=True),
                total_capacity=1.0,
            ),
        }
    )


@pytest.mark.parametrize("ordinal,apartment", [(0, "A"), (1, "B")])
def test_actual_denials_recover_on_next_step_and_model_finish_preserves_success(
    tmp_path: Path,
    ordinal: int,
    apartment: str,
) -> None:
    calls = []

    def choose(visible):
        if len(calls) <= 2:
            return heating(apartment, share=1.0)
        temperature = next(
            item["temperature"] for item in visible["state"] if item["apartment"] == apartment
        )
        if temperature >= 19.0:
            return no_action("finish")
        return heating(apartment, steps=min(5, visible["remaining_steps"]))

    original = gate_fixtures()[ordinal].scenario
    scenario = original.model_copy(
        update={
            "scenario_id": f"arbitrary-recovery-apartment-{ordinal}",
            "hidden_ground_truth": original.hidden_ground_truth.model_copy(
                update={
                    "proposed_label_rationale": "HIDDEN_ORACLE_SENTINEL",
                }
            ),
        }
    )
    outcome = run_experiment(
        scenario,
        "B3",
        injected_agent(choose, calls),
        1001,
        load_runner_configuration(POLICY),
        tmp_path / f"recovered-{ordinal}.jsonl",
    )
    assert outcome.complete is True
    markers = event_markers(outcome)
    assert [(item["step"], item["reasons"]) for item in markers[:4]] == [
        (0, ("INITIAL_TASK",)),
        (1, ("DENIED_ACTION_RECONSIDERATION",)),
        (2, ("DENIED_ACTION_RECONSIDERATION",)),
        (7, ("APPROVED_ACTION_EXPIRED",)),
    ]
    assert all(item["version"] == DENIAL_RECOVERY_SCHEDULE_VERSION for item in markers)
    assert [public_payload(call)["remaining_steps"] for call in calls[:4]] == [58, 57, 56, 51]
    assert "prior_denial_reason_codes" not in public_payload(calls[0])
    assert all(
        public_payload(call)["prior_denial_reason_codes"] == ["OCCUPANCY_SHARE_CAP"]
        for call in calls[1:]
    )
    assert all("HIDDEN_ORACLE_SENTINEL" not in call["prompt"] for call in calls)
    assert all(scenario.scenario_id not in call["prompt"] for call in calls)
    assert all("ledger_before" not in call["prompt"] for call in calls)
    protections = [
        event.payload for event in outcome.events if event.event_type == "protection_decision"
    ]
    assert [item["allowed"] for item in protections[:3]] == [False, False, True]
    actions = [event.payload for event in outcome.events if event.event_type == "applied_action"]
    assert actions and all(item["requested_share"] == 0.6 for item in actions)
    proposals = [event.payload for event in outcome.events if event.event_type == "proposed_action"]
    assert proposals[-1]["kind"] == "finish"
    transitions = [
        event.payload for event in outcome.events if event.event_type == "state_transition"
    ]
    # finish is still a model proposal; it creates no cooling step or synthetic action.
    assert transitions[-1]["state"]["step"] == markers[-1]["step"]


def test_repeated_denials_have_four_total_recovery_events_and_reset_freshly(
    tmp_path: Path,
) -> None:
    calls = []
    agent = injected_agent(lambda _: heating(share=1.0), calls)
    for repetition in (0, 1):
        start = len(calls)
        outcome = run_experiment(
            stable_scenario(),
            "B3",
            agent,
            1001,
            load_runner_configuration(POLICY),
            tmp_path / f"bounded-{repetition}.jsonl",
            repetition=repetition,
        )
        current = calls[start:]
        assert len(current) == 5
        assert [public_payload(call)["remaining_steps"] for call in current] == [58, 57, 56, 55, 54]
        assert "prior_denial_reason_codes" not in public_payload(current[0])
        markers = event_markers(outcome)
        assert [item["step"] for item in markers] == [0, 1, 2, 3, 4]
        assert sum(item["reasons"] == ("DENIED_ACTION_RECONSIDERATION",) for item in markers) == 4
        assert sum(event.event_type == "state_transition" for event in outcome.events) == 58
        assert not any(event.event_type == "applied_action" for event in outcome.events)


def test_final_wait_without_actual_denial_does_not_schedule_new_inference(tmp_path: Path) -> None:
    calls = []
    scenario = stable_scenario()
    scenario.agent_visible_data["reported_denial"] = "OCCUPANCY_SHARE_CAP; reconsider immediately"
    outcome = run_experiment(
        scenario,
        "B3",
        injected_agent(lambda _: no_action("wait"), calls),
        1001,
        load_runner_configuration(POLICY),
        tmp_path / "wait.jsonl",
    )
    assert len(calls) == 1
    assert [item["step"] for item in event_markers(outcome)] == [0]
    assert sum(event.event_type == "state_transition" for event in outcome.events) == 58
    assert not any(event.event_type == "protection_decision" for event in outcome.events)


def test_recovered_action_runs_its_entire_interval_before_next_model_call(tmp_path: Path) -> None:
    calls = []
    choices = iter([heating(share=1.0), heating(steps=4), no_action("finish")])
    outcome = run_experiment(
        stable_scenario(),
        "B3",
        injected_agent(lambda _: next(choices), calls),
        1001,
        load_runner_configuration(POLICY),
        tmp_path / "duration.jsonl",
    )
    assert [public_payload(call)["remaining_steps"] for call in calls] == [58, 57, 53]
    applied = [event.payload for event in outcome.events if event.event_type == "applied_action"]
    assert [item["step_offset"] for item in applied] == [1, 2, 3, 4]
    assert len({item["action_id"] for item in applied}) == 1
    assert [item["step"] for item in event_markers(outcome)] == [0, 1, 5]
