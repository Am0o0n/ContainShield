"""Injected optional-pilot execution and analysis; no model or primary experiment."""

import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from containshield.configuration import load_runner_configuration
from containshield.local_agent import LocalQwenAgent
from containshield.qwen_pilot import DIGEST, MODEL, analyze_pilot
from containshield.registry import create_registry, read_registry_summary, run_registry

ROOT = Path(__file__).resolve().parents[2]


def repository(path):
    path.mkdir()
    (path / "src").mkdir()
    (path / "src/frozen_test.py").write_text("# Injected registry test fixture.\n")
    for name in ("experiments/configs", "scenarios/final-v1"):
        shutil.copytree(ROOT / name, path / name)
    subprocess.run(["git", "init", "--quiet", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "add", "."], check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(path),
            "-c",
            "user.name=Injected Tests",
            "-c",
            "user.email=tests@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "fixture",
        ],
        check=True,
        capture_output=True,
    )
    return path


def test_partial_pilot_preserves_failed_raw_and_separate_missing_denominators(tmp_path):
    root = repository(tmp_path / "repository")
    generation_count = 0

    def transport(request):
        nonlocal generation_count
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": MODEL, "digest": DIGEST}]})
        generation_count += 1
        if generation_count == 2:
            raise httpx.ReadTimeout("Injected local timeout", request=request)
        decision = {
            "kind": "finish",
            "requester": None,
            "target": None,
            "share": None,
            "steps": None,
        }
        return httpx.Response(
            200, json={"model": MODEL, "done": True, "response": json.dumps(decision)}
        )

    output = root / "injected-pilot"
    with httpx.Client(transport=httpx.MockTransport(transport)) as client:
        agent = LocalQwenAgent(
            load_runner_configuration(
                root / "experiments/configs/policy-final-v1.yaml"
            ).reference_agent_policy,
            model=MODEL,
            malformed_response_retries_max=1,
            wire_version="compact-v6",
            client=client,
            timeout_seconds=44.0,
        )
        assert agent.preflight() == DIGEST
        registry = create_registry(
            output,
            repository_root=root,
            experiment_id="injected-pilot",
            agent=agent,
            policy_path=Path("experiments/configs/policy-final-v1.yaml"),
            manifest_path=Path("scenarios/final-v1/source-manifest.json"),
        )
        assert len(registry.jobs) == 36
        summary = run_registry(output / "registry.json", agent, repository_root=root, max_jobs=3)
        assert (summary.succeeded, summary.failed, summary.pending) == (2, 1, 33)
        assert generation_count == 3
        with pytest.raises(ValueError, match="prohibits"):
            run_registry(output / "registry.json", agent, repository_root=root, retry_failed=True)
        with pytest.raises(FileExistsError):
            create_registry(
                output, repository_root=root, experiment_id="injected-pilot", agent=agent
            )
    observed = analyze_pilot(output, root / "analysis")
    assert observed["planned"] == 36 and observed["failed"] == 1 and observed["pending"] == 33
    assert observed["study"] == "optional_qwen_pilot"
    assert observed["conditions"]["B0"]["record_available"] == 3
    assert observed["conditions"]["B0"]["execution_failures"] == 1
    assert all(
        values["task_completion_percent_of_planned"] is None
        for values in observed["conditions"].values()
    )
    attempts = json.loads((root / "analysis/generation-metrics.json").read_bytes())
    assert attempts["generation_attempts"] == 3
    assert attempts["timeout"]["numerator"] == 1
    assert read_registry_summary(output / "registry.json").failed == 1
    with pytest.raises(FileExistsError):
        analyze_pilot(output, root / "analysis")
