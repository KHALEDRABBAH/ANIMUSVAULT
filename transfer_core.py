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


__all__ = ["TaskState", "SegmentSpec", "BandwidthLimiter"]
