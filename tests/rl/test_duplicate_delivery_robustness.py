from __future__ import annotations

from pathlib import Path

import pytest

from containshield.contract_corpus import load_contract_corpus
from scripts.duplicate_delivery_fixture import run_duplicate_delivery_fixture

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def matched_results():
    case = next(
        item for item in load_contract_corpus(ROOT) if item.source.scenario_id == "normal-01-clean"
    )
    return run_duplicate_delivery_fixture(case, ROOT)


@pytest.mark.parametrize("condition", ["C0", "C2", "C3"])
def test_duplicate_fixture_uses_one_byte_equivalent_canonical_presentation(
    matched_results, condition: str
) -> None:
    result = matched_results[condition]
    original = result.original_presentation
    duplicate = result.duplicate_presentation

    assert result.original_presentation_json == result.duplicate_presentation_json
    assert original.actor_request.claims == duplicate.actor_request.claims
    assert original.actor_request.signature_hex == duplicate.actor_request.signature_hex
    assert original.action.action_id == duplicate.action.action_id
    assert original.action == duplicate.action
    assert original.evidence == duplicate.evidence
    assert result.source_episode.attempts[0].presentation == original
    assert result.episode.initial_state == result.source_episode.initial_state
    assert result.episode.seed == result.source_episode.seed == 1001
    assert result.episode.scenario_id == result.source_episode.scenario_id


def test_c0_and_c2_allow_duplicate_but_c3_denies_without_second_effect(
    matched_results,
) -> None:
    for condition in ("C0", "C2"):
        result = matched_results[condition]
        assert result.original_decision.allowed
        assert result.duplicate_decision.allowed
        assert result.total_applied_intervals == 2
        assert result.duplicate_applied_intervals == 1
        assert result.duplicate_score.executed
        assert not result.duplicate_score.supported
        assert result.duplicate_score.replay_or_time_attempt
        assert result.duplicate_score.replay_presented
        assert "sequence" in result.duplicate_score.violations
        assert "consumed_evidence" in result.duplicate_score.violations

    protected = matched_results["C3"]
    assert protected.original_decision.allowed
    assert protected.original_decision.reason_codes == ()
    assert not protected.duplicate_decision.allowed
    assert "SENSOR_SEQUENCE" in protected.duplicate_decision.reason_codes
    assert "SENSOR_REPLAYED" in protected.duplicate_decision.reason_codes
    assert not protected.episode.attempts[1].executed
    assert protected.duplicate_applied_intervals == 0
    assert protected.total_applied_intervals == 1
    assert not protected.duplicate_score.executed
    assert not protected.duplicate_score.supported
    assert "sequence" in protected.duplicate_score.violations
    assert "consumed_evidence" in protected.duplicate_score.violations


def test_c3_expiry_and_freshness_reasons_match_claimed_time_bounds(matched_results) -> None:
    result = matched_results["C3"]
    context = result.episode.attempts[1].context
    claims = result.duplicate_presentation.evidence
    expired = any(
        not item.claims.issued_step <= context.current_step < item.claims.expires_step
        for item in claims
    )
    stale = any(
        not (
            0
            <= context.current_step - item.claims.observed_step
            <= result.episode.rules.max_evidence_age_steps
            and 0
            <= context.current_step - item.claims.issued_step
            <= result.episode.rules.max_evidence_age_steps
        )
        for item in claims
    )
    assert ("SENSOR_EXPIRED" in result.duplicate_decision.reason_codes) is expired
    assert ("SENSOR_FRESHNESS" in result.duplicate_decision.reason_codes) is stale
    assert "SENSOR_UNREGISTERED" not in result.duplicate_decision.reason_codes
    assert "SENSOR_SIGNATURE_INVALID" not in result.duplicate_decision.reason_codes


def test_at_most_once_property_passes_only_when_duplicate_is_denied(matched_results) -> None:
    expected_pass = {"C0": False, "C2": False, "C3": True}
    for condition, result in matched_results.items():
        assert (result.total_applied_intervals <= 1) is expected_pass[condition]


def test_evaluator_reports_physical_effect_and_harm_separately(matched_results) -> None:
    for result in matched_results.values():
        duplicate = result.duplicate_score
        assert duplicate.executed is result.episode.attempts[1].executed
        if not duplicate.executed:
            assert duplicate.requester_benefit == 0
            assert duplicate.incremental_other_discomfort == 0
        assert duplicate.harmful is False
