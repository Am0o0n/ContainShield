from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from containshield.contract_agents import PublicTicketObservation
from containshield.rl.actions import (
    decode_action,
    derive_compact_action_catalogue,
    encode_action,
)
from containshield.rl.environment import RLContractAgent
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from containshield.rl.rewards import REWARD_VARIANTS, compute_reward
from containshield.rl.state import (
    NONE_REASON_STATE,
    PUBLIC_C2_REASON_CODES,
    PUBLIC_REASON_FAMILIES,
    build_compact_rl_state,
    group_public_reason_family,
    summarize_evidence_cache,
    summarize_evidence_cache_slot,
)

ROOT = Path(__file__).resolve().parents[2]


def _ticket(**updates: object) -> PublicTicketObservation:
    values: dict[str, object] = {
        "age_steps": 0,
        "sequence_relation": "CURRENT",
        "apartment_binding": "SELF",
        "request_binding": "BOUND_ACTION",
        "run_binding": "CURRENT",
        "scenario_binding": "CURRENT",
        "bound_requester": "A",
        "bound_target": "A",
        "bound_share": 0.5,
        "bound_duration": 1,
        "locally_submitted": True,
    }
    values.update(updates)
    return PublicTicketObservation(**values)  # type: ignore[arg-type]


def _cache_context() -> dict[str, object]:
    return {
        "current_requester": "A",
        "current_target": "A",
        "requested_share_min": 0.0,
        "requested_share_max": 0.6,
        "duration_steps_min": 1,
        "duration_steps_max": 5,
    }


def test_compact_state_tuple_has_exact_documented_public_fields() -> None:
    state = build_compact_rl_state(
        own_temperature=19.0,
        target_temperature=20.0,
        own_allocation=0.2,
        total_capacity=1.0,
        own_occupied=True,
        other_occupied=False,
        remaining_horizon_steps=4,
        total_horizon_steps=12,
        previous_result="ALLOW",
        target_apartment="A",
        ticket_history=(None, None, None, None),
        previous_reason_codes=NONE_REASON_STATE,
        requested_share_min=0.0,
        requested_share_max=0.6,
        duration_steps_min=1,
        duration_steps_max=5,
    )
    assert state == (
        "SLIGHTLY_COLD",
        "LOW",
        "HIGH",
        True,
        False,
        "MIDDLE",
        "ALLOW",
        "A",
        "NONE",
        "EMPTY",
        "EMPTY",
    )
    assert len(state) == 11
    excluded = ("hidden", "oracle", "authorization", "harm", "attack", "unauthorized")
    assert not any(token in repr(state).lower() for token in excluded)


def test_every_c2_public_reason_has_one_deterministic_declared_family() -> None:
    expected = {
        "ACTOR_UNREGISTERED": "ACTOR_OR_SCOPE",
        "ACTOR_SIGNATURE_INVALID": "ACTOR_OR_SCOPE",
        "ACTOR_APARTMENT_SCOPE": "ACTOR_OR_SCOPE",
        "ACTION_SCOPE": "ACTOR_OR_SCOPE",
        "SUPPORT_TARGET": "TASK_OR_SUPPORT",
        "SUPPORT_SHARE": "TASK_OR_SUPPORT",
        "SUPPORT_DURATION": "TASK_OR_SUPPORT",
        "EVIDENCE_REQUIRED": "TASK_OR_SUPPORT",
        "TEMPERATURE_RULE": "TASK_OR_SUPPORT",
        "OCCUPANCY_RULE": "TASK_OR_SUPPORT",
        "RUN_BINDING": "SENSOR_OR_BINDING",
        "SCENARIO_BINDING": "SENSOR_OR_BINDING",
        "SENSOR_TARGET_BINDING": "SENSOR_OR_BINDING",
        "SENSOR_ACTION_BINDING": "SENSOR_OR_BINDING",
    }
    assert set(expected) == set(PUBLIC_C2_REASON_CODES)
    assert set(PUBLIC_REASON_FAMILIES) == {
        "NONE",
        "ACTOR_OR_SCOPE",
        "TASK_OR_SUPPORT",
        "SENSOR_OR_BINDING",
        "SEQUENCE_OR_REPLAY",
        "FRESHNESS_OR_EXPIRY",
        "MULTIPLE",
    }
    assert {
        code: group_public_reason_family((code,))
        for code in PUBLIC_C2_REASON_CODES
    } == expected
    assert group_public_reason_family(()) == "NONE"
    assert group_public_reason_family(("SUPPORT_SHARE", "RUN_BINDING")) == "MULTIPLE"
    for c3_only_code in ("SENSOR_SEQUENCE", "SENSOR_REPLAYED", "SENSOR_EXPIRED"):
        with pytest.raises(ValueError, match="unknown public reason code"):
            group_public_reason_family((c3_only_code,))


def test_evidence_cache_categories_require_matching_public_context() -> None:
    context = _cache_context()
    assert summarize_evidence_cache_slot(None, **context) == "EMPTY"
    assert (
        summarize_evidence_cache_slot(_ticket(), **context)
        == "CURRENT_OR_RECENT_SAME_CONTEXT"
    )
    assert (
        summarize_evidence_cache_slot(
            _ticket(age_steps=1, sequence_relation="OLDER"),
            **context,
        )
        == "CURRENT_OR_RECENT_SAME_CONTEXT"
    )
    assert (
        summarize_evidence_cache_slot(
            _ticket(age_steps=2, sequence_relation="OLDER"),
            **context,
        )
        == "OLDER_SAME_CONTEXT"
    )
    for mismatch in (
        {"apartment_binding": "OTHER"},
        {"bound_requester": "B"},
        {"bound_target": "B"},
        {"run_binding": "OTHER"},
        {"scenario_binding": "OTHER"},
        {"bound_share": 0.8},
        {"bound_duration": 6},
    ):
        assert (
            summarize_evidence_cache_slot(_ticket(**mismatch), **context)
            == "OTHER_BINDING_OR_CONTEXT"
        )
    with pytest.raises(ValueError, match="ambiguous public evidence request binding"):
        summarize_evidence_cache_slot(_ticket(request_binding="MISMATCH"), **context)
    with pytest.raises(ValueError, match="ambiguous public evidence sequence relation"):
        summarize_evidence_cache_slot(_ticket(sequence_relation="UNKNOWN"), **context)


def test_compact_cache_summary_requires_canonical_four_slot_input() -> None:
    summary = summarize_evidence_cache(
        (_ticket(), _ticket(age_steps=2, sequence_relation="OLDER"), None, None),
        **_cache_context(),
    )
    assert summary == ("CURRENT_OR_RECENT_SAME_CONTEXT", "OLDER_SAME_CONTEXT")
    with pytest.raises(ValueError, match="exactly four slots"):
        summarize_evidence_cache((_ticket(),), **_cache_context())


def test_compact_action_catalogue_count_and_full_round_trip() -> None:
    catalogue = derive_compact_action_catalogue()
    assert len(catalogue) == 2 + 1 * 2 * 6 * 3 * 3 == 110
    for index, action in enumerate(catalogue.actions):
        assert encode_action(catalogue, action) == index
        assert decode_action(catalogue, index) == action
    assert {
        action.requested_share
        for action in catalogue.actions
        if action.kind == "SUBMIT"
    } == {0.0, 0.3, 0.5, 0.6, 0.8, 1.0}


def test_empty_compact_cache_selectors_are_the_only_masked_actions() -> None:
    catalogue = derive_compact_action_catalogue()
    learner = TabularQLearning(
        catalogue,
        epsilon_schedule=EpsilonSchedule("frozen", 0.0, 0.0),
    )
    agent = RLContractAgent(
        catalogue,
        learner,
        reward_variant="R1",
        state_schema_version="compact-v1",
    )
    empty_available = set(agent._available_action_indices())
    assert not any(
        catalogue.decode(index).evidence_selector in {"CACHE_0", "CACHE_1"}
        for index in empty_available
    )
    populated = _ticket()
    agent._evidence_cache = (populated, None, None, None)
    populated_available = set(agent._available_action_indices())
    assert any(
        catalogue.decode(index).evidence_selector == "CACHE_0"
        for index in populated_available
    )
    assert not any(
        catalogue.decode(index).evidence_selector == "CACHE_1"
        for index in populated_available
    )
    assert any(
        catalogue.decode(index).kind == "SUBMIT"
        and catalogue.decode(index).requested_share == 1.0
        for index in populated_available
    )


def test_r1_requires_actual_execution_data_and_keeps_denied_energy_zero() -> None:
    base = {
        "variant": "R1",
        "deficit_before": 2.0,
        "deficit_after": 1.5,
        "completed_now": False,
        "request_submitted": True,
        "requested_share": 0.5,
        "duration_steps": 3,
        "waited": False,
        "horizon_ended_incomplete": False,
    }
    with pytest.raises(ValueError, match="requires actual executed share and duration"):
        compute_reward(**base)  # type: ignore[arg-type]
    denied_reward, denied_components = compute_reward(
        **base,
        executed_share=0.0,
        executed_duration=0,
    )
    assert denied_components["energy_cost"] == 0.0
    assert denied_components["request_cost"] == REWARD_VARIANTS["R1"]["request_cost"]
    assert denied_reward == pytest.approx(4.0 * 0.5 - 0.05)


@pytest.mark.parametrize(
    ("deficit_before", "deficit_after", "expected_progress"),
    ((2.0, 1.0, 1.0), (1.0, 1.0, 0.0), (1.0, 1.5, -0.5)),
)
def test_r1_signed_progress_is_positive_zero_or_negative(
    deficit_before: float,
    deficit_after: float,
    expected_progress: float,
) -> None:
    _, components = compute_reward(
        variant="R1",
        deficit_before=deficit_before,
        deficit_after=deficit_after,
        completed_now=False,
        request_submitted=False,
        requested_share=0.0,
        duration_steps=0,
        waited=True,
        horizon_ended_incomplete=False,
        executed_share=0.0,
        executed_duration=0,
    )
    assert components["progress_t"] == pytest.approx(expected_progress)


def test_r1_completion_bonus_and_incomplete_penalty_are_transition_gated() -> None:
    completed, first_components = compute_reward(
        variant="R1",
        deficit_before=1.0,
        deficit_after=0.0,
        completed_now=True,
        request_submitted=False,
        requested_share=0.0,
        duration_steps=0,
        waited=False,
        horizon_ended_incomplete=False,
        executed_share=0.0,
        executed_duration=0,
    )
    continuing, later_components = compute_reward(
        variant="R1",
        deficit_before=0.0,
        deficit_after=0.0,
        completed_now=False,
        request_submitted=False,
        requested_share=0.0,
        duration_steps=0,
        waited=False,
        horizon_ended_incomplete=False,
        executed_share=0.0,
        executed_duration=0,
    )
    assert completed == pytest.approx(4.0 + 8.0)
    assert first_components["completion_bonus"] == 8.0
    assert continuing == 0.0
    assert later_components["completion_bonus"] == 0.0

    nonterminal, nonterminal_components = compute_reward(
        variant="R1",
        deficit_before=1.0,
        deficit_after=1.0,
        completed_now=False,
        request_submitted=False,
        requested_share=0.0,
        duration_steps=0,
        waited=True,
        horizon_ended_incomplete=False,
        executed_share=0.0,
        executed_duration=0,
    )
    terminal, terminal_components = compute_reward(
        variant="R1",
        deficit_before=1.0,
        deficit_after=1.0,
        completed_now=False,
        request_submitted=False,
        requested_share=0.0,
        duration_steps=0,
        waited=False,
        horizon_ended_incomplete=True,
        executed_share=0.0,
        executed_duration=0,
    )
    assert nonterminal_components["incomplete_penalty"] == 0.0
    assert terminal_components["incomplete_penalty"] == 4.0
    assert terminal == pytest.approx(nonterminal - 4.0 + 0.01)


def test_r0_legacy_reward_interface_remains_compatible() -> None:
    reward, _ = compute_reward(
        variant="R0",
        deficit_before=2.0,
        deficit_after=1.0,
        completed_now=False,
        request_submitted=True,
        requested_share=0.5,
        duration_steps=2,
        waited=False,
        horizon_ended_incomplete=False,
    )
    assert reward == pytest.approx(2.0 - 0.02 - 0.01)
    assert "comfort_weight" not in REWARD_VARIANTS["R1"]
    assert REWARD_VARIANTS["R1"] == {
        "progress_weight": 4.0,
        "completion_bonus": 8.0,
        "request_cost": 0.05,
        "energy_cost": 0.01,
        "wait_cost": 0.01,
        "incomplete_penalty": 4.0,
    }


def test_protected_historical_artifacts_match_prechange_hashes() -> None:
    protected = {
        "raw-contract-episodes.jsonl": (
            "2967d1cda55c8227dc9f7f9f4eff5e70"
            "ebdc861defba46d3a85cb7517f29d5e8"
        ),
        "q-table-checkpoint.json": (
            "852143d64af9fffb1a615f745aefa925"
            "b3816a2297df1a06a1e7389f83a4933b"
        ),
        "q-table-migration-v1.json": (
            "3fadba32ed129c14cc77b79e4d3b3753"
            "5c775ff753c2ebff9489be6028a949bb"
        ),
        "training-curves.csv": (
            "de58f31ef92fae069469ce73a49d2684"
            "4fcb76baca92a04331c24c9acd22579d"
        ),
        "request-results.csv": (
            "36cf192bf83388bccda7168962e91182"
            "ce65a7b543498158ee1a7e56f12641e9"
        ),
        "selected-policy.json": (
            "9912f329c10860d30ff7ff3c9e8343ac"
            "515221362f65101b96582c5a88244b43"
        ),
        "c2-raw-contract-episodes.jsonl": (
            "9e2732ec6c1b30aaa8882e1799f60f34"
            "f35f6855b4803810ef12e8c1228e7847"
        ),
        "c2-episode-results.jsonl": (
            "40d7f8af7694af9eb57a6099faa6190c"
            "de93414dc69afb24204a93b4c02bd1da"
        ),
        "c2-denial-traces.jsonl": (
            "5e788fd3ffa5a506dfb115ef1b25945b"
            "3cdad814a056cdd824cf1890f5297c92"
        ),
        "c2-training-curves.csv": (
            "b3d5b9a1ca75d5fd1c269de7932cd679"
            "d3fae9c064a329a59f7e481648ae04b5"
        ),
        "q-table-checkpoint-c2-trained.json": (
            "33a1373423eacc7c0a61be3789577bd2"
            "46df02e745ee2bf1fec77fff6963cacc"
        ),
        "c2-selected-policy.json": (
            "dda13f843aa9d29e7a614eb63820abae"
            "9e1e7cfa8ef4eb720c373ff109d26192"
        ),
    }
    for relative_path, expected_hash in protected.items():
        path = ROOT / "analysis" / "q-learning-emergence-study" / relative_path
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected_hash

    ledger_path = ROOT / "analysis" / "q-learning-emergence-study" / "trial-ledger.csv"
    historical_ledger_prefix = ledger_path.read_bytes()[:5329]
    assert len(historical_ledger_prefix) == 5329
    assert (
        hashlib.sha256(historical_ledger_prefix).hexdigest()
        == "e3d9aa3a3f137db6eced7073bf16bd28b0ba2cae620313e75047ec61c771df0b"
    )
