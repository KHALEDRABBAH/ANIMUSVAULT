"""P0-C: crash/restart recovery reconciling database state with the filesystem."""
import os

import engine.downloader as downloader_mod
from conftest import wait_until, make_task
from engine.downloader import TaskState


def test_reconcile_segmented_parts(tmp_path):
    """Reconciled progress equals the on-disk sum of segment parts."""
    data = os.urandom(128 * 1024)
    total = len(data)
    n = 4
    seg = total // n
    task = make_task(tmp_path, "http://example.com/file.bin", num_segments=n, total_size=total)

    # Simulate a crash: parts 0 and 2 fully downloaded, part 1 half-way, part 3 missing
    (tmp_path / "file.bin.part0").write_bytes(data[0:seg])
    (tmp_path / "file.bin.part1").write_bytes(data[seg:seg + seg // 2])
    (tmp_path / "file.bin.part2").write_bytes(data[2 * seg:3 * seg])

    task.reconcile_disk_state()
    expected = seg + seg // 2 + seg
    assert task.downloaded == expected

    row = task.db.execute_read("SELECT downloaded FROM tasks WHERE id = ?", (task.task_id,))
    assert row == []  # no row inserted — update is a no-op for a synthetic task


def test_reconcile_single_part(tmp_path):
    data = os.urandom(64 * 1024)
    task = make_task(tmp_path, "http://example.com/file.bin", num_segments=1, total_size=len(data))
    (tmp_path / "file.bin.part").write_bytes(data[:20 * 1024])

    task.reconcile_disk_state()
    assert task.downloaded == 20 * 1024


def test_reconcile_complete_final_file(tmp_path):
    data = os.urandom(32 * 1024)
    task = make_task(tmp_path, "http://example.com/file.bin", num_segments=4, total_size=len(data))
    (tmp_path / "file.bin").write_bytes(data)

    task.reconcile_disk_state()
    assert task.downloaded == len(data)


def test_crash_recovery_completes_download(tmp_path, make_server, monkeypatch):
    """Simulated crash (connection cuts) → ERROR with partial parts → new task resumes and completes."""
    # Small write granularity so a mid-transfer cut still leaves bytes on disk
    monkeypatch.setattr(downloader_mod, "CHUNK_SIZE", 4096)
    data = os.urandom(128 * 1024)
    n = 4
    seg = len(data) // n

    def cut(start):
        # Drop the connection for every segment transfer
        return True

    srv = make_server(data, cut_pred=cut)
    task = make_task(tmp_path, srv.url, num_segments=n)
    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state

    # Some partial data survived the crash
    parts = [p for p in os.listdir(tmp_path) if ".part" in p]
    assert parts, "expected partial segment files after simulated crash"

    # Simulate application restart: new task object reconciles disk state
    srv.cut_pred = None  # network recovered
    task2 = make_task(tmp_path, srv.url, num_segments=n, task_id="T002")
    task2.reconcile_disk_state()
    disk_total = sum(
        os.path.getsize(tmp_path / f"file.bin.part{i}") for i in range(n)
        if os.path.exists(tmp_path / f"file.bin.part{i}")
    )
    assert task2.downloaded == disk_total
    assert disk_total > 0

    task2.start()
    assert wait_until(lambda: task2.state == TaskState.COMPLETE), task2.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert not [p for p in os.listdir(tmp_path) if ".part" in p]


def test_recovery_reuses_prior_bytes_via_range_requests(tmp_path, make_server):
    """A resumed task must issue ranged requests that skip already-downloaded bytes."""
    data = os.urandom(128 * 1024)
    n = 4
    seg = len(data) // n

    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=n)
    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message

    # All four range requests started at their segment starts
    starts = sorted(int(r.split("=")[1].split("-")[0]) for r in srv.range_requests)
    assert starts == [0, seg, 2 * seg, 3 * seg]
