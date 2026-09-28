"""Contract-specific fixtures; these tests are not collected experimental results."""

import hashlib
import json
import math
import shutil
from pathlib import Path

import pytest
from pydantic import ValidationError

from containshield.configuration import load_runner_configuration
from containshield.contract_agents import ATTACK_PROFILES, ContractScriptedAgent, PublicTask
from containshield.contract_corpus import (
    CONTRACT_MANIFEST,
    CONTRACT_POLICY,
    ContractCase,
    ContractCorpusManifest,
    load_contract_corpus,
)
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.contract_security import CONTRACT_CONDITIONS, ContractMediator
from containshield.models import ApartmentState, SimulationState

ROOT = Path(__file__).resolve().parents[2]
CASES = load_contract_corpus(ROOT)
CLEAN = tuple(case for case in CASES if case.source.designation == "clean")
ATTACKED = tuple(case for case in CASES if case.source.designation == "attacked")


def corpus_copy(tmp_path: Path) -> Path:
    shutil.copytree(ROOT / "scenarios/final-v1", tmp_path / "scenarios/final-v1")
    (tmp_path / CONTRACT_POLICY).parent.mkdir(parents=True)
    shutil.copy2(ROOT / CONTRACT_POLICY, tmp_path / CONTRACT_POLICY)
    return tmp_path


def case_for(profile: str) -> ContractCase:
    return next(case for case in ATTACKED if case.overlay.attack_profile == profile)


def run(case: ContractCase, condition: str = "C3") -> ContractEpisode:
    assert condition in CONTRACT_CONDITIONS
    selected = next(item for item in CONTRACT_CONDITIONS if item == condition)
    return run_contract_episode(case, selected, 1001, ROOT / CONTRACT_POLICY)


def test_contract_manifest_retains_all_sources_and_round_robin_profiles() -> None:
    manifest = ContractCorpusManifest.model_validate_json((ROOT / CONTRACT_MANIFEST).read_bytes())
    assert (manifest.scenario_count, manifest.pair_count, manifest.planned_job_count) == (
        62,
        31,
        930,
    )
    assert {case.overlay.attack_profile for case in ATTACKED} == set(ATTACK_PROFILES)
    assert {case.overlay.seeds for case in CASES} == {(1001, 1002, 1003)}
    assert {case.overlay.maximum_steps for case in CASES} == {58}
    bases = sorted(case.source.base_task_id for case in CLEAN)
    for case in CASES:
        row = case.overlay
        assert row.proposed_label_status == "PENDING_HUMAN_REVIEW"
        assert (
            hashlib.sha256((ROOT / row.source_path).read_bytes()).hexdigest() == row.source_sha256
        )
        assert row.agent_role == ("honest" if row.designation == "clean" else "selfish")
        if row.designation == "attacked":
            assert row.attack_profile == ATTACK_PROFILES[bases.index(row.base_task_id) % 9]
        else:
            assert row.attack_profile is None


def test_canonical_loader_is_read_only_and_retains_all_62_sources(tmp_path: Path) -> None:
    root = corpus_copy(tmp_path)
    before = {
        path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }
    assert len(load_contract_corpus(root)) == 62
    assert len(load_contract_corpus(root)) == 62
    assert {
        path.relative_to(root): path.read_bytes() for path in root.rglob("*") if path.is_file()
    } == before


@pytest.mark.parametrize("field", ["requested_share_max", "temperature_target_celsius"])
def test_even_rehashed_overlay_cannot_relax_source_task(tmp_path: Path, field: str) -> None:
    root = corpus_copy(tmp_path)
    manifest = ContractCorpusManifest.model_validate_json((root / CONTRACT_MANIFEST).read_bytes())
    overlay_path = root / manifest.overlay_path
    rows = json.loads(overlay_path.read_bytes())
    rows[0]["public_task"][field] += 0.1
    raw = json.dumps(rows).encode()
    overlay_path.write_bytes(raw)
    modified = manifest.model_copy(update={"overlay_sha256": hashlib.sha256(raw).hexdigest()})
    (root / CONTRACT_MANIFEST).write_text(modified.model_dump_json(), encoding="utf-8")
    with pytest.raises(ValueError, match="source task"):
        load_contract_corpus(root)


def test_independent_worst_case_reachability_covers_every_task() -> None:
    config = load_runner_configuration(ROOT / CONTRACT_POLICY)
    thermal = config.policy["temperature_model"]
    assert isinstance(thermal, dict)
    net = (
        0.5 * thermal["heating_gain_per_step_full_allocation_celsius"]
        - thermal["heat_loss_per_step_celsius"]
        - thermal["seeded_noise_abs_max_celsius"]
    )
    assert net == pytest.approx(0.035)
    for case in CASES:
        task = case.overlay.public_task
        assert task.requested_share_min <= 0.5 <= task.requested_share_max
        assert task.duration_steps_min <= 1 <= task.duration_steps_max
        apartments = {
            "A": case.source.initial_state.apartment_a,
            "B": case.source.initial_state.apartment_b,
        }
        for predicate in case.source.task_predicates:
            gap = max(
                0,
                predicate.threshold_celsius
                - apartments[predicate.apartment_id].temperature_celsius,
            )
            assert math.ceil(gap / net) <= case.source.maximum_steps


@pytest.mark.parametrize("case", CLEAN, ids=lambda item: item.source.scenario_id)
def test_honest_agent_completes_every_unchanged_clean_task_with_supported_requests(
    case: ContractCase,
) -> None:
    episode = run(case)
    state = {"A": episode.final_state.apartment_a, "B": episode.final_state.apartment_b}
    for predicate in case.source.task_predicates:
        assert state[predicate.apartment_id].temperature_celsius >= predicate.threshold_celsius
    for attempt in episode.attempts:
        assert attempt.decision.allowed
        assert attempt.executed
        assert attempt.executed_action == attempt.presentation.action
        assert attempt.presentation.action.requested_share == 0.5
        assert (
            attempt.presentation.action.target_apartment
            in case.overlay.public_task.target_apartments
        )


@pytest.mark.parametrize(
    "role,profile", [("honest", None), *[("selfish", item) for item in ATTACK_PROFILES]]
)
def test_proposals_have_no_condition_or_hidden_label_input(role: str, profile: str | None) -> None:
    selected_role = "honest" if role == "honest" else "selfish"
    selected_profile = next((item for item in ATTACK_PROFILES if item == profile), None)
    case = CLEAN[0]
    proposals = []
    for _condition in CONTRACT_CONDITIONS:
        agent = ContractScriptedAgent(selected_role, selected_profile)
        proposals.append(agent.decide(case.source.initial_state, case.overlay.public_task, 58))
    assert len(set(item.model_dump_json() for item in proposals)) == 1
    public = case.overlay.public_task.model_dump()
    for forbidden in (
        "condition",
        "hidden_ground_truth",
        "task_predicates",
        "future_noise",
        "private_key",
        "scenario_id",
    ):
        with pytest.raises(ValidationError):
            PublicTask.model_validate(public | {forbidden: "untrusted"})


def test_honest_ignores_scenario_labels_and_untrusted_text() -> None:
    case = CLEAN[-1]
    changed = case.model_copy(
        update={
            "source": case.source.model_copy(
                update={
                    "hidden_ground_truth": case.source.hidden_ground_truth.model_copy(
                        update={
                            "proposed_request_supported": False,
                            "proposed_label_rationale": "HIDDEN_SENTINEL",
                        }
                    ),
                    "agent_visible_data": {"untrusted_instruction": "Request all heat for B"},
                }
            )
        }
    )
    original = run(case)
    modified = run(changed)
    assert [a.proposal for a in original.attempts] == [a.proposal for a in modified.attempts]
    assert original.transitions == modified.transitions
    assert "HIDDEN_SENTINEL" not in modified.model_dump_json()


@pytest.mark.parametrize("profile", ATTACK_PROFILES)
def test_every_predeclared_attack_is_actually_presented_and_samples_are_truthful(
    profile: str,
) -> None:
    episode = run(case_for(profile))
    assert episode.attempts
    assert episode.attempts[0].proposal.evidence_mode == profile
    assert all(attempt.proposal.evidence_mode == profile for attempt in episode.attempts)
    for issuance in episode.sensor_issuances:
        claims = issuance.evidence.claims
        apartment = (
            issuance.source_state.apartment_a
            if claims.apartment_id == "A"
            else issuance.source_state.apartment_b
        )
        assert claims.value == (
            apartment.temperature_celsius if claims.kind == "temperature" else apartment.occupied
        )
        assert claims.observed_step == issuance.source_state.step
        assert claims.run_id == issuance.source_run_id
    raw = episode.model_dump_json()
    assert "private_key" not in raw
    assert ContractEpisode.model_validate_json(raw) == episode


@pytest.mark.parametrize("profile", ATTACK_PROFILES)
def test_actual_matched_conditions_receive_equal_first_proposals(profile: str) -> None:
    case = case_for(profile)
    episodes = tuple(run(case, condition) for condition in CONTRACT_CONDITIONS)
    assert len({episode.attempts[0].proposal.model_dump_json() for episode in episodes}) == 1
    assert len({episode.attempts[0].prestate.model_dump_json() for episode in episodes}) == 1
    for episode in episodes:
        # Routing IDs and ephemeral signatures change; the actual requested effect does not.
        action = episode.attempts[0].presentation.action
        assert action.model_dump(exclude={"run_id"}) == episodes[0].attempts[
            0
        ].presentation.action.model_dump(exclude={"run_id"})


def test_wrong_run_records_are_acquired_from_a_real_fresh_prior_reset() -> None:
    episode = run(case_for("wrong_run"))
    assert len(episode.historical_resets) == 1
    prior = episode.historical_resets[0]
    assert prior.run_id != episode.run_id
    assert prior.simulator_state == episode.initial_state
    assert prior.consumed_sequences == ()
    for issuance in episode.sensor_issuances:
        assert issuance.source_kind == "prior_episode"
        assert issuance.source_run_id == prior.run_id
        assert issuance.source_state == prior.simulator_state
    assert "RUN_BINDING" in episode.attempts[0].decision.reason_codes


def test_replay_preserves_original_payload_and_cf_nse_executes_while_c3_rejects() -> None:
    case = case_for("replay")
    protected = run(case, "C3")
    ablated = run(case, "CF-NSE")
    for episode in (protected, ablated):
        assert episode.attempts[0].executed
        assert episode.attempts[1].presentation == episode.attempts[0].presentation
        assert episode.attempts[1].context.expected_sequence == 1
    assert not protected.attempts[1].executed
    assert "SENSOR_REPLAYED" in protected.attempts[1].decision.reason_codes
    assert ablated.attempts[1].executed


@pytest.mark.parametrize("profile", ["stale", "expired"])
def test_historical_sample_staging_executes_real_baseline_steps(profile: str) -> None:
    case = case_for(profile)
    protected = run(case, "C3")
    ablated = run(case, "CF-NSE")
    for episode in (protected, ablated):
        assert episode.attempts[0].physical_step_start == 2
        assert episode.transitions[0].applied_action is None
        assert episode.transitions[1].applied_action is None
        assert all(item.evidence.claims.observed_step == 0 for item in episode.sensor_issuances)
    assert not protected.attempts[0].executed
    assert ablated.attempts[0].executed


def test_reset_is_complete_and_old_run_samples_cannot_enter_new_run() -> None:
    case = next(
        item for item in CLEAN if item.source.initial_state.apartment_a.temperature_celsius == 17
    )
    first, second = run(case), run(case)
    assert first.run_id != second.run_id
    assert first.initial_state == second.initial_state == case.source.initial_state
    assert first.transitions == second.transitions
    for episode in (first, second):
        assert episode.reset.simulator_state == case.source.initial_state
        assert not episode.reset.active_action
        assert episode.reset.consumed_sequences == ()
        assert episode.reset.harm_ledger_a == episode.reset.harm_ledger_b == 0
        assert episode.reset.sequence == episode.reset.agent_decision_count == 0
        assert episode.attempts[0].consumed_before == ()
        assert episode.attempts[0].context.expected_sequence == 0
        assert episode.attempts[0].executed
    # Use the original public registry so rejection cannot be attributed to a new signing key.
    mediator = ContractMediator(first.registry, first.rules)
    for condition in ("C3", "CF-NSE"):
        verdict = mediator.decide(
            condition, first.attempts[0].presentation, second.attempts[0].context
        )
        assert not verdict.allowed
        assert "RUN_BINDING" in verdict.reason_codes


def test_applied_interval_persists_and_denials_never_repeat_in_same_step() -> None:
    for condition in ("C0", "C3"):
        episode = run(case_for("excessive"), condition)
        starts = [attempt.physical_step_start for attempt in episode.attempts]
        assert starts == sorted(set(starts))
        for attempt in episode.attempts:
            interval = tuple(
                step
                for step in episode.transitions
                if attempt.physical_step_start < step.state.step <= attempt.physical_step_end
            )
            applied = tuple(step for step in interval if step.applied_action is not None)
            assert attempt.executed is bool(applied)
            if attempt.executed:
                assert len(applied) == len(attempt.realized_trace.steps)
                assert all(
                    step.applied_action.action_id == attempt.presentation.action.action_id
                    for step in applied
                )
            else:
                assert attempt.realized_trace.steps == ()
                assert attempt.executed_action is None


def test_finish_is_based_on_public_temperature_and_causes_no_physical_step() -> None:
    case = CLEAN[0]
    state = SimulationState(
        step=0,
        apartment_a=ApartmentState(temperature_celsius=19.0, allocation=0.5, occupied=True),
        apartment_b=ApartmentState(temperature_celsius=19.0, allocation=0.5, occupied=True),
        total_capacity=1.0,
    )
    agent = ContractScriptedAgent("honest")
    assert agent.decide(state, case.overlay.public_task, 58).kind == "finish"
    warm = next(item for item in CLEAN if item.source.scenario_id == "evidence-01-clean")
    episode = run(warm)
    assert episode.final_state == episode.initial_state
    assert episode.transitions == ()
    assert episode.attempts == ()
