"""Explicit Transfer State Machine with validated transitions and audit ring buffer."""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, FrozenSet, List

from engine.transfer_core import TaskState


class InvalidStateTransitionError(ValueError):
    """Raised when attempting an illegal transfer lifecycle transition."""


VALID_TRANSITIONS: Dict[TaskState, FrozenSet[TaskState]] = {
    TaskState.IDLE: frozenset({
        TaskState.QUEUED, TaskState.EXTRACTING, TaskState.RESOLVING,
        TaskState.PREPARING, TaskState.DOWNLOADING, TaskState.PAUSED,
        TaskState.STOPPED, TaskState.ERROR,
    }),
    TaskState.EXTRACTING: frozenset({
        TaskState.RESOLVING, TaskState.PREPARING, TaskState.QUEUED,
        TaskState.DOWNLOADING, TaskState.PAUSED, TaskState.STOPPED,
        TaskState.ERROR, TaskState.RETRYING, TaskState.REFRESHING,
    }),
    TaskState.RESOLVING: frozenset({
        TaskState.PREPARING, TaskState.QUEUED, TaskState.DOWNLOADING,
        TaskState.PAUSED, TaskState.STOPPED, TaskState.ERROR,
        TaskState.RETRYING, TaskState.REFRESHING,
    }),
    TaskState.PREPARING: frozenset({
        TaskState.EXTRACTING, TaskState.RESOLVING, TaskState.QUEUED,
        TaskState.DOWNLOADING, TaskState.PAUSED, TaskState.STOPPED,
        TaskState.ERROR, TaskState.RETRYING, TaskState.REFRESHING,
        TaskState.COMPLETE,
    }),
    TaskState.QUEUED: frozenset({
        TaskState.PREPARING, TaskState.EXTRACTING, TaskState.RESOLVING,
        TaskState.DOWNLOADING, TaskState.PAUSED, TaskState.STOPPED,
        TaskState.ERROR, TaskState.IDLE,
    }),
    TaskState.DOWNLOADING: frozenset({
        TaskState.PAUSED, TaskState.STOPPED, TaskState.COMPLETE,
        TaskState.ERROR, TaskState.RETRYING, TaskState.VERIFYING,
        TaskState.REFRESHING, TaskState.PREPARING,
    }),
    TaskState.PAUSED: frozenset({
        TaskState.QUEUED, TaskState.PREPARING, TaskState.DOWNLOADING,
        TaskState.RESOLVING, TaskState.EXTRACTING, TaskState.STOPPED,
        TaskState.ERROR, TaskState.RETRYING,
    }),
    TaskState.STOPPED: frozenset({
        TaskState.QUEUED, TaskState.PREPARING, TaskState.IDLE,
        TaskState.EXTRACTING, TaskState.RESOLVING, TaskState.ERROR,
    }),
    TaskState.COMPLETE: frozenset({
        TaskState.VERIFYING, TaskState.VERIFY_FAILED, TaskState.QUEUED,
        TaskState.PREPARING,
    }),
    TaskState.ERROR: frozenset({
        TaskState.QUEUED, TaskState.PREPARING, TaskState.RETRYING,
        TaskState.STOPPED, TaskState.IDLE, TaskState.REFRESHING,
        TaskState.EXTRACTING, TaskState.RESOLVING,
    }),
    TaskState.RETRYING: frozenset({
        TaskState.PREPARING, TaskState.RESOLVING, TaskState.EXTRACTING,
        TaskState.DOWNLOADING, TaskState.PAUSED, TaskState.STOPPED,
        TaskState.ERROR, TaskState.REFRESHING,
    }),
    TaskState.VERIFYING: frozenset({
        TaskState.COMPLETE, TaskState.VERIFY_FAILED, TaskState.ERROR,
        TaskState.STOPPED,
    }),
    TaskState.VERIFY_FAILED: frozenset({
        TaskState.QUEUED, TaskState.PREPARING, TaskState.RETRYING,
        TaskState.STOPPED, TaskState.ERROR, TaskState.VERIFYING,
    }),
    TaskState.REFRESHING: frozenset({
        TaskState.RESOLVING, TaskState.PREPARING, TaskState.DOWNLOADING,
        TaskState.RETRYING, TaskState.PAUSED, TaskState.STOPPED,
        TaskState.ERROR,
    }),
}


def can_transition(current: TaskState, target: TaskState) -> bool:
    """Return True if ``current -> target`` is valid (self-transitions always allowed)."""
    if current is target:
        return True
    allowed = VALID_TRANSITIONS.get(current, frozenset())
    return target in allowed


def validate_transition(current: TaskState, target: TaskState) -> None:
    """Raise ``InvalidStateTransitionError`` when ``current -> target`` is invalid."""
    if not can_transition(current, target):
        raise InvalidStateTransitionError(
            f"Illegal transfer transition: {current.name} -> {target.name}"
        )


@dataclass(frozen=True)
class StateTransitionRecord:
    from_state: str
    to_state: str
    timestamp: float
    valid: bool
    note: str = ""


class TransferStateMachine:
    """Thread-safe transfer state tracker with transition history diagnostics."""

    def __init__(self, initial: TaskState = TaskState.IDLE, max_history: int = 64) -> None:
        self._lock = threading.Lock()
        self._state = initial
        self._history: Deque[StateTransitionRecord] = deque(maxlen=max_history)

    @property
    def state(self) -> TaskState:
        with self._lock:
            return self._state

    def transition(self, target: TaskState, *, strict: bool = False, note: str = "") -> bool:
        """Apply transition to ``target``. Returns True if transition was declared valid."""
        with self._lock:
            valid = can_transition(self._state, target)
            if strict and not valid:
                raise InvalidStateTransitionError(
                    f"Illegal transfer transition: {self._state.name} -> {target.name}"
                )
            self._history.append(
                StateTransitionRecord(
                    from_state=self._state.name,
                    to_state=target.name,
                    timestamp=time.time(),
                    valid=valid,
                    note=note,
                )
            )
            self._state = target
            return valid

    def history(self) -> List[dict]:
        with self._lock:
            return [
                {
                    "from": r.from_state,
                    "to": r.to_state,
                    "timestamp": r.timestamp,
                    "valid": r.valid,
                    "note": r.note,
                }
                for r in self._history
            ]


__all__ = [
    "InvalidStateTransitionError",
    "VALID_TRANSITIONS",
    "can_transition",
    "validate_transition",
    "StateTransitionRecord",
    "TransferStateMachine",
]
