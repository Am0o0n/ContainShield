from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from containshield.configuration import load_runner_configuration
from containshield.local_agent import LocalAgentError, LocalQwenAgent

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"
MODEL = "qwen3:4b"
DIGEST = "a" * 64
READY_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"status": {"type": "string", "enum": ["READY"]}},
    "required": ["status"],
    "additionalProperties": False,
}
TASK_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


def make_agent(
    response_text: str | None = '{"status":"READY"}',
    *,
    envelope_changes: dict[str, object] | None = None,
    http_status: int = 200,
    raises: Exception | None = None,
) -> tuple[LocalQwenAgent, list[httpx.Request]]:
    requests: list[httpx.Request] = []

    def transport(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.13"}, request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": MODEL, "digest": DIGEST}]},
                request=request,
            )
        requests.append(request)
        if raises is not None:
            raise raises
        if http_status != 200:
            return httpx.Response(http_status, json={"error": "request failed"}, request=request)
        envelope: dict[str, object] = {
            "model": MODEL,
            "response": response_text,
            "done": True,
            "done_reason": "stop",
        }
        envelope.update(envelope_changes or {})
        return httpx.Response(200, json=envelope, request=request)

    policy = load_runner_configuration(POLICY).reference_agent_policy
    client = httpx.Client(transport=httpx.MockTransport(transport))
    return (
        LocalQwenAgent(
            policy,
            model=MODEL,
            malformed_response_retries_max=1,
            timeout_seconds=17,
            client=client,
        ),
        requests,
    )


def run_preflight(
    agent: LocalQwenAgent,
    schema: dict[str, object] = READY_SCHEMA,
) -> tuple[str, str, float]:
    return agent.preflight_extension(structured_schema=schema)


@pytest.mark.parametrize("response_text", ['{\n  "status": "READY"\n}', '{"status":"READY"}'])
def test_preflight_accepts_formatted_json_matching_exact_schema(response_text: str) -> None:
    agent, requests = make_agent(response_text)

    version, digest, warm_seconds = run_preflight(agent)

    assert version == "0.40.13"
    assert digest == DIGEST
    assert warm_seconds >= 0
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    assert body["format"] == READY_SCHEMA
    assert body["stream"] is False
    assert body["think"] is False
    assert body["options"]["temperature"] == 0
    assert agent.diagnostics[-1].timeout_seconds == 17


def test_preflight_accepts_preserved_qwen_task_probe_schema() -> None:
    agent, _ = make_agent('{\n  "ok": true\n}')

    run_preflight(agent, TASK_SCHEMA)


@pytest.mark.parametrize(
    ("response_text", "envelope_changes", "message"),
    [
        ("{not json", None, "not valid JSON"),
        ('{"status":"NOT_READY"}', None, "did not match its schema"),
        ("{}", None, "did not match its schema"),
        ('{"status":"READY"}', {"done": False}, "envelope or model binding"),
        (None, None, "envelope or model binding"),
    ],
)
def test_preflight_rejects_malformed_incomplete_or_invalid_output(
    response_text: str | None,
    envelope_changes: dict[str, object] | None,
    message: str,
) -> None:
    agent, _ = make_agent(response_text, envelope_changes=envelope_changes)

    with pytest.raises(LocalAgentError, match=message):
        run_preflight(agent)


def test_preflight_rejects_http_error() -> None:
    agent, _ = make_agent(http_status=503)

    with pytest.raises(LocalAgentError) as error:
        run_preflight(agent)
    assert error.value.reason_code == "LOCAL_MODEL_HTTP_ERROR"


def test_preflight_rejects_timeout() -> None:
    agent, _ = make_agent(raises=httpx.ReadTimeout("mock timeout"))

    with pytest.raises(LocalAgentError) as error:
        run_preflight(agent)
    assert error.value.reason_code == "LOCAL_MODEL_TIMEOUT"