"""P0-B: segment integrity, targeted retry, and preservation of successful parts."""
import os

from conftest import wait_until, make_task
from engine.downloader import TaskState


def _specs(task, n, total):
    seg = total // n
    return [(i, i * seg, (i + 1) * seg - 1 if i < n - 1 else total - 1) for i in range(n)]


def test_segmented_happy_path(tmp_path, make_server):
    data = os.urandom(128 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=4)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert len(srv.range_requests) == 4
    # No leftover part files
    assert not [p for p in os.listdir(tmp_path) if ".part" in p]


def test_segment_count_never_exceeds_file_size(tmp_path, make_server):
    """High-throughput profiles must not create empty ranges for tiny files."""
    data = b"x"
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=16)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert len(srv.range_requests) == 1


def test_segment_200_answer_rejected(tmp_path, make_server):
    """Every ranged segment request answered with 200 must fail safely."""
    data = os.urandom(64 * 1024)
    srv = make_server(data, force_200=True)
    task = make_task(tmp_path, srv.url, num_segments=4)

    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state
    assert not os.path.exists(tmp_path / "file.bin")
    assert "206" in task.error_message


def test_oversized_part_discarded_and_redownloaded(tmp_path, make_server):
    """A part larger than its expected size is corrupt and gets re-downloaded."""
    data = os.urandom(64 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=4)

    # Corrupt part0: bigger than its slice
    (tmp_path / "file.bin.part0").write_bytes(os.urandom(40 * 1024))

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data


def test_missing_segment_downloaded_only(tmp_path, make_server):
    """When parts 1..3 are already complete, only segment 0 is fetched."""
    data = os.urandom(128 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=4)

    specs = _specs(task, 4, len(data))
    for i, start, end in specs[1:]:
        (tmp_path / f"file.bin.part{i}").write_bytes(data[start:end + 1])

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    # Only ranges inside segment 0 were requested
    seg0_end = specs[0][2]
    for rng in srv.range_requests:
        start = int(rng.split("=")[1].split("-")[0])
        assert start <= seg0_end, f"unexpected request for {rng}"


def test_failed_segment_retries_then_succeeds(tmp_path, make_server):
    """A segment that fails twice with 500 recovers without touching others."""
    data = os.urandom(128 * 1024)
    task = make_task(tmp_path, "", num_segments=4)
    specs = _specs(task, 4, len(data))
    seg1_start, seg1_end = specs[1][1], specs[1][2]

    failures = {"count": 2}

    def fail_range(start):
        if seg1_start <= start <= seg1_end and failures["count"] > 0:
            failures["count"] -= 1
            return 500
        return None

    srv = make_server(data, fail_range=fail_range)
    task.url = srv.url

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert failures["count"] == 0


def test_successful_segments_preserved_on_permanent_failure(tmp_path, make_server):
    """One permanently failing segment must NOT delete the successful ones."""
    data = os.urandom(128 * 1024)
    task = make_task(tmp_path, "", num_segments=4)
    specs = _specs(task, 4, len(data))
    seg1_start, seg1_end = specs[1][1], specs[1][2]

    def fail_range(start):
        return 500 if seg1_start <= start <= seg1_end else None

    srv = make_server(data, fail_range=fail_range)
    task.url = srv.url

    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state

    # Successful segments still on disk with full expected sizes
    for i, start, end in specs:
        if i == 1:
            continue
        p = tmp_path / f"file.bin.part{i}"
        assert p.exists(), f"part{i} was deleted"
        assert p.stat().st_size == end - start + 1
    # No final file was assembled from incomplete data
    assert not os.path.exists(tmp_path / "file.bin")
    assert "preserved" in task.error_message


def test_resume_after_segment_failure_only_fetches_missing(tmp_path, make_server):
    """After a failure, a resumed run only requests the previously failed ranges."""
    data = os.urandom(128 * 1024)
    task = make_task(tmp_path, "", num_segments=4)
    specs = _specs(task, 4, len(data))
    seg1_start, seg1_end = specs[1][1], specs[1][2]

    def fail_range(start):
        return 500 if seg1_start <= start <= seg1_end else None

    srv = make_server(data, fail_range=fail_range)
    task.url = srv.url
    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state

    # "Restart": a new task object over the same disk state (as the manager does)
    srv.fail_range = None  # server recovers
    srv.range_requests.clear()
    task2 = make_task(tmp_path, srv.url, num_segments=4)
    task2.downloaded = task.downloaded
    task2.start()
    assert wait_until(lambda: task2.state == TaskState.COMPLETE), task2.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    # Only segment 1 ranges were fetched
    for rng in srv.range_requests:
        start = int(rng.split("=")[1].split("-")[0])
        assert seg1_start <= start <= seg1_end, f"unexpected request for {rng}"
