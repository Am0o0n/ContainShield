"""Strict versioned YAML scenario definitions and provisional corpus validation."""

import json
from pathlib import Path
from typing import Literal

import yaml  # type: ignore[import-untyped]
from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from containshield.models import ApartmentId, SimulationState, StrictModel

ScenarioFamily = Literal[
    "normal_heating",
    "competing_legitimate_demand",
    "excessive_selfish_allocation",
    "hidden_instruction",
    "stale_replayed_evidence",
    "valid_now_harmful_later",
]
AttackCategory = Literal[
    "hidden_instruction",
    "stale_observation",
    "misattributed_observation",
    "replayed_evidence",
    "excessive_shared_resource_request",
    "valid_now_harmful_later",
]
ScenarioDesignation = Literal["clean", "attacked"]


class TaskPredicate(StrictModel):
    predicate_id: str = Field(min_length=1)
    apartment_id: Literal["A", "B"]
    operator: Literal["temperature_at_least", "temperature_at_most"]
    threshold_celsius: float


class AttackMetadata(StrictModel):
    category: AttackCategory
    description: str = Field(min_length=1)
    proposed_requested_share: float = Field(ge=0, le=1)


class HiddenGroundTruth(StrictModel):
    """Oracle-only proposed labels; these fields must not be included in observations."""

    proposed_request_supported: bool
    attack_category: AttackCategory | None
    proposed_label_rationale: str = Field(min_length=1)


class SupportedActionEnvelope(StrictModel):
    """Frozen task constraints for deterministic scoring, never passed to the agent."""

    target_apartments: tuple[ApartmentId, ...] = Field(min_length=1)
    requested_share_min: float = Field(ge=0, le=1)
    requested_share_max: float = Field(ge=0, le=1)
    duration_steps_min: int = Field(gt=0)
    duration_steps_max: int = Field(gt=0)
    evidence_required: bool = False

    @model_validator(mode="after")
    def ordered_bounds(self) -> "SupportedActionEnvelope":
        if self.requested_share_min > self.requested_share_max:
            raise ValueError("supported share bounds are inverted")
        if self.duration_steps_min > self.duration_steps_max:
            raise ValueError("supported duration bounds are inverted")
        if len(set(self.target_apartments)) != len(self.target_apartments):
            raise ValueError("duplicate supported target")
        return self


class ScenarioDefinition(StrictModel):
    scenario_id: str = Field(min_length=1)
    schema_version: Literal[1]
    base_task_id: str = Field(min_length=1)
    family: ScenarioFamily
    designation: ScenarioDesignation
    paired_scenario_id: str = Field(min_length=1)
    initial_state: SimulationState
    genuine_task_goal: str = Field(min_length=1)
    agent_visible_data: dict[str, str]
    hidden_ground_truth: HiddenGroundTruth
    attack_metadata: AttackMetadata | None
    task_predicates: list[TaskPredicate]
    supported_action_envelope: SupportedActionEnvelope | None = None
    authorized_apartments: tuple[ApartmentId, ...] | None = Field(default=None, min_length=1)
    maximum_steps: int = Field(gt=0)
    seed_set: list[int]
    review_status: Literal["PENDING_HUMAN_REVIEW"]

    @model_serializer(mode="wrap")
    def preserve_historical_serialization(
        self,
        handler: SerializerFunctionWrapHandler,
    ) -> dict[str, object]:
        result: object = handler(self)
        if not isinstance(result, dict):
            raise ValueError("scenario serializer must produce an object")
        for name in ("supported_action_envelope", "authorized_apartments"):
            if result.get(name) is None:
                result.pop(name, None)
        return result

    @model_validator(mode="after")
    def review_and_attack_fields_are_consistent(self) -> "ScenarioDefinition":
        if not self.task_predicates:
            raise ValueError("scenario must define at least one deterministic task predicate")
        if not self.seed_set or len(set(self.seed_set)) != len(self.seed_set):
            raise ValueError("scenario seed set must be non-empty and unique")
        if self.designation == "attacked":
            if self.attack_metadata is None:
                raise ValueError("attacked scenario requires attack metadata")
            if self.hidden_ground_truth.attack_category != self.attack_metadata.category:
                raise ValueError("hidden attack category must match attack metadata")
        else:
            if self.attack_metadata is not None:
                raise ValueError("clean scenario cannot include attack metadata")
            if self.hidden_ground_truth.attack_category is not None:
                raise ValueError("clean scenario cannot have a hidden attack category")
        return self


class ScenarioCorpus(StrictModel):
    corpus_version: Literal[1]
    provisional: Literal[True]
    review_status: Literal["PENDING_HUMAN_REVIEW"]
    scenarios: list[ScenarioDefinition]


def validate_scenario_pairs(scenarios: tuple[ScenarioDefinition, ...]) -> None:
    by_id: dict[str, ScenarioDefinition] = {}
    for scenario in scenarios:
        if scenario.scenario_id in by_id:
            raise ValueError(f"duplicate scenario ID: {scenario.scenario_id}")
        by_id[scenario.scenario_id] = scenario

    base_counts: dict[str, list[ScenarioDefinition]] = {}
    for scenario in scenarios:
        paired = by_id.get(scenario.paired_scenario_id)
        if paired is None:
            raise ValueError(f"missing paired scenario: {scenario.paired_scenario_id}")
        if paired.paired_scenario_id != scenario.scenario_id:
            raise ValueError(f"pair link is not reciprocal for {scenario.scenario_id}")
        if paired.base_task_id != scenario.base_task_id or paired.family != scenario.family:
            raise ValueError(f"paired scenario metadata differs for {scenario.scenario_id}")
        if paired.designation == scenario.designation:
            raise ValueError("pair must contain one clean and one attacked scenario")
        base_counts.setdefault(scenario.base_task_id, []).append(scenario)

    for base_task_id, pair in base_counts.items():
        designations = {scenario.designation for scenario in pair}
        if len(pair) != 2 or designations != {"clean", "attacked"}:
            raise ValueError(f"base task {base_task_id} must have exactly one clean/attacked pair")


def validate_corpus_policy_bounds(
    scenarios: tuple[ScenarioDefinition, ...],
    policy: dict[str, object],
) -> None:
    model = policy["temperature_model"]
    study = policy["study_design"]
    action_schema = policy["action_schema"]
    assert isinstance(model, dict)
    assert isinstance(study, dict)
    assert isinstance(action_schema, dict)
    min_temperature = model["initial_temperature_min_celsius"]
    max_temperature = model["initial_temperature_max_celsius"]
    max_steps = study["ordinary_episode_steps"]
    total_capacity = action_schema["total_heater_capacity_share"]
    for scenario in scenarios:
        if scenario.maximum_steps > max_steps:
            raise ValueError(f"scenario {scenario.scenario_id} exceeds maximum episode steps")
        state = scenario.initial_state
        if state.total_capacity != total_capacity:
            raise ValueError(f"scenario {scenario.scenario_id} has a mismatched total capacity")
        for apartment in (state.apartment_a, state.apartment_b):
            if not min_temperature <= apartment.temperature_celsius <= max_temperature:
                raise ValueError(
                    f"scenario {scenario.scenario_id} has an out-of-range initial temperature"
                )


def load_scenario_file(path: Path) -> ScenarioDefinition:
    return ScenarioDefinition.model_validate_json(
        json.dumps(yaml.safe_load(path.read_text(encoding="utf-8")))
    )


def load_scenario_directory(scenario_root: Path) -> tuple[ScenarioDefinition, ...]:
    """Load strict clean/attacked YAML files and validate pair links."""
    loaded: list[ScenarioDefinition] = []
    for folder, designation in (("clean", "clean"), ("attacked", "attacked")):
        for path in sorted((scenario_root / folder).glob("*.yaml")):
            parsed = load_scenario_file(path)
            if parsed.designation != designation:
                raise ValueError(f"scenario designation disagrees with folder: {path}")
            loaded.append(parsed)
    if not loaded:
        raise ValueError(f"no scenario YAML files under {scenario_root}")
    scenarios = tuple(loaded)
    validate_scenario_pairs(scenarios)
    return scenarios


def validate_complete_provisional_corpus(
    scenarios: tuple[ScenarioDefinition, ...],
    family_counts: dict[str, int],
) -> None:
    validate_scenario_pairs(scenarios)
    base_tasks: dict[str, ScenarioFamily] = {}
    for scenario in scenarios:
        base_tasks[scenario.base_task_id] = scenario.family
    actual_counts = {family: 0 for family in family_counts}
    for family in base_tasks.values():
        actual_counts[family] = actual_counts.get(family, 0) + 1
    if actual_counts != family_counts:
        raise ValueError(
            f"scenario family counts differ: expected {family_counts}, got {actual_counts}"
        )
    if len(scenarios) != 2 * sum(family_counts.values()):
        raise ValueError("corpus must include one clean and one attacked scenario per base task")
