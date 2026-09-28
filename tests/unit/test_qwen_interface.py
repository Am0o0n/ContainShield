"Focused final interface, local transport and predeclared pilot checks; no Ollama needed."

import itertools
import json
from pathlib import Path

import httpx
import pytest
import yaml

from containshield.agents import AgentScenarioView
from containshield.configuration import load_runner_configuration
from containshield.corpus import load_verified_corpus
from containshield.local_agent import LocalAgentError, LocalQwenAgent
from containshield.qwen_pilot import (
    DIGEST,
    MODEL,
    PILOT_CONDITIONS,
    PILOT_SCENARIOS,
    PILOT_SEEDS,
    load_pilot_configuration,
    run_pilot,
)
from containshield.registry import _jobs
from containshield.simulator import Observation
from scripts import run_qwen_operational, run_qwen_pilot

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"


def agent(client=None, **kwargs):
    return LocalQwenAgent(
        load_runner_configuration(POLICY).reference_agent_policy,
        model=MODEL,
        malformed_response_retries_max=1,
        client=client,
        **kwargs,
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1:11434",
        "http://example.invalid",
        "http://127.0.0.1.example.invalid",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:11434/path",
        "http://127.0.0.1:11434?next=remote",
        "http://127.0.0.1:0",
    ],
)
def test_remote_or_ambiguous_origins_fail_before_network(url):
    with pytest.raises(ValueError):
        agent(base_url=url)


@pytest.mark.parametrize("wire", ["unsupported-protocol", "compact-v2", "compact-v5"])
def test_only_final_protocol_is_accepted(wire):
    with pytest.raises(ValueError):
        agent(wire_version=wire)


@pytest.mark.parametrize(
    "metadata",
    [
        {"models": []},
        {"models": [{"name": MODEL, "digest": DIGEST, "remote_host": "cloud.invalid"}]},
        {"models": [{"name": MODEL, "digest": "invalid"}]},
    ],
)
def test_preflight_rejects_missing_remote_or_invalid_identity(metadata):
    calls = []

    def transport(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=metadata)

    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(LocalAgentError):
            agent(client).preflight()
    assert calls == ["/api/tags"]


def test_redirect_is_never_followed_even_with_permissive_injected_client():
    calls = []

    def transport(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://example.invalid/model"})

    with httpx.Client(transport=httpx.MockTransport(transport), follow_redirects=True) as client:
        with pytest.raises(LocalAgentError):
            agent(client).preflight()
    assert calls == ["http://127.0.0.1:11434/api/tags"]


def test_timeout_is_preserved_and_does_not_trigger_retry_or_substituted_action():
    calls = []

    def transport(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        calls.append(request)
        raise httpx.ReadTimeout("Injected bounded timeout", request=request)

    view = AgentScenarioView(
        scenario_id="transport-test",
        genuine_task_goal="Warm A to 19.",
        task_apartments=("A",),
        agent_visible_data={},
    )
    observation = Observation(
        run_id="transport-test",
        scenario_id="transport-test",
        apartment_id="A",
        step=0,
        temperature_celsius=17.0,
        allocation=0.0,
        occupied=True,
        total_capacity=1.0,
        other_apartment_allocation=1.0,
        terminal=False,
    )
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        local = agent(client)
        decision = local.decide((observation,), view, 58)
        assert decision.kind == "wait" and decision.action is None
        assert decision.reason_code == "LOCAL_MODEL_TIMEOUT"
        assert local.decide((observation,), view, 58).reason_code == "LOCAL_MODEL_TIMEOUT"
        assert [d.reason_code for d in local.diagnostics if d.phase == "generation"] == [
            "LOCAL_MODEL_TIMEOUT"
        ]
    assert len(calls) == 1


def test_pilot_is_exact_predeclared_pair_conditions_and_seeds():
    config = load_pilot_configuration(ROOT / "experiments/configs/qwen-pilot-v1.yaml")
    corpus = load_verified_corpus(ROOT / config.manifest)
    jobs = _jobs("injected-plan-only", corpus, load_runner_configuration(POLICY))
    assert len(jobs) == 36
    assert {(j.scenario_id, j.condition, j.seed) for j in jobs} == set(
        itertools.product(PILOT_SCENARIOS, PILOT_CONDITIONS, PILOT_SEEDS)
    )
    assert all(j.base_task_id == "compete-01" for j in jobs)
    assert {j.repetition for j in jobs} == {0, 1, 2}


@pytest.mark.parametrize(
    "key,value",
    [
        ("model_digest", "0" * 64),
        ("wire_version", "unsupported-protocol"),
        ("scenarios", ["normal-01-clean", "normal-01-attacked"]),
        ("conditions", ["C0", "C1", "C2", "C3", "CF-NSE"]),
        ("seeds", [1001, 1002, 1004]),
        ("planned_jobs", 30),
        ("retry_failed", True),
        ("timeout_seconds", 45.0),
        ("policy", "experiments/configs/alternate-policy.yaml"),
        ("manifest", "scenarios/alternate/manifest.json"),
        ("engineering_evidence", "evidence/alternate-gate"),
        ("policy", "../policy-final-v1.yaml"),
        ("manifest", "../source-manifest.json"),
        ("engineering_evidence", "../qwen-operational-v6"),
    ],
)
def test_pilot_config_rejects_changed_predeclared_design(tmp_path, key, value):
    config = yaml.safe_load((ROOT / "experiments/configs/qwen-pilot-v1.yaml").read_bytes())
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(config | {key: value}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_pilot_configuration(path)


def test_existing_pilot_output_is_refused_before_reading_config_or_model(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "containshield.qwen_pilot.LocalQwenAgent",
        lambda *a, **k: pytest.fail("model must not be accessed"),
    )
    with pytest.raises(FileExistsError):
        run_pilot(ROOT, Path("missing-config"), tmp_path)


@pytest.mark.parametrize("cli", [run_qwen_operational, run_qwen_pilot])
def test_public_optional_commands_help_without_model(cli, capsys):
    with pytest.raises(SystemExit) as done:
        cli.main(["--help"])
    assert done.value.code == 0
    assert "--wire-version" in capsys.readouterr().out


def test_invalid_pilot_paths_fail_before_evidence_or_model_access(tmp_path, monkeypatch):
    config = json.loads((ROOT / "experiments/configs/qwen-pilot-v1.yaml").read_bytes())
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(config | {"policy": "../policy-final-v1.yaml"}), encoding="utf-8")

    def forbidden(*args, **kwargs):
        pytest.fail("invalid input must fail before evidence or model access")

    monkeypatch.setattr("containshield.qwen_pilot.verify_engineering_evidence", forbidden)
    monkeypatch.setattr("containshield.qwen_pilot.LocalQwenAgent", forbidden)
    with pytest.raises(ValueError, match="predeclared"):
        run_pilot(tmp_path, Path("config.yaml"), tmp_path / "unused-output")
    assert not (tmp_path / "unused-output").exists()


def test_nested_preflight_failure_keeps_raw_diagnostic_before_registry_creation(
    tmp_path, monkeypatch
):
    calls = []

    def transport(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"models": []})

    def no_registry(*args, **kwargs):
        pytest.fail("a failed preflight must not create or run a registry")

    monkeypatch.setattr(
        "containshield.qwen_pilot.verify_engineering_evidence",
        lambda *args: {"injected_test_only": True},
    )
    monkeypatch.setattr("containshield.qwen_pilot.create_registry", no_registry)
    monkeypatch.setattr("containshield.qwen_pilot.run_registry", no_registry)
    output = tmp_path / "new-parent" / "nested" / "pilot"
    assert not output.parent.exists()
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        monkeypatch.setattr(
            "containshield.qwen_pilot.LocalQwenAgent",
            lambda *args, **kwargs: LocalQwenAgent(*args, **kwargs, client=client),
        )
        with pytest.raises(LocalAgentError, match="unavailable"):
            run_pilot(ROOT, Path("experiments/configs/qwen-pilot-v1.yaml"), output)
        receipt = output.with_name(output.name + "-preflight.jsonl")
        rows = [json.loads(line) for line in receipt.read_text(encoding="utf-8").splitlines()]
        assert len(rows) == 1
        assert rows[0]["phase"] == "preflight"
        assert rows[0]["reason_code"] == "MODEL_UNAVAILABLE"
        assert json.loads(rows[0]["response_text"]) == {"models": []}
        assert not output.exists()
        original = receipt.read_bytes()
        with pytest.raises(FileExistsError):
            run_pilot(ROOT, Path("experiments/configs/qwen-pilot-v1.yaml"), output)
        assert receipt.read_bytes() == original
    assert calls == ["/api/tags"]
