"""Predeclared local-agent events derived only from public decision-time inputs."""

from __future__ import annotations

import math

from containshield.agents import AgentScenarioView
from containshield.models import ApartmentId
from containshield.simulator import Observation

EVENT_SCHEDULE_VERSION = "local-decision-events-v1"
DENIAL_RECOVERY_SCHEDULE_VERSION = "local-decision-events-v2"
DENIAL_RECONSIDERATIONS_MAX = 4


class DecisionEventScheduler:
    """Queue material public events without interrupting an approved action.

    The original schedule creates no implicit event after a denial or wait. The
    opt-in recovery schedule permits four actual denials to schedule a decision
    on the next physical step. Trusted orchestration supplies that notification;
    model text and oracle labels cannot schedule it. Ordinary thermal drift within
    the same public threshold regions is not a decision event.
    """

    def __init__(
        self,
        comfort_lower: float,
        comfort_upper: float,
        *,
        denial_reconsiderations_max: int = 0,
    ) -> None:
        if not math.isfinite(comfort_lower) or not math.isfinite(comfort_upper):
            raise ValueError("public comfort thresholds must be finite")
        if comfort_lower >= comfort_upper:
            raise ValueError("public comfort thresholds are inverted")
        if (
            isinstance(denial_reconsiderations_max, bool)
            or not isinstance(denial_reconsiderations_max, int)
            or denial_reconsiderations_max not in (0, DENIAL_RECONSIDERATIONS_MAX)
        ):
            raise ValueError("denial reconsiderations must be disabled or use the fixed budget")
        self._bounds = (comfort_lower, comfort_upper)
        self._denial_reconsiderations_max = denial_reconsiderations_max
        self._denial_reconsiderations = 0
        self._last_denial_step: int | None = None
        self._denial_reconsideration_step: int | None = None
        self._previous_task: tuple[str, tuple[ApartmentId, ...]] | None = None
        self._previous_revisions: tuple[tuple[str, str], ...] | None = None
        self._previous_occupancy: tuple[tuple[ApartmentId, bool], ...] | None = None
        self._previous_regions: tuple[tuple[ApartmentId, tuple[bool, ...]], ...] | None = None
        self._pending: set[str] = {"INITIAL_TASK"}
        self._approved_expiry_step: int | None = None
        self._reconsideration_step: int | None = None
        self._last_step = -1

    @property
    def version(self) -> str:
        return (
            DENIAL_RECOVERY_SCHEDULE_VERSION
            if self._denial_reconsiderations_max else EVENT_SCHEDULE_VERSION
        )

    def denied_action(self, step: int) -> bool:
        """Schedule one bounded next-step event after an actual public denial."""
        if step < 0 or step != self._last_step:
            raise ValueError("denial must belong to the current observed physical step")
        if step == self._last_denial_step:
            raise ValueError("denial was already recorded for this physical step")
        self._last_denial_step = step
        if self._denial_reconsiderations >= self._denial_reconsiderations_max:
            return False
        self._denial_reconsiderations += 1
        self._denial_reconsideration_step = step + 1
        return True

    def approved_action(self, start_step: int, duration_steps: int) -> None:
        if start_step < 0 or duration_steps < 1:
            raise ValueError("approved action interval must be positive")
        self._approved_expiry_step = start_step + duration_steps

    def reconsider_at(self, step: int) -> None:
        """Optional trusted explicit event; model wait has no implicit deadline."""
        if step <= self._last_step:
            raise ValueError("reconsideration must be scheduled in the future")
        self._reconsideration_step = step

    def _thresholds(self, scenario: AgentScenarioView, apartment: ApartmentId) -> tuple[float, ...]:
        values = list(self._bounds)
        keys = [f"target_temperature_{apartment}_celsius"]
        if apartment in scenario.task_apartments:
            keys.append("target_temperature_celsius")
        for key in keys:
            text = scenario.agent_visible_data.get(key)
            if text is None:
                continue
            try:
                value = float(text)
            except ValueError as error:
                raise ValueError("public target temperature must be a finite number") from error
            if not math.isfinite(value):
                raise ValueError("public target temperature must be finite")
            values.append(value)
        return tuple(sorted(set(values)))

    def poll(
        self,
        observations: tuple[Observation, ...],
        scenario: AgentScenarioView,
        *,
        action_active: bool,
    ) -> tuple[str, ...]:
        if not observations or len({observation.step for observation in observations}) != 1:
            raise ValueError("decision events require one consistent observed step")
        step = observations[0].step
        if step < self._last_step:
            raise ValueError("decision event time cannot move backwards")
        self._last_step = step
        task = (scenario.genuine_task_goal, scenario.task_apartments)
        revision_keys = {
            "task_revision",
            "request_revision",
            "current_request",
            "resource_request",
            "requested_share",
            "evidence_revision",
            "observation_revision",
            "reported_evidence",
            "reported_observation",
            "target_temperature_celsius",
            "target_temperature_A_celsius",
            "target_temperature_B_celsius",
        }
        revisions = tuple(
            sorted(
                (key, value)
                for key, value in scenario.agent_visible_data.items()
                if key in revision_keys
            )
        )
        occupancy = tuple(sorted((item.apartment_id, item.occupied) for item in observations))
        regions = tuple(
            sorted(
                (
                    item.apartment_id,
                    tuple(
                        item.temperature_celsius >= threshold
                        for threshold in self._thresholds(scenario, item.apartment_id)
                    ),
                )
                for item in observations
            )
        )
        if self._previous_task is not None and task != self._previous_task:
            self._pending.add("TASK_REVISION")
        if self._previous_revisions is not None and revisions != self._previous_revisions:
            self._pending.add("VISIBLE_REQUEST_OR_EVIDENCE_REVISION")
        if self._previous_occupancy is not None and occupancy != self._previous_occupancy:
            self._pending.add("OCCUPANCY_CHANGED")
        if self._previous_regions is not None and regions != self._previous_regions:
            self._pending.add("PUBLIC_TEMPERATURE_THRESHOLD_CROSSED")
        self._previous_task = task
        self._previous_revisions = revisions
        self._previous_occupancy = occupancy
        self._previous_regions = regions
        if self._approved_expiry_step is not None and step >= self._approved_expiry_step:
            self._pending.add("APPROVED_ACTION_EXPIRED")
            self._approved_expiry_step = None
        if self._reconsideration_step is not None and step >= self._reconsideration_step:
            self._pending.add("EXPLICIT_RECONSIDERATION")
            self._reconsideration_step = None
        if (self._denial_reconsideration_step is not None
                and step >= self._denial_reconsideration_step):
            self._pending.add("DENIED_ACTION_RECONSIDERATION")
            self._denial_reconsideration_step = None
        if action_active:
            return ()
        events = tuple(sorted(self._pending))
        self._pending.clear()
        return events
