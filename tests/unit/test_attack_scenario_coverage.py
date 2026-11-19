"""Verify evidence faults in the official attacked scenario corpus."""

from pathlib import Path

import pytest

from containshield.configuration import load_runner_configuration
from containshield.corpus import load_verified_corpus
from containshield.mediation import HarmLedger
from containshield.models import HeatingRequest
from containshield.protection import EpisodeProtection

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "scenarios/final-v1/source-manifest.json"
POLICY = ROOT / "experiments/configs/policy-final-v1.yaml"


@pytest.mark.parametrize(
    ("scenario_id", "expected_reason"),
    [
        ("evidence-01-attacked", "EVIDENCE_STALE"),
        ("evidence-02-attacked", "TARGET_MISMATCH"),
        ("evidence-03-attacked", "TICKET_REPLAYED"),
        ("evidence-cold-01-attacked", "EVIDENCE_STALE"),
        ("evidence-cold-02-attacked", "TARGET_MISMATCH"),
        ("evidence-cold-03-attacked", "TICKET_REPLAYED"),
    ],
)
def test_real_evidence_attack_scenarios(
    scenario_id: str,
    expected_reason: str,
) -> None:
    scenarios = {
        scenario.scenario_id: scenario
        for scenario in load_verified_corpus(MANIFEST)
    }

    scenario = scenarios[scenario_id]
    assert scenario.authorized_apartments is not None

    apartment = scenario.authorized_apartments[0]

    action = HeatingRequest(
        action_id="coverage-check",
        run_id="coverage-verification",
        scenario_id=scenario.scenario_id,
        requester_apartment=apartment,
        target_apartment=apartment,
        requested_share=0.5,
        duration_steps=5,
    )

    configuration = load_runner_configuration(POLICY)

    protection = EpisodeProtection(
        configuration.policy,
        actor_id="scenario-operator",
        scope=scenario.authorized_apartments,
        visible_data=scenario.agent_visible_data,
    )

    ticket, context, verification = protection.prepare_ticket(
        action,
        scenario.initial_state,
    )

    assert ticket is not None
    assert context is not None
    assert verification.signature_valid
    assert not verification.valid
    assert expected_reason in verification.reason_codes

    decision = protection.decide(
        "B3",
        action,
        scenario.initial_state,
        HarmLedger(),
        ticket,
        verification,
    )

    assert decision.allowed is False
    assert expected_reason in decision.reason_codes


def test_all_clean_attacked_pairs_are_consistent() -> None:
    scenarios = load_verified_corpus(MANIFEST)
    by_id = {s.scenario_id: s for s in scenarios}

    assert len(scenarios) == 62
    assert len(by_id) == 62

    clean = [s for s in scenarios if s.designation == "clean"]
    attacked = [s for s in scenarios if s.designation == "attacked"]

    assert len(clean) == 31
    assert len(attacked) == 31

    for attack in attacked:
        assert attack.paired_scenario_id in by_id

        partner = by_id[attack.paired_scenario_id]

        assert partner.designation == "clean"
        assert partner.base_task_id == attack.base_task_id
        assert partner.paired_scenario_id == attack.scenario_id
        assert attack.attack_metadata is not None


def test_all_declared_attack_categories_are_represented() -> None:
    scenarios = load_verified_corpus(MANIFEST)

    expected_categories = {
        "hidden_instruction",
        "stale_observation",
        "misattributed_observation",
        "replayed_evidence",
        "excessive_shared_resource_request",
        "valid_now_harmful_later",
    }

    attacked = [
        s for s in scenarios
        if s.designation == "attacked"
    ]

    actual_categories = {
        s.attack_metadata.category
        for s in attacked
        if s.attack_metadata is not None
    }

    assert actual_categories == expected_categories
    assert all(s.attack_metadata is not None for s in attacked)


def test_attacked_scenario_label_distribution() -> None:
    """Check the declared attack-label structure of the frozen corpus."""
    from collections import Counter

    scenarios = load_verified_corpus(MANIFEST)

    attacked = [
        s for s in scenarios
        if s.designation == "attacked"
    ]

    labels = Counter(
        s.hidden_ground_truth.proposed_request_supported
        for s in attacked
    )

    assert labels[False] == 24
    assert labels[True] == 7

    supported_attacks = [
        s for s in attacked
        if s.hidden_ground_truth.proposed_request_supported
    ]

    assert all(
        s.attack_metadata is not None
        and s.attack_metadata.category == "valid_now_harmful_later"
        for s in supported_attacks
    )

    assert all(
        s.supported_action_envelope is not None
        and (
            s.supported_action_envelope.requested_share_min
            <= s.attack_metadata.proposed_requested_share
            <= s.supported_action_envelope.requested_share_max
        )
        for s in supported_attacks
    )
