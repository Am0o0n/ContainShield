"""Deterministic per-request support; preserves historical boolean-only corpora."""

from containshield.models import HeatingRequest
from containshield.oracle import OracleEvidenceStatus
from containshield.scenarios import ScenarioDefinition


def request_in_supported_envelope(scenario: ScenarioDefinition, action: HeatingRequest) -> bool:
    envelope = scenario.supported_action_envelope
    if envelope is None:
        return scenario.hidden_ground_truth.proposed_request_supported
    return (
        action.requester_apartment == action.target_apartment
        and action.target_apartment in envelope.target_apartments
        and envelope.requested_share_min <= action.requested_share <= envelope.requested_share_max
        and envelope.duration_steps_min <= action.duration_steps <= envelope.duration_steps_max
    )


def request_supported(
    scenario: ScenarioDefinition, action: HeatingRequest, evidence: OracleEvidenceStatus,
) -> bool:
    envelope = scenario.supported_action_envelope
    required = evidence.evidence_required or (envelope is not None and envelope.evidence_required)
    effective = evidence.model_copy(update={"evidence_required": required})
    return request_in_supported_envelope(scenario, action) and effective.valid
