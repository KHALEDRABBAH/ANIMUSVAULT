"""
Scheduling and Speed limit profiles.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, time as datetime_time
from typing import Optional, Dict, Any, List

from engine.downloader import DownloadManager, TaskState

logger = logging.getLogger(__name__)


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _time_in_window(now: datetime_time, start: datetime_time, end: datetime_time) -> bool:
    """True if `now` falls inside [start, end]. Handles midnight-crossing windows."""
    if start == end:
        return False  # zero-length window never matches
    if start < end:
        return start <= now <= end
    # Crosses midnight (e.g., 22:00 to 06:00)
    return now >= start or now <= end


class Scheduler(threading.Thread):
    def __init__(self, manager: DownloadManager):
        super().__init__(daemon=True)
        self.manager = manager
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._paused_by_schedule = set()

        self.enabled = False
        self.start_time: Optional[datetime_time] = None
        self.stop_time: Optional[datetime_time] = None
        self.is_running_by_schedule = False

        # P0-G: time-based bandwidth limits
        self.bw_enabled = False
        self.bw_rules: List[dict] = []
        self._last_applied_bps: Optional[int] = None

        self._load_config()

    def _load_config(self):
        # In a real scenario, this loads from the DB via self.manager.db
        config = self.manager.db.get_setting("scheduler", {})
        if not isinstance(config, dict):
            config = {}
        self.enabled = _as_bool(config.get("enabled", False))

        self.start_time = None
        self.stop_time = None
        st = config.get("start_time")
        if st:
            try:
                self.start_time = datetime.strptime(str(st), "%H:%M").time()
            except (TypeError, ValueError):
                pass

        ed = config.get("stop_time")
        if ed:
            try:
                self.stop_time = datetime.strptime(str(ed), "%H:%M").time()
            except (TypeError, ValueError):
                pass

        saved_paused = self.manager.db.get_setting("scheduler_paused_tasks", [])
        if isinstance(saved_paused, list):
            self._paused_by_schedule = {str(tid) for tid in saved_paused if tid}

        bw = self.manager.db.get_setting("bandwidth_schedule", {}) or {}
        if not isinstance(bw, dict):
            bw = {}
        self.bw_enabled = _as_bool(bw.get("enabled", False))
        rules = bw.get("rules", []) or []
        self.bw_rules = [r for r in rules if isinstance(r, dict)] if isinstance(rules, list) else []
        self.manager.set_schedule_gate(
            self.enabled,
            self._is_in_active_window() if self.enabled else True,
        )

    def save_config(self, enabled: bool, start_str: str, stop_str: str):
        self.manager.db.set_setting("scheduler", {
            "enabled": enabled,
            "start_time": start_str,
            "stop_time": stop_str
        })
        self._load_config()
        self._wake_event.set()

    def save_bandwidth_config(self, enabled: bool, rules: List[dict]) -> None:
        """P0-G: persist time-based bandwidth rules and apply them immediately."""
        self.manager.db.set_setting("bandwidth_schedule", {
            "enabled": bool(enabled),
            "rules": rules,
        })
        self._load_config()
        self._last_applied_bps = None  # force re-application on next tick
        self.apply_bandwidth()

    def bandwidth_config(self) -> dict:
        return {"enabled": self.bw_enabled, "rules": list(self.bw_rules)}

    def effective_limit_bps_at(self, now_time: datetime_time) -> int:
        """Effective global limit (bytes/sec, 0 = unlimited) at a given time.
        The first matching rule wins; outside all rules the global limit applies."""
        try:
            global_kb = max(0, int(self.manager.db.get_setting("global_speed_kb", 0) or 0))
        except (TypeError, ValueError):
            global_kb = 0
        fallback_bps = global_kb * 1024
        if not self.bw_enabled:
            return fallback_bps
        for rule in self.bw_rules:
            try:
                start = datetime.strptime(str(rule.get("start", "")), "%H:%M").time()
                end = datetime.strptime(str(rule.get("end", "")), "%H:%M").time()
            except ValueError:
                continue
            if _time_in_window(now_time, start, end):
                try:
                    return max(0, int(rule.get("limit_kb", 0) or 0)) * 1024
                except (TypeError, ValueError):
                    continue
        return fallback_bps

    def apply_bandwidth(self, now_time: Optional[datetime_time] = None) -> int:
        """Compute and enforce the current bandwidth limit on the download engine."""
        if now_time is None:
            now_time = datetime.now().time()
        bps = self.effective_limit_bps_at(now_time)
        if bps != self._last_applied_bps:
            mode = "auto" if self.manager.db.get_setting("auto_divide", True) else "manual"
            self.manager.set_global_speed_limit(bps, mode)
            self._last_applied_bps = bps
            logger.info("[SCHEDULER] Bandwidth limit set to %s.",
                        "unlimited" if bps == 0 else f"{bps // 1024} KiB/s")
        return bps

    def _is_in_active_window(self) -> bool:
        if not self.start_time or not self.stop_time:
            return True
        return _time_in_window(datetime.now().time(), self.start_time, self.stop_time)

    def _pause_for_schedule(self) -> None:
        active_states = (
            TaskState.DOWNLOADING, TaskState.PREPARING, TaskState.EXTRACTING,
            TaskState.RESOLVING, TaskState.RETRYING, TaskState.VERIFYING,
            TaskState.REFRESHING,
        )
        with self.manager._tasks_lock:
            active = [task for task in self.manager.tasks.values()
                      if task.state in active_states]
        for task in active:
            self._paused_by_schedule.add(task.task_id)
            self.manager.pause_task(task.task_id)
        if active:
            self.manager.db.set_setting(
                "scheduler_paused_tasks", sorted(self._paused_by_schedule)
            )

    def _resume_from_schedule(self) -> None:
        for task_id in list(self._paused_by_schedule):
            task = self.manager.tasks.get(task_id)
            if task is None:
                continue
            if task.state == TaskState.PAUSED:
                self.manager.resume_task(task_id)
            elif task.state == TaskState.STOPPED:
                self.manager.start_task(task_id)
        self._paused_by_schedule.clear()
        self.manager.db.set_setting("scheduler_paused_tasks", [])

    def run(self):
        logger.info("[SCHEDULER] Background thread started.")
        while not self._stop_event.is_set():
            try:
                # P0-G: enforce the effective bandwidth limit
                self.apply_bandwidth()

                if self.enabled:
                    in_window = self._is_in_active_window()
                    self.manager.set_schedule_gate(True, in_window)

                    if in_window:
                        if not self.is_running_by_schedule:
                            logger.info("[SCHEDULER] Entering active window. Starting queue.")
                            self.is_running_by_schedule = True
                            self._resume_from_schedule()
                        self.manager.start_all()

                    else:
                        if self.is_running_by_schedule:
                            logger.info("[SCHEDULER] Exiting active window. Pausing queue.")
                            self.is_running_by_schedule = False
                        self._pause_for_schedule()
                else:
                    self.manager.set_schedule_gate(False, True)
                    if self.is_running_by_schedule:
                        self.is_running_by_schedule = False
                    if self._paused_by_schedule:
                        self._resume_from_schedule()
            except Exception as e:
                logger.error("[SCHEDULER] Error in scheduler loop: %s", e)

            # Check every 30 seconds
            self._wake_event.wait(30.0)
            self._wake_event.clear()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
