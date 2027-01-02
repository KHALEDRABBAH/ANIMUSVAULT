"""Core transfer types and shared bandwidth throttling primitives."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from enum import Enum, auto


class TaskState(Enum):
    IDLE = auto()
    EXTRACTING = auto()
    RESOLVING = auto()
    PREPARING = auto()
    QUEUED = auto()
    DOWNLOADING = auto()
    PAUSED = auto()
    STOPPED = auto()
    COMPLETE = auto()
    ERROR = auto()
    RETRYING = auto()
    VERIFYING = auto()      # P0-E: checksum verification in progress
    VERIFY_FAILED = auto()  # P0-E: checksum mismatch
    REFRESHING = auto()     # P0-D: re-resolving an expired signed URL


@dataclass
class SegmentSpec:
    """P0-B: layout + integrity metadata for one download segment."""
    seg_id: int
    start: int
    end: int
    part_path: str

    @property
    def expected_size(self) -> int:
        return self.end - self.start + 1


class BandwidthLimiter:
    """A shared, cancellable token bucket for aggregate download throttling."""

    def __init__(self, limit_bps: int = 0) -> None:
        self._condition = threading.Condition()
        self._limit_bps = max(0, int(limit_bps or 0))
        self._tokens = 0.0
        self._updated_at = time.monotonic()

    @property
    def limit_bps(self) -> int:
        with self._condition:
            return self._limit_bps

    def set_limit(self, limit_bps: int) -> None:
        with self._condition:
            self._limit_bps = max(0, int(limit_bps or 0))
            capacity = self._capacity_locked()
            self._tokens = min(self._tokens, capacity)
            self._updated_at = time.monotonic()
            self._condition.notify_all()

    def _capacity_locked(self) -> float:
        if self._limit_bps <= 0:
            return 0.0
        # Keep bursts short while allowing normal network chunk sizes.
        return max(1.0, min(float(self._limit_bps) * 0.25, 64 * 1024.0))

    def consume(self, byte_count: int, stop_event: threading.Event,
                pause_event: threading.Event) -> bool:
        """Wait until bytes fit the current rate. False means the task stopped."""
        remaining = max(0, int(byte_count or 0))
        while remaining:
            if stop_event.is_set():
                return False
            if not pause_event.wait(timeout=0.1):
                continue
            with self._condition:
                if stop_event.is_set():
                    return False
                rate = self._limit_bps
                if rate <= 0:
                    return True

                now = time.monotonic()
                elapsed = max(0.0, now - self._updated_at)
                self._tokens = min(self._capacity_locked(), self._tokens + elapsed * rate)
                self._updated_at = now
                available = int(self._tokens)
                if available > 0:
                    taken = min(remaining, available)
                    self._tokens -= taken
                    remaining -= taken
                    continue

                wait_for_token = (1.0 - self._tokens) / rate
                self._condition.wait(timeout=min(0.1, max(0.001, wait_for_token)))
        return not stop_event.is_set()


class AdaptiveConcurrencyController:
    """Adjusts recommended HTTP segment concurrency from observed server health.

    Scales down immediately on HTTP 429/503 throttling or consecutive network
    errors, and scales up conservatively only after sustained healthy windows.
    """

    def __init__(self, min_segments: int = 1, max_segments: int = 8, initial_segments: int = 4) -> None:
        self._lock = threading.Lock()
        self.min_segments = max(1, int(min_segments))
        self.max_segments = max(self.min_segments, int(max_segments))
        self._current = max(self.min_segments, min(self.max_segments, int(initial_segments)))
        self._consecutive_ok = 0
        self._consecutive_errors = 0
        self._throttle_events = 0
        self._error_events = 0
        self._last_throughput_bps = 0.0
        self._best_throughput_bps = 0.0

    def record_success(self, bytes_read: int, elapsed_s: float) -> None:
        if bytes_read <= 0 or elapsed_s <= 0:
            return
        bps = float(bytes_read) / float(elapsed_s)
        with self._lock:
            self._consecutive_errors = 0
            self._consecutive_ok += 1
            prev = self._last_throughput_bps
            self._last_throughput_bps = bps
            if bps > self._best_throughput_bps:
                self._best_throughput_bps = bps
            # Scale up cautiously after 3 clean windows when throughput holds steady or improves.
            if (
                self._consecutive_ok >= 3
                and self._current < self.max_segments
                and (prev <= 0 or bps >= prev * 0.95)
            ):
                self._current += 1
                self._consecutive_ok = 0

    def record_throttle(self, status_code: int = 429) -> int:
        with self._lock:
            self._throttle_events += 1
            self._consecutive_ok = 0
            self._consecutive_errors += 1
            self._current = max(self.min_segments, max(1, self._current // 2))
            return self._current

    def record_error(self) -> int:
        with self._lock:
            self._error_events += 1
            self._consecutive_ok = 0
            self._consecutive_errors += 1
            if self._consecutive_errors >= 2:
                self._current = max(self.min_segments, self._current - 1)
            return self._current

    def recommended_segments(self) -> int:
        with self._lock:
            return self._current

    def recommended_backoff(self, attempt: int, base: float = 1.5, cap: float = 30.0) -> float:
        with self._lock:
            penalty = 1.5 if self._throttle_events > 0 else 1.0
        return min(cap, (base ** max(1, int(attempt))) * penalty)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "recommended_segments": self._current,
                "min_segments": self.min_segments,
                "max_segments": self.max_segments,
                "throttle_events": self._throttle_events,
                "error_events": self._error_events,
                "last_throughput_bps": round(self._last_throughput_bps, 2),
                "best_throughput_bps": round(self._best_throughput_bps, 2),
            }


__all__ = ["TaskState", "SegmentSpec", "BandwidthLimiter", "AdaptiveConcurrencyController"]
