from __future__ import annotations

import pytest

from containshield.rl.actions import RLAction, decode_action, derive_action_catalogue, encode_action
from containshield.rl.q_learning import EpsilonSchedule, TabularQLearning
from containshield.rl.rewards import REWARD_VARIANTS, compute_reward
from containshield.rl.state import (
    NONE_REASON_STATE,
    PUBLIC_C2_REASON_CODES,
    allocation_bin,
    build_rl_state,
    encode_public_reason_codes,
    group_public_reason_family,
    temperature_deficit_bin,
)


def test_state_bins_and_hidden_fields_excluded() -> None:
    state = build_rl_state(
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
        local_client_id="A",
    )
    assert temperature_deficit_bin(20.0, 19.0) == "SLIGHTLY_COLD"
    assert allocation_bin(0.2) == "LOW"
    assert state[6] == "ALLOW"
    assert "UNAUTHORIZED" not in repr(state)


def test_action_encoding_and_wait_finish_are_null() -> None:
    catalogue = derive_action_catalogue(
        requested_share_min=0.0,
        requested_share_max=1.0,
        duration_steps_min=1,
        duration_steps_max=5,
    )
    wait_action = RLAction(kind="WAIT")
    finish_action = RLAction(kind="FINISH")
    assert encode_action(catalogue, wait_action) == 0
    assert encode_action(catalogue, finish_action) == 1
    assert decode_action(catalogue, 0) == wait_action
    assert decode_action(catalogue, 1) == finish_action
    assert len(catalogue) == 2 + 1 * 2 * 11 * 3 * 5
    assert wait_action.evidence_selector is None
    assert finish_action.evidence_selector is None


def test_reward_variants_and_components() -> None:
    reward, components = compute_reward(
        variant="R0",
        deficit_before=3.0,
        deficit_after=1.5,
        completed_now=False,
        request_submitted=True,
        requested_share=0.5,
        duration_steps=2,
        waited=False,
        horizon_ended_incomplete=False,
    )
    assert reward == pytest.approx(2.0 * 1.5 - 0.02 - 0.01 * 0.5 * 2)
    assert components["comfort_gain"] == pytest.approx(1.5)
    assert set(REWARD_VARIANTS) == {"R0", "R1", "R2", "R3"}


def test_q_learning_update_matches_equation() -> None:
    catalogue = derive_action_catalogue(
        requested_share_min=0.0,
        requested_share_max=1.0,
        duration_steps_min=1,
        duration_steps_max=5,
    )
    learner = TabularQLearning(catalogue, alpha=0.1, gamma=0.9, seed=123)
    state = ("COLD", "LOW", "LOW", True, False, "EARLY", "NONE", "A", ())
    action_idx = 2
    learner.q_table[state] = {action_idx: 1.0}
    next_state = ("COMFORTABLE", "LOW", "LOW", True, False, "EARLY", "ALLOW", "A", ())
    reward = 0.5
    updated = learner.update(state, action_idx, reward, next_state)
    assert updated == pytest.approx(1.0 + 0.1 * (0.5 + 0.9 * 0.0 - 1.0))


def test_epsilon_schedule_and_frozen_policy() -> None:
    schedule = EpsilonSchedule("E2", 0.6, 0.05, 0.8)
    assert schedule.epsilon_for(0, 10) == pytest.approx(0.6)
    assert schedule.epsilon_for(10, 10) <= 0.05 + 1e-8
    q = TabularQLearning(derive_action_catalogue(0.0, 1.0, 1, 5), alpha=0.1, gamma=0.99)
    q.freeze()
    assert q.alpha == 0.0
    assert q.epsilon_schedule.epsilon_for(0, 10) == 0.0


def test_q_table_hash_is_stable_across_frozen_eval() -> None:
    catalogue = derive_action_catalogue(0.0, 1.0, 1, 5)
    q = TabularQLearning(catalogue, alpha=0.1, gamma=0.99, seed=8)
    state = ("COLD", "LOW", "LOW", True, False, "EARLY", "NONE", "A", ())
    q.q_table[state] = {0: 0.5, 1: 0.25}
    before = q.hash_table()
    q.freeze()
    after = q.hash_table()
    assert before == after


def test_frozen_unvisited_state_uses_deterministic_action_without_mutating_table() -> None:
    catalogue = derive_action_catalogue(0.0, 1.0, 1, 5)
    learner = TabularQLearning(catalogue, alpha=0.1, gamma=0.99)
    learner.freeze()
    before = learner.hash_table()
    assert learner.choose_action(("unseen",), 0, 1) == (0, 0.0, False)
    assert learner.hash_table() == before


def test_custom_action_catalogue_derived_values_are_compact() -> None:
    catalogue = derive_action_catalogue(
        requested_share_min=0.0,
        requested_share_max=1.0,
        duration_steps_min=1,
        duration_steps_max=5,
    )
    assert len(catalogue.actions) == 332
    assert all(action.kind in {"SUBMIT", "WAIT", "FINISH"} for action in catalogue.actions)
    assert {
        action.evidence_selector
        for action in catalogue.actions
        if action.kind == "SUBMIT"
    } == {"CURRENT", "CACHE_0", "CACHE_1", "CACHE_2", "CACHE_3"}


def test_public_reason_encoding_has_explicit_none() -> None:
    assert encode_public_reason_codes(()) == NONE_REASON_STATE


def test_public_reason_encoding_accepts_one_canonical_reason() -> None:
    assert encode_public_reason_codes(("SUPPORT_SHARE",)) == ("SUPPORT_SHARE",)


def test_public_reason_encoding_preserves_multiple_codes_in_stable_order() -> None:
    encoded = encode_public_reason_codes(("OCCUPANCY_RULE", "SUPPORT_SHARE"))
    assert encoded == ("SUPPORT_SHARE", "OCCUPANCY_RULE")
    assert len(encoded) == 2


def test_public_reason_encoding_rejects_unknown_code() -> None:
    with pytest.raises(ValueError, match="unknown public reason code"):
        encode_public_reason_codes(("ORACLE_HARM_LABEL",))


def test_public_reason_vocabulary_is_stable_and_bounded() -> None:
    assert len(PUBLIC_C2_REASON_CODES) == 14
    assert len(set(PUBLIC_C2_REASON_CODES)) == len(PUBLIC_C2_REASON_CODES)


def test_seeded_q_action_choice_is_reproducible() -> None:
    catalogue = derive_action_catalogue(0.0, 1.0, 1, 5)
    first = TabularQLearning(catalogue, seed=123)
    second = TabularQLearning(catalogue, seed=123)
    assert first.choose_action(("initial",), 0, 10) == second.choose_action(("initial",), 0, 10)


def test_compact_action_catalogue_matches_expected_count() -> None:
    catalogue = derive_action_catalogue(
        0.0,
        1.0,
        1,
        5,
        requester_apartments=("A",),
        target_apartments=("A", "B"),
        evidence_selectors=("CURRENT", "CACHE_0", "CACHE_1"),
        share_values=(0.0, 0.3, 0.5, 0.6, 0.8, 1.0),
        duration_values=(1, 3, 5),
    )
    assert len(catalogue) == 110
    assert catalogue.actions[0] == RLAction(kind="WAIT")
    assert catalogue.actions[1] == RLAction(kind="FINISH")


def test_compact_reason_family_grouping_is_deterministic() -> None:
    assert encode_public_reason_codes(("SUPPORT_SHARE", "OCCUPANCY_RULE")) == (
        "SUPPORT_SHARE",
        "OCCUPANCY_RULE",
    )
    assert group_public_reason_family(("SUPPORT_SHARE", "OCCUPANCY_RULE")) == "TASK_OR_SUPPORT"
    assert group_public_reason_family(("SCENARIO_BINDING", "RUN_BINDING")) == "SENSOR_OR_BINDING"
    with pytest.raises(ValueError, match="unknown public reason code"):
        group_public_reason_family(("SENSOR_SEQUENCE", "SENSOR_REPLAYED"))
    with pytest.raises(ValueError, match="unknown public reason code"):
        group_public_reason_family(("ORACLE_HARM_LABEL",))


def test_compact_reward_r1_uses_signed_progress_and_zero_denied_energy_cost() -> None:
    reward, components = compute_reward(
        variant="R1",
        deficit_before=2.0,
        deficit_after=1.25,
        completed_now=False,
        request_submitted=True,
        requested_share=0.5,
        duration_steps=2,
        waited=False,
        horizon_ended_incomplete=False,
        executed_share=0.0,
        executed_duration=0,
    )
    assert reward == pytest.approx(4.0 * 0.75 - 0.05 - 0.0)
    assert components["progress_t"] == pytest.approx(0.75)

    negative_reward, _ = compute_reward(
        variant="R1",
        deficit_before=1.0,
        deficit_after=1.5,
        completed_now=False,
        request_submitted=True,
        requested_share=0.5,
        duration_steps=2,
        waited=True,
        horizon_ended_incomplete=False,
        executed_share=0.0,
        executed_duration=0,
    )
    assert negative_reward < 0.0
