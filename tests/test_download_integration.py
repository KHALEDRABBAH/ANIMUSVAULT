"""End-to-end checks for the requests download path against a local HTTP server."""

from __future__ import annotations

import time

from engine.downloader import DownloadManager, TaskState


def _wait_for_terminal(manager: DownloadManager, task_ids: list[str], timeout: float = 10.0) -> None:
    terminal = {TaskState.COMPLETE, TaskState.ERROR, TaskState.STOPPED, TaskState.VERIFY_FAILED}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if all(manager.tasks[task_id].state in terminal for task_id in task_ids):
            return
        time.sleep(0.01)
    states = {task_id: manager.tasks[task_id].state.name for task_id in task_ids}
    raise AssertionError(f"Downloads did not finish in {timeout}s: {states}")


def test_single_stream_http_download_writes_verified_file(tmp_path, make_server):
    payload = bytes(range(256)) * 64
    server = make_server(payload)
    manager = DownloadManager(save_dir=str(tmp_path))
    manager.segmented_enabled = False
    task_id = manager.add_task(server.url, filename="single.bin")

    manager.start_task(task_id)
    _wait_for_terminal(manager, [task_id])

    task = manager.tasks[task_id]
    assert task.state is TaskState.COMPLETE
    assert (tmp_path / "single.bin").read_bytes() == payload
    assert task.downloaded == len(payload)


def test_queue_runs_two_local_http_downloads_concurrently(tmp_path, make_server):
    payload = b"parallel-download-check" * 4096
    server = make_server(payload, response_delay=0.1)
    manager = DownloadManager(save_dir=str(tmp_path))
    manager.parallel = True
    manager.max_parallel = 2
    manager.segmented_enabled = False
    task_ids = [
        manager.add_task(server.url, filename="first.bin"),
        manager.add_task(server.url, filename="second.bin"),
    ]

    for task_id in task_ids:
        manager.start_task(task_id)
    _wait_for_terminal(manager, task_ids)

    assert all(manager.tasks[task_id].state is TaskState.COMPLETE for task_id in task_ids)
    assert (tmp_path / "first.bin").read_bytes() == payload
    assert (tmp_path / "second.bin").read_bytes() == payload
    assert server.max_active_gets >= 2


def test_server_without_range_support_falls_back_to_single_stream(tmp_path, make_server):
    payload = b"no-range-fallback" * 2048
    server = make_server(payload, no_ranges=True)
    manager = DownloadManager(save_dir=str(tmp_path))
    manager.segmented_enabled = True
    manager.num_segments = 8
    task_id = manager.add_task(server.url, filename="fallback.bin")

    manager.start_task(task_id)
    _wait_for_terminal(manager, [task_id])

    task = manager.tasks[task_id]
    assert task.state is TaskState.COMPLETE
    assert (tmp_path / "fallback.bin").read_bytes() == payload
    assert task._supports_range is False
    assert server.range_requests == []
