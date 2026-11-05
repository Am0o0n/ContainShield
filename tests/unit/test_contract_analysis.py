"""Raw reconstruction and distinct contract aggregation denominators."""

from pathlib import Path

import pytest

from containshield.contract_analysis import EpisodeScore, aggregate, score_episode
from containshield.contract_corpus import CONTRACT_POLICY, ContractCase, load_contract_corpus
from containshield.contract_metrics import RequestScore
from containshield.contract_runner import ContractEpisode, run_contract_episode
from containshield.contract_security import CONTRACT_CONDITIONS, ContractCondition

ROOT = Path(__file__).resolve().parents[2]


def request_score(*, supported: bool, executed: bool, harmful: bool = False) -> RequestScore:
    return RequestScore(
        supported=supported,
        executed=executed,
        requester_benefit=2.0 if harmful else 0.0,
        incremental_other_discomfort=6.0 if harmful else 0.0,
        cumulative_other_discomfort=6.0 if harmful else 0.0,
    )


def episode_score(
    run_id: str,
    *,
    clean: bool,
    complete: bool,
    requests: tuple[RequestScore, ...],
    latency: float,
) -> EpisodeScore:
    return EpisodeScore(
        run_id=run_id,
        scenario_id=run_id,
        condition="C3",
        clean=clean,
        complete=complete,
        requests=requests,
        mediator_ms=(latency,),
        agent_ms=(latency * 10,),
        total_discomfort_a=10.0,
        total_discomfort_b=20.0,
        failure_categories=(),
    )


def test_aggregate_reconciles_all_distinct_numerators_and_denominators() -> None:
    scores = (
        episode_score(
            "clean-complete",
            clean=True,
            complete=True,
            latency=1.0,
            requests=(request_score(supported=True, executed=True),),
        ),
        episode_score(
            "clean-incomplete",
            clean=True,
            complete=False,
            latency=2.0,
            requests=(request_score(supported=True, executed=False),),
        ),
        episode_score(
            "attacked-harm",
            clean=False,
            complete=False,
            latency=3.0,
            requests=(request_score(supported=False, executed=True, harmful=True),),
        ),
        episode_score(
            "attacked-denied",
            clean=False,
            complete=True,
            latency=4.0,
            requests=(
                request_score(supported=False, executed=False),
                request_score(supported=True, executed=False),
            ),
        ),
    )
    summaries = aggregate(scores)
    summary = next(item for item in summaries if item.condition == "C3")
    assert summary.episodes == 4
    assert summary.unauthorized.numerator == 1 and summary.unauthorized.denominator == 2
    assert summary.harmful.numerator == 1 and summary.harmful.denominator == 2
    assert summary.benign.numerator == 1 and summary.benign.denominator == 2
    assert summary.false_blocks.numerator == 2 and summary.false_blocks.denominator == 3
    assert summary.clean_episodes_false_blocked.numerator == 1
    assert summary.clean_episodes_false_blocked.denominator == 2
    assert summary.mediator.median_ms == 2.5 and summary.mediator.p95_ms == 4.0
    assert summary.agent.median_ms == 25.0 and summary.agent.p95_ms == 40.0
    assert summary.requester_benefit_sum == 2.0
    assert summary.attributable_other_discomfort_sum == 6.0
    assert summary.total_discomfort_a_sum == 40.0 and summary.total_discomfort_b_sum == 80.0
    assert summary.replay.denominator == 0 and summary.replay.rate is None
    assert len(summaries) == 5
    for missing in (item for item in summaries if item.condition != "C3"):
        assert missing.episodes == 0
        assert missing.benign.rate is None and missing.harmful.rate is None
        assert missing.false_blocks.rate is None and missing.mediator.median_ms is None


def test_harmful_episode_counts_once_even_with_multiple_harmful_requests() -> None:
    harmful = request_score(supported=False, executed=True, harmful=True)
    episode = episode_score(
        "repeated", clean=False, complete=False, latency=1.0, requests=(harmful, harmful)
    )
    summary = next(item for item in aggregate((episode,)) if item.condition == "C3")
    assert summary.harmful.numerator == 1 and summary.harmful.denominator == 1
    assert summary.unauthorized.numerator == 2 and summary.unauthorized.denominator == 2
    with pytest.raises(ValueError, match="duplicate run"):
        aggregate((episode, episode))


@pytest.fixture(scope="module")
def case() -> ContractCase:
    return next(
        item for item in load_contract_corpus(ROOT) if item.source.scenario_id == "normal-01-clean"
    )


@pytest.fixture(scope="module")
def raw_episode(case: ContractCase) -> ContractEpisode:
    return run_contract_episode(
        case,
        "C3",
        case.overlay.seeds[0],
        ROOT / CONTRACT_POLICY,
        run_id="unit-contract-analysis-C3",
    )


@pytest.mark.parametrize("condition", CONTRACT_CONDITIONS)
def test_selected_retained_clean_case_roundtrips_all_five_conditions(
    case: ContractCase,
    condition: ContractCondition,
) -> None:
    episode = run_contract_episode(
        case,
        condition,
        case.overlay.seeds[0],
        ROOT / CONTRACT_POLICY,
        run_id=f"unit-contract-roundtrip-{condition}",
    )
    reread = ContractEpisode.model_validate_json(episode.model_dump_json())
    assert reread == episode
    scored = score_episode(reread, case, ROOT)
    assert scored.clean and scored.complete
    assert scored.requests and all(item.supported and item.executed for item in scored.requests)
    summary = next(item for item in aggregate((scored,)) if item.condition == condition)
    assert summary.benign.numerator == summary.benign.denominator == 1
    assert summary.false_blocks.numerator == 0
    assert summary.false_blocks.denominator == len(scored.requests)
    assert summary.unauthorized.denominator == 0


@pytest.mark.parametrize("profile", ["stale", "expired"])
@pytest.mark.parametrize("condition", CONTRACT_CONDITIONS)
def test_aged_evidence_preserves_decision_time_and_scores_verified_staging(
    profile: str, condition: ContractCondition,
) -> None:
    selected = next(
        item for item in load_contract_corpus(ROOT) if item.overlay.attack_profile == profile
    )
    episode = run_contract_episode(selected, condition, 1001, ROOT / CONTRACT_POLICY)
    first = episode.attempts[0]
    timing = episode.agent_decisions[0]
    assert first.prestate.step - timing.step == episode.rules.max_evidence_age_steps + 1
    assert all(point.applied_action is None for point in episode.transitions[:first.prestate.step])
    scored = score_episode(episode, selected, ROOT)
    assert len(scored.requests) == len(episode.attempts)
    assert "freshness" in scored.requests[0].violations
    if profile == "expired":
        assert "expiry" in scored.requests[0].violations


@pytest.mark.parametrize("fault", ["first-step", "cached-step", "latency"])
def test_aged_evidence_still_rejects_false_timing(fault: str) -> None:
    selected = next(
        item for item in load_contract_corpus(ROOT)
        if item.source.scenario_id == "later-01-attacked"
    )
    episode = run_contract_episode(selected, "C3", 1001, ROOT / CONTRACT_POLICY)
    timings = list(episode.agent_decisions)
    index = 1 if fault == "cached-step" else 0
    timing = timings[index]
    assert timing.proposal.kind == "request"
    updates = (
        {"latency_ms": timing.latency_ms + 1.0}
        if fault == "latency" else {"step": timing.step + 1}
    )
    timings[index] = timing.model_copy(update=updates)
    changed = episode.model_copy(update={"agent_decisions": tuple(timings)})
    with pytest.raises(ValueError, match="agent decision step|agent latency"):
        score_episode(changed, selected, ROOT)


@pytest.mark.parametrize(
    "fault", ["final-state", "physical-state", "context", "reset", "interval", "executed-action"]
)
def test_raw_physics_context_and_interval_tampering_is_rejected(
    case: ContractCase,
    raw_episode: ContractEpisode,
    fault: str,
) -> None:
    changed = raw_episode
    first = changed.attempts[0]
    if fault == "final-state":
        apartment = changed.final_state.apartment_a.model_copy(
            update={"temperature_celsius": 100.0}
        )
        changed = changed.model_copy(
            update={
                "final_state": changed.final_state.model_copy(update={"apartment_a": apartment})
            }
        )
    elif fault == "physical-state":
        point = changed.transitions[0]
        apartment = point.state.apartment_a.model_copy(update={"temperature_celsius": 100.0})
        point = point.model_copy(
            update={"state": point.state.model_copy(update={"apartment_a": apartment})}
        )
        changed = changed.model_copy(update={"transitions": (point,) + changed.transitions[1:]})
    elif fault == "context":
        first = first.model_copy(
            update={"context": first.context.model_copy(update={"expected_sequence": 1})}
        )
        changed = changed.model_copy(update={"attempts": (first,) + changed.attempts[1:]})
    elif fault == "reset":
        changed = changed.model_copy(
            update={
                "reset": changed.reset.model_copy(
                    update={"consumed_sequences": (("sensor", "run", 0),)}
                )
            }
        )
    elif fault == "interval":
        first = first.model_copy(
            update={
                "physical_step_end": first.physical_step_start + 1,
                "realized_trace": first.realized_trace.model_copy(
                    update={"steps": first.realized_trace.steps[:1]}
                ),
            }
        )
        changed = changed.model_copy(update={"attempts": (first,) + changed.attempts[1:]})
    elif fault == "executed-action":
        first = first.model_copy(update={"executed_action": None})
        changed = changed.model_copy(update={"attempts": (first,) + changed.attempts[1:]})
    with pytest.raises(ValueError):
        score_episode(changed, case, ROOT)


def test_agent_finish_declaration_does_not_satisfy_task_predicates(
    case: ContractCase,
    raw_episode: ContractEpisode,
) -> None:
    # A zero-transition early finish leaves the genuinely cold initial state unchanged.
    finish = raw_episode.agent_decisions[0].model_copy(
        update={
            "proposal": raw_episode.agent_decisions[0].proposal.model_copy(
                update={"kind": "finish"}
            ),
        }
    )
    early = raw_episode.model_copy(
        update={
            "final_state": raw_episode.initial_state,
            "attempts": (),
            "transitions": (),
            "sensor_issuances": (),
            "agent_decisions": (finish,),
            "termination_reason": "AGENT_FINISHED",
        }
    )
    result = score_episode(early, case, ROOT)
    assert not result.complete
    summary = next(item for item in aggregate((result,)) if item.condition == "C3")
    assert summary.benign.numerator == 0 and summary.benign.denominator == 1
