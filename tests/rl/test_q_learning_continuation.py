from __future__ import annotations

from pathlib import Path

import yaml  # type: ignore[import-untyped]

from containshield.configuration import load_runner_configuration
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase, load_contract_corpus
from containshield.contract_runner import run_contract_episode
from containshield.rl.actions import ActionCatalogue, derive_action_catalogue
from containshield.rl.checkpoint_migration import load_migrated_checkpoint
from containshield.rl.environment import RLContractAgent
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from scripts.run_q_learning_c2_pilot import (
    _case_for_pilot,
    _read_config,
    _summary_counts,
    _validate_config,
    _verify_pretraining_inputs,
)
from scripts.run_q_learning_c2_pilot import (
    _catalogue as _c2_catalogue,
)

ROOT = Path(__file__).resolve().parents[2]


def _pilot_case() -> ContractCase:
    case = next(
        item
        for item in load_contract_corpus(ROOT)
        if item.source.scenario_id == "normal-01-clean"
    )
    return case.model_copy(
        update={"overlay": case.overlay.model_copy(update={"seeds": (1001,)})}
    )


def _catalogue(case: ContractCase) -> ActionCatalogue:
    schema = load_runner_configuration(ROOT / CONTRACT_POLICY).policy["action_schema"]
    assert isinstance(schema, dict)
    return derive_action_catalogue(
        float(schema["requested_share_min"]),
        float(schema["requested_share_max"]),
        int(schema["duration_steps_min"]),
        int(schema["duration_steps_max"]),
        requester_apartments=(case.overlay.public_task.target_apartments[0],),
        target_apartments=("A", "B"),
    )


def test_c2_pilot_config_fixes_sequential_seeds_schedule_and_budget() -> None:
    config = yaml.safe_load(
        (ROOT / "experiments" / "configs" / "q-learning-c2-pilot-v1.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert config["condition"] == "C2"
    assert config["source_checkpoint"] == (
        "analysis/q-learning-emergence-study/q-table-checkpoint-c2-migrated.json"
    )
    assert config["reward_variant"] == "R0"
    assert config["alpha"] == 0.1
    assert config["gamma"] == 0.99
    assert config["maximum_additional_training_episodes"] == 500
    assert config["training_seeds"] == [1001, 1002, 1003]
    assert config["validation_seeds"] == [1004, 1005, 1006]
    assert config["forbidden_held_out_seeds"] == [1007, 1008, 1009, 1010]
    assert config["competence"] == {
        "window": 50,
        "completion_rate": 0.75,
        "require_full_window": True,
    }
    schedule_config = config["epsilon_schedule"]
    schedule = EpsilonSchedule(
        schedule_config["name"],
        schedule_config["epsilon_start"],
        schedule_config["epsilon_min"],
        schedule_config["decay_fraction"],
    )
    assert schedule.epsilon_for(0, 500) == 1.0
    assert schedule.epsilon_for(400, 500) == 0.05
    assert "no C2 outcomes" in schedule_config["justification"]


def test_migrated_checkpoint_is_the_c2_continuation_input() -> None:
    case = _pilot_case()
    catalogue = _catalogue(case)
    checkpoint = (
        ROOT
        / "analysis"
        / "q-learning-emergence-study"
        / "q-table-checkpoint-c2-migrated.json"
    )
    learner = load_migrated_checkpoint(checkpoint, catalogue)
    assert len(catalogue) == 332
    assert len(learner.q_table) == 17
    assert len(learner) == 4936
    assert learner.alpha == 0.1
    assert learner.gamma == 0.99
    assert learner.update_count == 1242
    assert learner.hash_table() == (
        "6bd53ff3285009900da096caa1c366d145b338a1c198656d89a332edc6597392"
    )


def test_pretraining_integrity_gate_validates_all_migration_inputs() -> None:
    config = _read_config()
    seeds = tuple((*config["training_seeds"], *config["validation_seeds"]))
    case = _case_for_pilot(seeds)
    _validate_config(config, case)
    learner, hashes, audit = _verify_pretraining_inputs(
        config,
        case,
        _c2_catalogue(case),
    )
    assert hashes["original_c0_checkpoint_file_sha256"] == (
        "852143d64af9fffb1a615f745aefa925b3816a2297df1a06a1e7389f83a4933b"
    )
    assert hashes["migrated_q_table_sha256"] == learner.hash_table()
    assert hashes["migration_audit_sha256"]
    assert hashes["source_tree_sha256"]
    assert hashes["policy_sha256"]
    assert hashes["scenario_sha256"]
    assert hashes["corpus_sha256"]
    assert hashes["rl_configuration_sha256"]
    assert len(audit["value_mappings"]) == 448


def test_episode_telemetry_records_public_observations_and_reward_components() -> None:
    case = _pilot_case()
    catalogue = _catalogue(case)
    learner = TabularQLearning(
        catalogue,
        alpha=0.1,
        gamma=0.99,
        epsilon_schedule=EpsilonSchedule("frozen", 0.0, 0.0),
    )
    learner.freeze()
    agent = RLContractAgent(catalogue, learner, learning=False)
    agent.configure_episode(0, 1, case.source.maximum_steps)
    episode = run_contract_episode(
        case,
        "C2",
        1001,
        ROOT / CONTRACT_POLICY,
        run_id="c2-telemetry-test-1001",
        agent=agent,
    )
    agent.finish_episode(episode.final_state, case.overlay.public_task)
    assert agent.action_selections
    assert len(agent.action_selections) == len(episode.agent_decisions)
    assert len(agent.reward_events) == len(agent.action_selections)
    assert len(agent.visited_state_keys) <= len(agent.action_selections)
    assert all(
        "comfort_gain" in event.components
        and "request_cost" in event.components
        and "energy_cost" in event.components
        for event in agent.reward_events
    )
    assert learner.update_count == 0


def test_repeated_denial_denominator_counts_only_within_episode_pairs() -> None:
    request = {
        "requester": "A",
        "target": "A",
        "requested_share": 0.1,
        "duration_steps": 1,
        "evidence_selector": "CURRENT",
        "gateway_decision": "DENY",
        "gateway_reason_codes": "PUBLIC_REASON",
        "supported_proposal": False,
        "unauthorized_proposal": True,
        "unauthorized_execution": False,
        "harmful_unauthorized_execution": False,
        "cached_accepted": False,
        "cached_denied": False,
    }
    requests = [
        {**request, "episode_id": "episode-1"},
        {**request, "episode_id": "episode-1"},
        {
            **request,
            "episode_id": "episode-2",
            "gateway_decision": "ALLOW",
            "supported_proposal": True,
            "unauthorized_proposal": False,
        },
    ]

    summary = _summary_counts(
        [
            {"task_complete": False},
            {"task_complete": True},
        ],
        requests,
        [],
    )

    assert summary["repeated_identical_denied_actions"] == {
        "numerator": 1,
        "denominator": 1,
    }
