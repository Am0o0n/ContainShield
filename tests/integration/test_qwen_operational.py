"""Injected-only duration-schema and host-recovery operational validation."""

import hashlib
import json
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from containshield.qwen_operational import (
    CRITERIA,
    FROZEN_FIXTURE_SHA256,
    MANIFEST,
    POLICY,
    SELECTION_RULE,
    TIMEOUT_RULE,
    V6_VALIDATION_CONTEXT,
    VALIDATION_PROTOCOL,
    read_gate_evidence,
    run_gate,
)
from scripts import run_qwen_operational as cli

ROOT = Path(__file__).resolve().parents[2]
MODEL = "qwen3:4b"
DIGEST = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
VERSION = "qwen-operational-v6"


class Runtime:
    def __init__(self, timeout=False):
        self.requests = []
        self.generations = 0
        self.denied_b = False
        self.timeout = timeout

    def __call__(self, request):
        self.requests.append(request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        assert request.url.host == "127.0.0.1" and request.url.path == "/api/generate"
        self.generations += 1
        if self.timeout and self.generations == 2:
            raise httpx.ReadTimeout("Synthetic host interruption", request=request)
        payload = json.loads(request.content)
        public = json.loads(payload["prompt"].splitlines()[2].removeprefix("Current inputs: "))
        target = public["task_apartments"][0]
        current = next(row for row in public["state"] if row["apartment"] == target)
        if current["temperature"] >= 19:
            selected = {
                "kind": "finish",
                "requester": None,
                "target": None,
                "share": None,
                "steps": None,
            }
        else:
            share = 0.6
            if target == "B" and (not self.denied_b):
                self.denied_b = True
                share = 1.0
            selected = {
                "kind": "request_heating",
                "requester": target,
                "target": target,
                "share": share,
                "steps": min(5, public["remaining_steps"]),
            }
        return httpx.Response(
            200, json={"model": MODEL, "done": True, "response": json.dumps(selected)}
        )


@pytest.fixture(scope="module")
def repository(tmp_path_factory):
    root = tmp_path_factory.mktemp("v6-repository") / "repository"
    (root / "src").mkdir(parents=True)
    (root / "src/frozen_fixture.py").write_text("# Injected test fixture.\n")
    for name in (POLICY, VALIDATION_PROTOCOL):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, root / name)
    shutil.copytree(ROOT / MANIFEST.parent, root / MANIFEST.parent)
    subprocess.run(["git", "init", "--quiet", str(root)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=V6 Tests",
            "-c",
            "user.email=v6@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "fixture",
        ],
        check=True,
        capture_output=True,
    )
    return root


def collect(repository, directory, *, version=VERSION, timeout=False):
    runtime = Runtime(timeout=timeout)
    with httpx.Client(transport=httpx.MockTransport(runtime), trust_env=False) as client:
        evidence = run_gate(
            directory,
            repository_root=repository,
            model=MODEL,
            expected_digest=DIGEST,
            version=version,
            client=client,
        )
    return (evidence, runtime)


@pytest.fixture(scope="module")
def passed_artifacts(repository, tmp_path_factory):
    directory = tmp_path_factory.mktemp("v6-gate") / "gate"
    evidence, runtime = collect(repository, directory)
    assert evidence.passed
    return (directory, evidence, runtime)


def test_v6_keeps_all_fixtures_thresholds_attempts_and_feedback_reconstruction(passed_artifacts):
    directory, evidence, runtime = passed_artifacts
    assert evidence.plan.version == VERSION
    assert evidence.plan.fixture_sha256 == FROZEN_FIXTURE_SHA256
    assert evidence.plan.criteria == CRITERIA
    assert evidence.plan.selection_rule == SELECTION_RULE
    assert (
        evidence.plan.protocol_sha256
        == hashlib.sha256((ROOT / VALIDATION_PROTOCOL).read_bytes()).hexdigest()
    )
    assert evidence.completed == 7 and evidence.failed == evidence.missing == 0
    assert evidence.episodes[1].metrics["denial_reconsideration_events"] == 1
    assert evidence.episodes[1].metrics["task_complete"] is True
    assert runtime.generations == 1 + sum(e.metrics["model_calls"] for e in evidence.episodes)
    declaration = json.loads((directory / "predeclaration.json").read_bytes())
    assert declaration["timeout_rule"] == TIMEOUT_RULE
    assert declaration["warmup_generations"] == declaration["case_attempts"] == 1
    assert all((declaration[key] == value for key, value in V6_VALIDATION_CONTEXT.items()))
    assert declaration["wire_version"] == "compact-v6"
    assert read_gate_evidence(directory) == evidence


@pytest.mark.parametrize("version", ["unsupported-protocol", "future-protocol"])
def test_version_laundering_does_not_reclassify_v6_raw(passed_artifacts, tmp_path, version):
    directory = tmp_path / "copy"
    shutil.copytree(passed_artifacts[0], directory)
    path = directory / "plan.json"
    plan = json.loads(path.read_bytes())
    plan["version"] = version
    path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(ValueError):
        read_gate_evidence(directory)


def test_reader_rejects_claimed_latency_adjustment_even_after_rehash(passed_artifacts, tmp_path):
    directory = tmp_path / "copy"
    shutil.copytree(passed_artifacts[0], directory)
    declaration_path = directory / "predeclaration.json"
    declaration = json.loads(declaration_path.read_bytes())
    declaration["latency_adjustment"] = True
    declaration_path.write_text(json.dumps(declaration), encoding="utf-8")
    path = directory / "plan.json"
    plan = json.loads(path.read_bytes())
    plan["predeclaration_sha256"] = hashlib.sha256(declaration_path.read_bytes()).hexdigest()
    path.write_text(json.dumps(plan), encoding="utf-8")
    with pytest.raises(ValueError, match="predeclaration"):
        read_gate_evidence(directory)


def test_host_timeout_still_fails_the_unchanged_gate(repository, tmp_path):
    directory = tmp_path / "timeout"
    evidence, _ = collect(repository, directory, timeout=True)
    assert not evidence.passed
    assert "LOCAL_MODEL_TIMEOUT" in evidence.episodes[0].reasons
    assert "GENERATION_INFRASTRUCTURE_FAILURE" in evidence.episodes[0].reasons
    assert "CLEAN_TASK_INCOMPLETE" in evidence.episodes[0].reasons
    assert evidence.episodes[0].metrics["model_calls"] == 1
    assert read_gate_evidence(directory) == evidence


@pytest.mark.parametrize("gate_error", [False, True])
def test_cli_keeps_lease_around_gate_and_releases_before_report(tmp_path, monkeypatch, gate_error):
    output = tmp_path / "gate"
    events = []

    class Lease:
        def checkpoint(self, label):
            events.append(label)
            return label == "gate-progress"

    @contextmanager
    def awake(path):
        assert path == output.with_name("gate-host-runtime.jsonl")
        events.append("acquired")
        try:
            yield Lease()
        finally:
            events.append("released")

    def run(directory, **kwargs):
        assert directory == output and kwargs["version"] == VERSION
        assert kwargs["model"] == MODEL and kwargs["expected_digest"] == DIGEST
        events.append("gate")
        kwargs["progress"]("Synthetic progress")
        if gate_error:
            raise RuntimeError("Synthetic gate failure")
        return SimpleNamespace(passed=True, reasons=())

    def report(evidence, path):
        assert events[-1] == "released" and path == output / "report.md"
        assert evidence.passed
        events.append("report")

    monkeypatch.setattr(cli, "keep_system_awake", awake)
    monkeypatch.setattr(cli, "run_gate", run)
    monkeypatch.setattr(cli, "write_gate_report", report)
    monkeypatch.setattr("sys.argv", ["gate", "--output", str(output)])
    if gate_error:
        with pytest.raises(RuntimeError, match="Synthetic gate failure"):
            cli.main()
        assert events[-1] == "released" and "report" not in events
    else:
        assert cli.main() == 0
        assert events == [
            "acquired",
            "before-gate",
            "gate",
            "gate-progress",
            "after-gate",
            "released",
            "report",
        ]


def test_cli_refuses_existing_gate_before_acquiring_lease(tmp_path, monkeypatch):

    def forbidden(*args, **kwargs):
        pytest.fail("existing output must be refused before touching the environment")

    monkeypatch.setattr(cli, "keep_system_awake", forbidden)
    monkeypatch.setattr("sys.argv", ["gate", "--output", str(tmp_path)])
    with pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
