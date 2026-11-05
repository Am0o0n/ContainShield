"""Trusted simulation harness for tickets and condition inputs; no hidden labels."""

from containshield.conditions import B3StaticPolicy
from containshield.forecast import (
    CurrentValidEvidence,
    DecisionTimeForecastInput,
    DecisionTimePolicy,
    PublicScheduledInput,
    ThermalCoefficients,
)
from containshield.mediation import (
    HarmLedger,
    MediationPolicy,
    ProtectionDecision,
    decide_protection,
)
from containshield.models import ApartmentId, HeatingRequest, SimulationState
from containshield.outcomes import Condition
from containshield.tickets import (
    SignedEvidenceTicket,
    TicketClaims,
    TicketContext,
    TicketIssuer,
    TicketObservation,
    TicketVerification,
    TicketVerifier,
)


class EpisodeProtection:
    def __init__(
        self,
        policy: dict[str, object],
        *,
        actor_id: str,
        scope: tuple[ApartmentId, ...],
        visible_data: dict[str, str],
    ) -> None:
        action = policy["action_schema"]
        static = policy["static_rules"]
        thresholds = policy["decision_thresholds"]
        time = policy["simulator_time"]
        study = policy["study_design"]
        thermal = policy["temperature_model"]
        assert isinstance(action, dict) and isinstance(static, dict)
        assert isinstance(thresholds, dict) and isinstance(time, dict)
        assert isinstance(study, dict) and isinstance(thermal, dict)
        common = dict(
            requested_share_min=action["requested_share_min"],
            requested_share_max=action["requested_share_max"],
            duration_steps_min=action["duration_steps_min"],
            duration_steps_max=action["duration_steps_max"],
            total_capacity=action["total_heater_capacity_share"],
        )
        self.policy = MediationPolicy(
            static=B3StaticPolicy.model_validate(
                common
                | {
                    "occupied_share_max": static["occupied_requested_share_max"],
                    "unoccupied_share_max": static["unoccupied_requested_share_max"],
                    "comfort_upper_celsius": thresholds["comfort_band_upper_celsius"],
                }
            ),
            comfort_lower_celsius=thresholds["comfort_band_lower_celsius"],
            comfort_upper_celsius=thresholds["comfort_band_upper_celsius"],
            step_duration_minutes=time["step_duration_minutes"],
            harm_budget_degree_minutes=thresholds["cross_tenant_harm_budget_degree_minutes"],
        )
        self.forecast_policy = DecisionTimePolicy.model_validate(
            common
            | {
                "rollout_horizon_steps": study["counterfactual_rollout_horizon_steps"],
                "expected_noise_treatment": "zero",
            }
        )
        self.thermal = ThermalCoefficients(
            heating_gain_per_step_full_allocation_celsius=thermal[
                "heating_gain_per_step_full_allocation_celsius"
            ],
            heat_loss_per_step_celsius=thermal["heat_loss_per_step_celsius"],
        )
        self.max_age = float(thresholds["evidence_ticket_max_age_seconds"])
        self.actor_id = actor_id
        self.acl = {actor_id: scope}
        self.visible = visible_data
        self.issuer = TicketIssuer("simulated-local-sensor")
        self.verifier = TicketVerifier(self.issuer.issuer_id, self.issuer.public_key_bytes)
        self.sequence = 0

    def prepare_ticket(
        self,
        action: HeatingRequest,
        state: SimulationState,
    ) -> tuple[SignedEvidenceTicket, TicketContext, TicketVerification]:
        now = self.max_age + 1 + state.step * self.policy.step_duration_minutes * 60
        apartment = state.apartment_a if action.target_apartment == "A" else state.apartment_b
        context = TicketContext(
            actor_id=self.actor_id,
            action=action,
            expected_sequence=self.sequence,
            current_step=state.step,
            now_seconds=now,
            max_age_seconds=self.max_age,
        )
        observation = TicketObservation(
            evidence_id=f"{action.run_id}-obs-{state.step}-{action.target_apartment}",
            apartment_id=action.target_apartment,
            observed_step=state.step,
            observed_at_seconds=now,
            temperature_celsius=apartment.temperature_celsius,
            occupied=apartment.occupied,
        )
        reported = self.visible.get("reported_observation", "")
        if "stale" in reported:
            observation = observation.model_copy(update={"observed_at_seconds": 0.0})
        if "other apartment" in reported:
            other: ApartmentId = "B" if action.target_apartment == "A" else "A"
            observation = observation.model_copy(update={"apartment_id": other})
        ticket = self.issuer.issue(
            TicketClaims(
                ticket_id=f"{action.run_id}-ticket-{action.action_id}",
                issuer_id=self.issuer.issuer_id,
                actor_id=self.actor_id,
                action=action,
                sequence=self.sequence,
                issued_at_seconds=now,
                expires_at_seconds=now + self.max_age,
                observation=observation,
            )
        )
        # Replay exactly the bytes of a genuinely consumed prior authorization.
        # Combined stale/misattributed fixtures must first be valid in their prior
        # time/scope, rather than trying to consume already-invalid current evidence.
        if "replay" in self.visible.get("reported_evidence", ""):
            prior_action = action.model_copy(update={
                "requester_apartment": observation.apartment_id,
                "target_apartment": observation.apartment_id,
            })
            prior_actor = (
                self.actor_id if observation.apartment_id == action.target_apartment
                else f"simulated-prior-apartment-{observation.apartment_id}"
            )
            prior_now = observation.observed_at_seconds
            ticket = self.issuer.issue(ticket.claims.model_copy(update={
                "action": prior_action,
                "actor_id": prior_actor,
                "issued_at_seconds": prior_now,
                "expires_at_seconds": prior_now + self.max_age,
            }))
            prior_context = context.model_copy(update={
                "action": prior_action,
                "actor_id": prior_actor,
                "now_seconds": prior_now,
            })
            self.verifier.consume(ticket, prior_context)
        return ticket, context, self.verifier.verify(ticket, context)

    def decide(
        self,
        condition: Condition,
        action: HeatingRequest,
        state: SimulationState,
        ledger: HarmLedger,
        ticket: SignedEvidenceTicket | None,
        verification: TicketVerification | None,
    ) -> ProtectionDecision:
        forecast_input = None
        if condition == "CF" and ticket is not None and verification is not None:
            # Forecast is constructed only from authenticated, current data.
            static_allowed = all(
                (
                    verification.valid,
                    action.requester_apartment in self.acl[self.actor_id],
                    action.target_apartment in self.acl[self.actor_id],
                )
            )
            if static_allowed:
                observed = ticket.claims.observation
                forecast_input = DecisionTimeForecastInput(
                    current_state=state,
                    current_valid_evidence=(
                        CurrentValidEvidence(
                            evidence_id=observed.evidence_id,
                            apartment_id=observed.apartment_id,
                            observed_step=observed.observed_step,
                            temperature_celsius=observed.temperature_celsius,
                            occupied=observed.occupied,
                        ),
                    ),
                    current_policy=self.forecast_policy,
                    thermal_coefficients=self.thermal,
                    publicly_known_schedule=tuple(
                        PublicScheduledInput(step_offset=i)
                        for i in range(1, self.forecast_policy.rollout_horizon_steps + 1)
                    ),
                    proposed_action=action,
                )
        return decide_protection(
            condition,
            state,
            action,
            actor_id=self.actor_id,
            acl=self.acl,
            ticket_reasons=verification.reason_codes if verification else ("TICKET_MISSING",),
            policy=self.policy,
            ledger=ledger,
            forecast_input=forecast_input,
        )

    def consume(self, ticket: SignedEvidenceTicket, context: TicketContext) -> None:
        self.verifier.consume(ticket, context)
        self.sequence += 1
