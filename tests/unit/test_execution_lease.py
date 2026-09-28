"""Mocked execution-state APIs; tests never change actual host power requirements."""

import json
from pathlib import Path

import pytest

from containshield.execution_lease import (
    ES_CONTINUOUS,
    ES_SYSTEM_REQUIRED,
    HostClockSample,
    keep_system_awake,
)


class FakeBackend:
    def __init__(self, returns=(ES_CONTINUOUS, ES_CONTINUOUS | ES_SYSTEM_REQUIRED), samples=()):
        self.flags = []
        self.returns = iter(returns)
        self.samples = iter(samples)

    def set_execution_state(self, flags):
        self.flags.append(flags)
        return next(self.returns)

    def clock_sample(self):
        sample = next(self.samples, HostClockSample(1000, 10_000_000, 1000))
        if isinstance(sample, OSError):
            raise sample
        return sample


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_lease_requests_only_system_idle_prevention_and_restores_prior_flags(tmp_path: Path):
    backend = FakeBackend(returns=(ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS))
    receipt = tmp_path / "host-runtime.jsonl"
    with keep_system_awake(receipt, backend=backend, platform_name="win32") as lease:
        assert backend.flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]
        assert lease.checkpoint("within_gate") is False
    assert backend.flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED] * 2
    recorded = rows(receipt)
    assert [row["event"] for row in recorded] == [
        "begin",
        "acquired",
        "checkpoint",
        "checkpoint",
        "checkpoint",
        "released",
        "end",
    ]
    assert all(row["pid"] > 0 and row["recorded_at_utc"] for row in recorded)
    assert len({row["thread_id"] for row in recorded}) == 1
    assert all(not (flags & 0x02 or flags & 0x40) for flags in backend.flags)
    assert recorded[0]["payload"]["display_requested"] is False
    assert recorded[0]["payload"]["power_plan_changed"] is False


def test_original_exception_is_preserved_and_lease_releases_in_finally(tmp_path: Path):
    backend = FakeBackend()
    receipt = tmp_path / "body-error.jsonl"
    with pytest.raises(ValueError, match="simulated gate failure"):
        with keep_system_awake(receipt, backend=backend, platform_name="win32"):
            raise ValueError("simulated gate failure")
    assert backend.flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]
    recorded = rows(receipt)
    assert "operation_failed" in [row["event"] for row in recorded]
    assert recorded[-2]["event"] == "released"
    assert recorded[-1]["payload"]["operation_failed"] is True


def test_zero_acquire_fails_before_entering_body_and_preserves_receipt(tmp_path: Path):
    backend = FakeBackend(returns=(0,))
    receipt = tmp_path / "acquire-error.jsonl"
    reached_body = False
    with pytest.raises(OSError, match="acquisition failed"):
        with keep_system_awake(receipt, backend=backend, platform_name="win32"):
            reached_body = True
    assert reached_body is False
    assert backend.flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]
    assert [row["event"] for row in rows(receipt)] == ["begin", "operation_failed", "end"]


def test_release_failure_is_recorded_and_surfaced(tmp_path: Path):
    backend = FakeBackend(returns=(ES_CONTINUOUS, 0))
    receipt = tmp_path / "release-error.jsonl"
    with pytest.raises(OSError, match="release failed"):
        with keep_system_awake(receipt, backend=backend, platform_name="win32"):
            pass
    assert rows(receipt)[-1]["event"] == "release_failed"


def test_release_failure_preserves_original_body_exception_and_records_both(tmp_path: Path):
    backend = FakeBackend(returns=(ES_CONTINUOUS, 0))
    receipt = tmp_path / "body-and-release-error.jsonl"
    with pytest.raises(ValueError, match="original gate failure") as raised:
        with keep_system_awake(receipt, backend=backend, platform_name="win32"):
            raise ValueError("original gate failure")
    assert any("release also failed" in note for note in raised.value.__notes__)
    recorded = rows(receipt)
    assert [row["event"] for row in recorded][-3:] == [
        "checkpoint",
        "release_failed",
        "end",
    ]
    assert recorded[-1]["payload"]["operation_failed"] is True
    assert backend.flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]


def test_non_windows_platform_is_explicit_noop_without_native_calls(tmp_path: Path):
    backend = FakeBackend(returns=())
    receipt = tmp_path / "linux.jsonl"
    with keep_system_awake(receipt, backend=backend, platform_name="linux") as lease:
        assert lease.checkpoint("gate") is False
    assert backend.flags == []
    assert "not_required" in [row["event"] for row in rows(receipt)]
    assert all(row["platform"] == "linux" for row in rows(receipt))


def test_existing_receipt_is_never_overwritten_or_used_to_acquire(tmp_path: Path):
    backend = FakeBackend()
    receipt = tmp_path / "existing.jsonl"
    receipt.write_bytes(b"historical evidence\n")
    with pytest.raises(FileExistsError):
        with keep_system_awake(receipt, backend=backend, platform_name="win32"):
            pytest.fail("body must not execute")
    assert receipt.read_bytes() == b"historical evidence\n" and backend.flags == []


def test_standby_clock_gap_is_recorded_without_aborting_or_changing_deadlines(tmp_path: Path):
    backend = FakeBackend(
        samples=(
            HostClockSample(1000, 10_000_000, 1000),
            HostClockSample(3_602_000, 20_000_000, 3_602_000),
            HostClockSample(3_603_000, 30_000_000, 3_603_000),
        )
    )
    receipt = tmp_path / "standby.jsonl"
    with keep_system_awake(receipt, backend=backend, platform_name="win32") as lease:
        assert lease.checkpoint("after_episode") is True
        assert lease.suspension_detected is True
    detected = [
        row for row in rows(receipt) if row["payload"].get("status") == "HOST_SUSPENSION_DETECTED"
    ]
    assert len(detected) == 1
    assert detected[0]["payload"]["suspension_lower_bound_seconds"] == pytest.approx(3599.968)
    assert rows(receipt)[-1]["payload"]["suspension_detected"] is True


def test_sampling_delay_is_discounted_and_clock_failure_is_explicit(tmp_path: Path):
    backend = FakeBackend(
        samples=(
            HostClockSample(1000, 20_000_000, 3000),
            HostClockSample(4000, 50_000_000, 6000),
            OSError("clock source unavailable"),
        )
    )
    receipt = tmp_path / "clock-error.jsonl"
    with keep_system_awake(receipt, backend=backend, platform_name="win32") as lease:
        assert lease.checkpoint("slow_sample") is False
    recorded = rows(receipt)
    assert recorded[-1]["payload"]["clock_observation_failed"] is True
    assert recorded[-1]["payload"]["suspension_detected"] is False
    assert backend.flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]
