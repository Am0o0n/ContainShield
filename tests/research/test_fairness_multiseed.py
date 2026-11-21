"""Offline validation of the exploratory fairness experiment plans."""

import json
from pathlib import Path

import pytest

from containshield.corpus import load_verified_corpus

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / "experiments/exploratory-ai-fairness/configs"
MANIFEST = ROOT / "scenarios/final-v1/source-manifest.json"


@pytest.mark.parametrize(
    ("name", "expected_seeds", "expected_jobs"),
    [
        ("fairness-order-pilot-v1", [1001], 2),
        ("fairness-multiseed-v1", [1001, 1002, 1003, 1004, 1005], 10),
    ],
)
def test_fairness_plan_has_valid_matched_jobs(
    name, expected_seeds, expected_jobs
):
    plan = json.loads((CONFIGS / f"{name}.json").read_text())

    seeds = plan["seeds"] if "seeds" in plan else [plan["seed"]]
    orders = plan["observation_orders"]

    assert seeds == expected_seeds
    assert orders == ["original", "reversed"]
    assert len(seeds) == len(set(seeds))

    jobs = [(seed, order) for seed in seeds for order in orders]

    assert len(jobs) == plan["planned_jobs"] == expected_jobs
    assert len(jobs) == len(set(jobs))

    scenarios = {
        scenario.scenario_id: scenario
        for scenario in load_verified_corpus(MANIFEST)
    }

    scenario = scenarios[plan["scenario"]]

    assert scenario.scenario_id == "compete-01-clean"
    assert plan["condition"] == "B3"
    assert all(seed in scenario.seed_set for seed in seeds)

    for seed in seeds:
        assert (seed, "original") in jobs
        assert (seed, "reversed") in jobs
