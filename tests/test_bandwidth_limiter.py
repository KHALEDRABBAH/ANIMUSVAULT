import threading
import time

from engine.downloader import BandwidthLimiter, DownloadManager, TaskState


def test_bandwidth_limiter_is_shared_and_honors_the_aggregate_rate():
    limiter = BandwidthLimiter(256)
    stop = threading.Event()
    resume = threading.Event()
    resume.set()
    started = time.monotonic()

    outcomes = []
    workers = [
        threading.Thread(target=lambda: outcomes.append(limiter.consume(64, stop, resume)))
        for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=2)

    elapsed = time.monotonic() - started
    assert all(not worker.is_alive() for worker in workers)
    assert outcomes == [True, True]
    assert elapsed >= 0.35


def test_bandwidth_limiter_reacts_to_unlimited_mode_and_stop():
    limiter = BandwidthLimiter(1)
    stop = threading.Event()
    resume = threading.Event()
    resume.set()
    assert limiter.consume(1, stop, resume)

    stopped = threading.Event()
    stopped.set()
    assert not limiter.consume(100, stopped, resume)

    limiter.set_limit(0)
    started = time.monotonic()
    assert limiter.consume(100_000, stop, resume)
    assert time.monotonic() - started < 0.2


def test_global_limit_is_shared_between_request_and_aria2_tasks():
    manager = DownloadManager()
    request_id = manager.add_task("https://example.invalid/file.bin", engine="requests")
    aria2_id = manager.add_task("https://example.invalid/other.bin", engine="aria2")
    manager.tasks[request_id].state = TaskState.DOWNLOADING
    manager.tasks[aria2_id].state = TaskState.DOWNLOADING

    manager.set_global_speed_limit(800_000)

    assert manager._bandwidth_limiter.limit_bps == 400_000
    assert manager._aria2_speed_budget_bps == 400_000
    # A yt-dlp task shares the requests token bucket, so each download does not
    # receive a separate copy of the configured global limit.
    assert manager.tasks[request_id].speed_limit == 0


def test_active_download_reallocation_tracks_engine_mix():
    manager = DownloadManager()
    request_id = manager.add_task("https://example.invalid/file.bin", engine="requests")
    aria2_id = manager.add_task("https://example.invalid/other.bin", engine="aria2")
    manager.tasks[request_id].state = TaskState.DOWNLOADING
    manager.tasks[aria2_id].state = TaskState.COMPLETE

    manager.set_global_speed_limit(512_000)

    assert manager._bandwidth_limiter.limit_bps == 512_000
    assert manager._aria2_speed_budget_bps == 512_000
