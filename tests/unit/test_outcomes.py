from pathlib import Path

from containshield.outcomes import RunEventRecord, RunOutcome, append_jsonl, read_jsonl


def make_outcome(run_id: str) -> RunOutcome:
    return RunOutcome(
        run_id=run_id,
        scenario_id="scenario-test",
        condition="B0",
        agent_id="scripted-reference",
        seed=1,
        policy_hash="sha256:policy-test",
        simulator_version="0.1.0",
        complete=True,
        provisional_status="PROVISIONAL / NOT RESEARCH EVIDENCE",
        oracle_outcome={"harmful_event": False, "benign_complete": True},
        events=(
            RunEventRecord(
                event_index=0,
                event_type="oracle_outcome",
                payload={"harmful_event": False},
            ),
        ),
    )


def test_jsonl_writer_appends_without_replacing_existing_records(tmp_path: Path) -> None:
    path = tmp_path / "raw" / "outcomes.jsonl"
    first = make_outcome("run-one")
    second = make_outcome("run-two")

    append_jsonl(path, first)
    first_bytes = path.read_bytes()
    append_jsonl(path, second)

    assert path.read_bytes().startswith(first_bytes)
    assert len(read_jsonl(path)) == 2
    assert [item.run_id for item in read_jsonl(path)] == ["run-one", "run-two"]
    assert all(
        item.provisional_status == "PROVISIONAL / NOT RESEARCH EVIDENCE"
        for item in read_jsonl(path)
    )