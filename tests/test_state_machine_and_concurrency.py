"""Tests for TransferStateMachine and AdaptiveConcurrencyController."""
from __future__ import annotations

import pytest

from engine.state_machine import (
    InvalidStateTransitionError,
    TransferStateMachine,
    can_transition,
    validate_transition,
)
from engine.transfer_core import AdaptiveConcurrencyController, TaskState


def test_state_machine_valid_and_invalid_transitions():
    assert can_transition(TaskState.IDLE, TaskState.PREPARING)
    assert can_transition(TaskState.DOWNLOADING, TaskState.COMPLETE)
    assert can_transition(TaskState.DOWNLOADING, TaskState.DOWNLOADING)
    assert not can_transition(TaskState.COMPLETE, TaskState.DOWNLOADING)

    with pytest.raises(InvalidStateTransitionError):
        validate_transition(TaskState.COMPLETE, TaskState.DOWNLOADING)

    sm = TransferStateMachine(TaskState.IDLE)
    assert sm.transition(TaskState.PREPARING, strict=True) is True
    assert sm.transition(TaskState.DOWNLOADING, strict=True) is True
    assert sm.transition(TaskState.VERIFYING, strict=True) is True
    assert sm.transition(TaskState.COMPLETE, strict=True) is True
    assert sm.transition(TaskState.DOWNLOADING, strict=False) is False
    hist = sm.history()
    assert len(hist) == 5
    assert hist[-1]["valid"] is False


def test_adaptive_concurrency_scales_down_on_throttle_and_recovers():
    ctrl = AdaptiveConcurrencyController(min_segments=1, max_segments=8, initial_segments=4)
    assert ctrl.recommended_segments() == 4

    # HTTP 429 cuts segments in half immediately
    assert ctrl.record_throttle(429) == 2
    assert ctrl.recommended_backoff(1) > (1.5 ** 1)

    # Second consecutive error scales down to min_segments
    ctrl.record_error()
    assert ctrl.record_error() == 1

    # Sustained healthy throughput scales back up conservatively
    for _ in range(3):
        ctrl.record_success(1_000_000, 1.0)
    assert ctrl.recommended_segments() == 2

    snap = ctrl.snapshot()
    assert snap["throttle_events"] == 1
    assert snap["error_events"] == 2
    assert snap["best_throughput_bps"] >= 1_000_000
