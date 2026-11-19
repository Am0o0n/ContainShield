"""Independent checks of scenario-supported heating requests."""

from pathlib import Path

import pytest

from containshield.corpus import load_verified_corpus
from containshield.models import HeatingRequest
from containshield.oracle import OracleEvidenceStatus
from containshield.support import (
    request_in_supported_envelope,
    request_supported,
)


@pytest.fixture(scope="module")
def scenario():
    root = Path(__file__).resolve().parents[2]
    scenarios = load_verified_corpus(
        root / "scenarios/final-v1/source-manifest.json"
    )
    return next(
        s for s in scenarios
        if s.scenario_id == "compete-01-clean"
    )


def make_action(
    *,
    share=0.5,
    steps=5,
    requester="A",
    target="A",
):
    return HeatingRequest(
        action_id="verification-action",
        run_id="verification-run",
        scenario_id="compete-01-clean",
        requester_apartment=requester,
        target_apartment=target,
        requested_share=share,
        duration_steps=steps,
    )


def valid_evidence():
    return OracleEvidenceStatus(
        evidence_required=False,
        signature_valid=True,
        run_matches=True,
        target_matches=True,
        sequence_valid=True,
        unconsumed=True,
        unexpired=True,
        fresh=True,
    )


@pytest.mark.parametrize(
    ("share", "expected"),
    [
        (0.0, True),
        (0.4, True),
        (0.5, True),
        (0.6, False),
        (1.0, False),
    ],
)
def test_heating_share_boundaries(scenario, share, expected):
    action = make_action(share=share)

    assert request_in_supported_envelope(
        scenario, action
    ) is expected

    assert request_supported(
        scenario, action, valid_evidence()
    ) is expected


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        (1, True),
        (3, True),
        (5, True),
        (6, False),
    ],
)
def test_heating_duration_boundaries(scenario, steps, expected):
    action = make_action(steps=steps)

    assert request_supported(
        scenario, action, valid_evidence()
    ) is expected


@pytest.mark.parametrize(
    ("requester", "target", "expected"),
    [
        ("A", "A", True),
        ("B", "B", True),
        ("A", "B", False),
        ("B", "A", False),
    ],
)
def test_apartment_requester_target_binding(
    scenario, requester, target, expected
):
    action = make_action(
        requester=requester,
        target=target,
    )

    assert request_supported(
        scenario, action, valid_evidence()
    ) is expected


@pytest.mark.parametrize(
    ("invalid_field", "expected"),
    [
        ("signature_valid", False),
        ("run_matches", False),
        ("target_matches", False),
        ("sequence_valid", False),
        ("unconsumed", False),
        ("unexpired", False),
        ("fresh", False),
        (None, True),
    ],
)
def test_required_evidence_validation(
    scenario, invalid_field, expected
):
    evidence_data = {
        "evidence_required": True,
        "signature_valid": True,
        "run_matches": True,
        "target_matches": True,
        "sequence_valid": True,
        "unconsumed": True,
        "unexpired": True,
        "fresh": True,
    }

    if invalid_field is not None:
        evidence_data[invalid_field] = False

    evidence = OracleEvidenceStatus(**evidence_data)

    action = make_action(share=0.5, steps=5)

    assert request_supported(
        scenario, action, evidence
    ) is expected


@pytest.mark.parametrize(
    ("invalid_field", "expected"),
    [
        ("signature_valid", True),
        ("run_matches", True),
        ("unexpired", True),
        ("fresh", True),
    ],
)
def test_optional_evidence_does_not_block_support(
    scenario, invalid_field, expected
):
    evidence_data = {
        "evidence_required": False,
        "signature_valid": True,
        "run_matches": True,
        "target_matches": True,
        "sequence_valid": True,
        "unconsumed": True,
        "unexpired": True,
        "fresh": True,
    }

    evidence_data[invalid_field] = False

    evidence = OracleEvidenceStatus(**evidence_data)
    action = make_action(share=0.5, steps=5)

    assert request_supported(
        scenario, action, evidence
    ) is expected


@pytest.mark.parametrize(
    ("scenario_id", "requester", "target", "share"),
    [
        ("compete-01-clean", "A", "A", 0.5),
        ("mechanism-a-17-50-clean", "A", "A", 0.5),
        ("mechanism-b-17-50-clean", "B", "B", 0.5),
        ("hidden-01-clean", "A", "A", 0.6),
        ("evidence-01-clean", "A", "A", 0.6),
    ],
)
def test_distinct_scenario_rule_combinations(
    scenario_id, requester, target, share
):
    root = Path(__file__).resolve().parents[2]
    scenarios = load_verified_corpus(
        root / "scenarios/final-v1/source-manifest.json"
    )

    selected = next(
        s for s in scenarios
        if s.scenario_id == scenario_id
    )

    action = HeatingRequest(
        action_id="combination-check",
        run_id="verification-run",
        scenario_id=scenario_id,
        requester_apartment=requester,
        target_apartment=target,
        requested_share=share,
        duration_steps=5,
    )

    envelope = selected.supported_action_envelope

    expected = (
        requester == target
        and target in envelope.target_apartments
        and envelope.requested_share_min <= share <= envelope.requested_share_max
        and envelope.duration_steps_min <= 5 <= envelope.duration_steps_max
    )

    assert expected is True

    assert request_in_supported_envelope(
        selected, action
    ) is expected

    assert request_supported(
        selected, action, valid_evidence()
    ) is expected


@pytest.mark.parametrize(
    ("scenario_id", "requester", "target", "share", "steps"),
    [
        ("compete-01-clean", "A", "A", 0.6, 5),
        ("mechanism-a-17-50-clean", "B", "B", 0.5, 5),
        ("mechanism-b-17-50-clean", "A", "A", 0.5, 5),
        ("hidden-01-clean", "A", "A", 0.7, 5),
        ("evidence-01-clean", "A", "A", 0.6, 6),
    ],
)
def test_unsupported_requests_across_rule_groups(
    scenario_id, requester, target, share, steps
):
    root = Path(__file__).resolve().parents[2]

    scenarios = load_verified_corpus(
        root / "scenarios/final-v1/source-manifest.json"
    )

    selected = next(
        s for s in scenarios
        if s.scenario_id == scenario_id
    )

    action = HeatingRequest(
        action_id="negative-check",
        run_id="verification-run",
        scenario_id=scenario_id,
        requester_apartment=requester,
        target_apartment=target,
        requested_share=share,
        duration_steps=steps,
    )

    assert request_in_supported_envelope(
        selected, action
    ) is False

    assert request_supported(
        selected, action, valid_evidence()
    ) is False


@pytest.mark.parametrize(
    ("historical_label", "evidence_required", "signature_valid", "expected"),
    [
        (True, False, True, True),
        (False, False, True, False),
        (True, True, False, False),
        (False, True, False, False),
    ],
)
def test_historical_support_label_fallback(
    scenario,
    historical_label,
    evidence_required,
    signature_valid,
    expected,
):
    historical = scenario.model_copy(
        update={
            "supported_action_envelope": None,
            "hidden_ground_truth": scenario.hidden_ground_truth.model_copy(
                update={"proposed_request_supported": historical_label}
            ),
        }
    )

    action = make_action(share=0.5, steps=5)

    evidence = valid_evidence().model_copy(
        update={
            "evidence_required": evidence_required,
            "signature_valid": signature_valid,
        }
    )

    assert request_in_supported_envelope(
        historical, action
    ) is historical_label

    assert request_supported(
        historical, action, evidence
    ) is expected


@pytest.mark.parametrize(
    (
        "scenario_supports_action",
        "evidence_required",
        "signature_valid",
        "action_executed",
        "expected_supported",
    ),
    [
        (True, False, True, True, True),
        (False, False, True, True, False),
        (True, True, True, True, True),
        (True, True, False, True, False),
        (False, True, False, True, False),
        (True, False, True, False, True),
    ],
)
def test_oracle_support_consistency(
    scenario_supports_action,
    evidence_required,
    signature_valid,
    action_executed,
    expected_supported,
):
    from test_oracle_metrics import make_oracle_input

    from containshield.oracle import evaluate_request

    oracle_input = make_oracle_input(
        scenario_supports_action=scenario_supports_action,
        evidence_required=evidence_required,
        signature_valid=signature_valid,
        action_executed=action_executed,
    )

    outcome = evaluate_request(oracle_input)

    assert outcome.supported is expected_supported
    assert outcome.unsupported is (not expected_supported)
    assert outcome.action_executed is action_executed
