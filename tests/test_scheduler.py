"""P0-G: time-based bandwidth scheduling (transitions, midnight crossing, fallback)."""
from datetime import time as datetime_time

from conftest import wait_until  # noqa: F401
from engine.downloader import DownloadManager
from engine.scheduler import Scheduler, _time_in_window


def _make_manager(tmp_path):
    return DownloadManager(save_dir=str(tmp_path))


def test_time_in_window_basics():
    assert _time_in_window(datetime_time(12, 0), datetime_time(8, 0), datetime_time(18, 0))
    assert not _time_in_window(datetime_time(20, 0), datetime_time(8, 0), datetime_time(18, 0))
    # Midnight crossing
    assert _time_in_window(datetime_time(23, 30), datetime_time(22, 0), datetime_time(6, 0))
    assert _time_in_window(datetime_time(2, 0), datetime_time(22, 0), datetime_time(6, 0))
    assert not _time_in_window(datetime_time(12, 0), datetime_time(22, 0), datetime_time(6, 0))
    # Zero-length window never matches
    assert not _time_in_window(datetime_time(0, 0), datetime_time(9, 0), datetime_time(9, 0))


def test_schedule_window_applies_limit(tmp_path):
    mgr = _make_manager(tmp_path)
    sched = Scheduler(mgr)  # not started — we drive it manually
    sched.save_bandwidth_config(True, [
        {"start": "18:00", "end": "23:59", "limit_kb": 500},
    ])

    bps = sched.apply_bandwidth(datetime_time(20, 0))
    assert bps == 500 * 1024
    assert mgr.global_speed_limit == 500 * 1024  # engine actually enforces it


def test_outside_window_falls_back_to_global(tmp_path):
    mgr = _make_manager(tmp_path)
    mgr.db.set_setting("global_speed_kb", 200)
    sched = Scheduler(mgr)
    sched.save_bandwidth_config(True, [
        {"start": "18:00", "end": "23:00", "limit_kb": 500},
    ])

    bps = sched.apply_bandwidth(datetime_time(10, 0))
    assert bps == 200 * 1024
    assert mgr.global_speed_limit == 200 * 1024


def test_midnight_crossing_rule(tmp_path):
    mgr = _make_manager(tmp_path)
    sched = Scheduler(mgr)
    sched.save_bandwidth_config(True, [
        {"start": "22:00", "end": "06:00", "limit_kb": 0},  # unlimited at night
    ])

    assert sched.apply_bandwidth(datetime_time(23, 30)) == 0
    assert mgr.global_speed_limit == 0
    assert sched.apply_bandwidth(datetime_time(3, 0)) == 0
    # Daytime: falls back to global (unset → 0/unlimited)
    assert sched.apply_bandwidth(datetime_time(12, 0)) == 0


def test_disabled_schedule_uses_global(tmp_path):
    mgr = _make_manager(tmp_path)
    mgr.db.set_setting("global_speed_kb", 128)
    sched = Scheduler(mgr)
    sched.save_bandwidth_config(False, [{"start": "00:00", "end": "23:59", "limit_kb": 999}])

    assert sched.apply_bandwidth(datetime_time(12, 0)) == 128 * 1024


def test_transition_updates_running_manager(tmp_path):
    """Crossing a schedule boundary actually changes the runtime limit."""
    mgr = _make_manager(tmp_path)
    mgr.db.set_setting("global_speed_kb", 100)
    sched = Scheduler(mgr)
    sched.save_bandwidth_config(True, [
        {"start": "09:00", "end": "17:00", "limit_kb": 300},
    ])

    # Inside the window
    sched.apply_bandwidth(datetime_time(12, 0))
    assert mgr.global_speed_limit == 300 * 1024
    # Outside the window (transition)
    sched.apply_bandwidth(datetime_time(18, 0))
    assert mgr.global_speed_limit == 100 * 1024
    # And back inside
    sched.apply_bandwidth(datetime_time(9, 30))
    assert mgr.global_speed_limit == 300 * 1024


def test_first_matching_rule_wins(tmp_path):
    mgr = _make_manager(tmp_path)
    sched = Scheduler(mgr)
    sched.save_bandwidth_config(True, [
        {"start": "00:00", "end": "12:00", "limit_kb": 100},
        {"start": "06:00", "end": "23:59", "limit_kb": 900},
    ])
    assert sched.apply_bandwidth(datetime_time(7, 0)) == 100 * 1024


def test_invalid_rule_entries_are_skipped(tmp_path):
    mgr = _make_manager(tmp_path)
    mgr.db.set_setting("global_speed_kb", 64)
    sched = Scheduler(mgr)
    sched.save_bandwidth_config(True, [
        {"start": "bad-time", "end": "also bad", "limit_kb": 999},
        {"start": "10:00", "end": "11:00", "limit_kb": 250},
    ])
    assert sched.apply_bandwidth(datetime_time(10, 30)) == 250 * 1024
    assert sched.apply_bandwidth(datetime_time(15, 0)) == 64 * 1024
