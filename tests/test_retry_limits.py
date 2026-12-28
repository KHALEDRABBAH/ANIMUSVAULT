from types import SimpleNamespace

import requests

from engine.downloader import TaskState


def test_retry_after_is_honored_for_temporary_server_errors(tmp_path, monkeypatch):
    from conftest import make_task

    monkeypatch.setattr("engine.downloader.BACKOFF_BASE", 0)
    task = make_task(tmp_path, "https://example.invalid/file.bin", num_segments=1,
                     max_retries=1)
    task._probe_server = lambda: True
    task._resolve_duplicate = lambda: "proceed"
    attempts = {"count": 0}

    def download_once():
        attempts["count"] += 1
        if attempts["count"] == 1:
            response = SimpleNamespace(status_code=503, headers={"Retry-After": "0"})
            raise requests.HTTPError("temporary", response=response)
        task.set_state(TaskState.COMPLETE)

    task._download_single = download_once
    task._run()

    assert attempts["count"] == 2
    assert task.state == TaskState.COMPLETE


def test_zero_retry_setting_fails_after_the_first_temporary_error(tmp_path):
    from conftest import make_task

    task = make_task(tmp_path, "https://example.invalid/file.bin", num_segments=1,
                     max_retries=0)
    task._probe_server = lambda: True
    task._resolve_duplicate = lambda: "proceed"

    def fail_once():
        response = SimpleNamespace(status_code=429, headers={})
        raise requests.HTTPError("rate limited", response=response)

    task._download_single = fail_once
    task._run()

    assert task.state == TaskState.ERROR
    assert "429" in task.error_message


def test_timeout_settings_are_clamped_to_safe_ranges(tmp_path):
    from conftest import make_task

    task = make_task(
        tmp_path, "https://example.invalid/file.bin", connect_timeout=0,
        read_timeout=999,
    )

    assert task.request_timeout == (2, 300)
