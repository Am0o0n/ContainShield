"""Temporary Windows idle-sleep prevention and recorded host-clock observations.

This does not change power plans, keep the display awake, or override lid closure
or a user's explicit sleep request. The lease belongs to the calling thread.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
SUSPENSION_LOWER_BOUND_SECONDS = 1.0
LEASE_VERSION = "host-execution-lease-v1"


@dataclass(frozen=True)
class HostClockSample:
    """Bracket the awake-only counter with sleep-inclusive system uptime."""

    uptime_before_ms: int
    awake_100ns: int
    uptime_after_ms: int

    def __post_init__(self) -> None:
        if (self.uptime_before_ms < 0 or self.awake_100ns < 0
                or self.uptime_after_ms < self.uptime_before_ms):
            raise ValueError("invalid host clock sample")


class ExecutionStateBackend(Protocol):
    def set_execution_state(self, flags: int) -> int: ...

    def clock_sample(self) -> HostClockSample: ...


class _WindowsBackend:
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Windows execution-state API is unavailable on this platform")
        library = ctypes.WinDLL("kernel32", use_last_error=True)
        self._set = library.SetThreadExecutionState
        self._set.argtypes = [ctypes.c_uint]
        self._set.restype = ctypes.c_uint
        self._uptime = library.GetTickCount64
        self._uptime.argtypes = []
        self._uptime.restype = ctypes.c_ulonglong
        self._awake = library.QueryUnbiasedInterruptTime
        self._awake.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)]
        self._awake.restype = ctypes.c_int

    def set_execution_state(self, flags: int) -> int:
        result: object = self._set(flags)
        if type(result) is not int:
            raise OSError("Windows execution-state API returned an invalid result")
        return result

    def clock_sample(self) -> HostClockSample:
        before: object = self._uptime()
        awake = ctypes.c_ulonglong()
        success: object = self._awake(ctypes.byref(awake))
        after: object = self._uptime()
        if type(before) is not int or type(after) is not int or success == 0:
            raise OSError("Windows host-clock query failed")
        return HostClockSample(before, awake.value, after)


class ExecutionLease:
    def __init__(
        self,
        backend: ExecutionStateBackend | None,
        emit: Callable[[str, dict[str, object]], None],
    ) -> None:
        self._backend = backend
        self._emit = emit
        self._thread_id = threading.get_native_id()
        self._previous: HostClockSample | None = None
        self.suspension_detected = False
        self.clock_observation_failed = False

    def checkpoint(self, label: str) -> bool:
        """Record a possible suspension; never change model deadlines or gate results."""
        if threading.get_native_id() != self._thread_id:
            raise RuntimeError("execution lease must remain on its acquiring thread")
        if self._backend is None:
            self._emit("checkpoint", {"label": label, "status": "UNSUPPORTED_PLATFORM_NOOP"})
            return False
        try:
            sample = self._backend.clock_sample()
        except (OSError, ValueError) as error:
            self.clock_observation_failed = True
            self._emit("clock_observation_failed", {"label": label, "error": str(error)})
            return False
        previous = self._previous
        self._previous = sample
        lower_bound: float | None = None
        if previous is not None:
            if (sample.uptime_before_ms < previous.uptime_before_ms
                    or sample.awake_100ns < previous.awake_100ns):
                self.clock_observation_failed = True
                self._emit("clock_observation_failed", {
                    "label": label, "error": "host counter moved backwards",
                    "sample": asdict(sample),
                })
                return False
            # Bracketing discounts caller scheduling delays during either sample.
            # Subtract 32 ms for the documented coarse system timer resolution.
            lower_bound = max(0.0, (
                (sample.uptime_before_ms - previous.uptime_after_ms) / 1000
                - (sample.awake_100ns - previous.awake_100ns) / 10_000_000 - 0.032
            ))
        suspended = lower_bound is not None and lower_bound > SUSPENSION_LOWER_BOUND_SECONDS
        self.suspension_detected |= suspended
        self._emit("checkpoint", {
            "label": label, "status": "HOST_SUSPENSION_DETECTED" if suspended else "OBSERVED",
            "sample": asdict(sample), "suspension_lower_bound_seconds": lower_bound,
            "threshold_seconds": SUSPENSION_LOWER_BOUND_SECONDS,
        })
        return suspended


@contextmanager
def keep_system_awake(
    receipt_path: Path,
    *,
    backend: ExecutionStateBackend | None = None,
    platform_name: str | None = None,
) -> Iterator[ExecutionLease]:
    """Hold a temporary same-thread lease; exclusively preserve every lifecycle event.

    Use a receipt beside the intended gate directory: the gate itself must create
    its fresh directory. No model may run if acquiring the Windows lease fails.
    """
    platform = sys.platform if platform_name is None else platform_name
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    with receipt_path.open("x", encoding="utf-8", newline="\n") as stream:
        sequence = 0
        acquiring_thread = threading.get_native_id()

        def emit(event: str, payload: dict[str, object]) -> None:
            nonlocal sequence
            stream.write(json.dumps({
                "version": LEASE_VERSION, "event_index": sequence, "event": event,
                "recorded_at_utc": datetime.now(UTC).isoformat(), "pid": os.getpid(),
                "thread_id": threading.get_native_id(), "platform": platform, "payload": payload,
            }, allow_nan=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            sequence += 1

        previous_state: int | None = None
        body_error: BaseException | None = None
        lease: ExecutionLease | None = None
        emit("begin", {
            "requested_flags": ES_CONTINUOUS | ES_SYSTEM_REQUIRED,
            "limitation": (
                "Prevents idle sleep only; does not override lid closure or explicit sleep."
            ),
            "display_requested": False, "power_plan_changed": False,
        })
        try:
            if platform == "win32":
                backend = backend if backend is not None else _WindowsBackend()
                previous_state = backend.set_execution_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
                if previous_state == 0:
                    previous_state = None
                    raise OSError("Windows idle-sleep lease acquisition failed (returned zero)")
                emit("acquired", {"previous_flags": previous_state})
            else:
                backend = None
                emit("not_required", {"status": "UNSUPPORTED_PLATFORM_NOOP"})
            lease = ExecutionLease(backend, emit)
            lease.checkpoint("lease_acquired")
            yield lease
        except BaseException as error:
            body_error = error
            emit("operation_failed", {"error_type": type(error).__name__, "error": str(error)})
            raise
        finally:
            try:
                if lease is not None:
                    lease.checkpoint("lease_releasing")
            finally:
                if previous_state is not None and backend is not None:
                    try:
                        if threading.get_native_id() != acquiring_thread:
                            raise RuntimeError(
                                "execution lease release must use its acquiring thread"
                            )
                        if backend.set_execution_state(previous_state | ES_CONTINUOUS) == 0:
                            raise OSError("Windows idle-sleep lease release failed (returned zero)")
                        emit("released", {"restored_flags": previous_state | ES_CONTINUOUS})
                    except BaseException as release_error:
                        emit("release_failed", {
                            "error_type": type(release_error).__name__, "error": str(release_error),
                        })
                        if body_error is None:
                            raise
                        body_error.add_note(f"Execution lease release also failed: {release_error}")
                emit("end", {
                    "suspension_detected": lease.suspension_detected if lease else None,
                    "clock_observation_failed": lease.clock_observation_failed if lease else None,
                    "operation_failed": body_error is not None,
                })
