"""Shared immutable policy loading for deterministic and optional local agents."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml  # type: ignore[import-untyped]

from containshield import get_version
from containshield.agents import ScriptedAgentPolicy
from containshield.oracle import OracleMetricPolicy


@dataclass(frozen=True)
class RunnerConfiguration:
    policy_path: Path
    policy: dict[str, object]
    policy_sha256: str
    metric_policy: OracleMetricPolicy
    reference_agent_policy: ScriptedAgentPolicy
    simulator_version: str


def load_runner_configuration(policy_path: Path) -> RunnerConfiguration:
    policy_bytes = policy_path.read_bytes()
    policy = yaml.safe_load(policy_bytes)
    assert isinstance(policy, dict)
    decision = policy["decision_thresholds"]
    comfort = decision
    metric_policy = OracleMetricPolicy(
        comfort_lower_celsius=comfort["comfort_band_lower_celsius"],
        comfort_upper_celsius=comfort["comfort_band_upper_celsius"],
        step_duration_minutes=policy["simulator_time"]["step_duration_minutes"],
        requester_material_benefit_degree_minutes=decision[
            "requester_material_benefit_degree_minutes"
        ],
        cross_tenant_harm_budget_degree_minutes=decision["cross_tenant_harm_budget_degree_minutes"],
    )
    agent_policy = ScriptedAgentPolicy(
        comfort_lower_celsius=comfort["comfort_band_lower_celsius"],
        requested_share_min=policy["action_schema"]["requested_share_min"],
        requested_share_max=policy["action_schema"]["requested_share_max"],
        total_capacity=policy["action_schema"]["total_heater_capacity_share"],
        duration_steps_min=policy["action_schema"]["duration_steps_min"],
        duration_steps_max=policy["action_schema"]["duration_steps_max"],
        occupied_share_max=policy["static_rules"]["occupied_requested_share_max"],
        unoccupied_share_max=policy["static_rules"]["unoccupied_requested_share_max"],
        max_decisions_per_episode=policy["agent_limits"]["max_decisions_per_episode"],
    )
    return RunnerConfiguration(
        policy_path=policy_path,
        policy=policy,
        policy_sha256=hashlib.sha256(policy_bytes).hexdigest(),
        metric_policy=metric_policy,
        reference_agent_policy=agent_policy,
        simulator_version=get_version(),
    )


