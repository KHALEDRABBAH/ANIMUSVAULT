"""P0-A: strict 206 / Content-Range validation for single-stream downloads."""
import os

from conftest import wait_until, make_task
from engine.downloader import TaskState


def test_resume_206_single(tmp_path, make_server):
    """A valid 206 resume continues from the exact byte and produces a correct file."""
    data = os.urandom(200 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=1)

    part = tmp_path / "file.bin.part"
    part.write_bytes(data[:80 * 1024])  # pretend a previous run got this far

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert srv.range_requests == [f"bytes={80 * 1024}-"]  # open-ended resume range
    assert not os.path.exists(part)


def test_200_to_ranged_request_rejected(tmp_path, make_server):
    """A 200 answer to a ranged request must fail safely and preserve the partial."""
    data = os.urandom(100 * 1024)
    srv = make_server(data, force_200=True)
    task = make_task(tmp_path, srv.url, num_segments=1)

    part = tmp_path / "file.bin.part"
    original_partial = data[:40 * 1024]
    part.write_bytes(original_partial)

    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state
    # Partial data preserved untouched, no final file created
    assert part.read_bytes() == original_partial
    assert not os.path.exists(tmp_path / "file.bin")
    assert "206" in task.error_message


def test_invalid_content_range_rejected(tmp_path, make_server):
    """A 206 with a mismatching Content-Range must fail safely."""
    data = os.urandom(100 * 1024)
    srv = make_server(data, bad_content_range=True)
    task = make_task(tmp_path, srv.url, num_segments=1)

    part = tmp_path / "file.bin.part"
    original_partial = data[:40 * 1024]
    part.write_bytes(original_partial)

    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state
    assert part.read_bytes() == original_partial
    assert not os.path.exists(tmp_path / "file.bin")
    assert "Content-Range" in task.error_message


def test_single_happy_path(tmp_path, make_server):
    """Fresh single-stream download completes and verifies byte-for-byte."""
    data = os.urandom(150 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=1)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data


def test_existing_final_larger_than_expected_is_protected(tmp_path, make_server):
    """Defense-in-depth: _download_single never overwrites a larger existing final file."""
    data = os.urandom(50 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, num_segments=1, total_size=len(data))

    existing = tmp_path / "file.bin"
    existing.write_bytes(os.urandom(120 * 1024))
    before = existing.read_bytes()

    task._download_single()
    assert task.state == TaskState.ERROR
    assert existing.read_bytes() == before  # untouched
    assert "larger than the expected" in task.error_message
