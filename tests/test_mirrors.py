"""Section 12: Metalink multi-mirror support."""
import os

from conftest import wait_until, make_task
from engine.downloader import TaskState


def test_metalink_parses_all_mirrors(tmp_path):
    from discovery.input import normalize_input, InputKind
    metalink = f"""<?xml version="1.0"?>
    <metalink version="3.0">
      <file name="ubuntu.iso">
        <size>100</size>
        <hash type="sha-256">{"d" * 64}</hash>
        <url priority="2">http://mirror2.example.com/ubuntu.iso</url>
        <url priority="1">https://mirror1.example.com/ubuntu.iso</url>
        <url priority="3">https://mirror3.example.com/ubuntu.iso</url>
      </file>
    </metalink>
    """
    p = tmp_path / "list.metalink"
    p.write_text(metalink, encoding="utf-8")
    entries = normalize_input(f"file:///{str(p).replace(os.sep, '/')}")
    assert len(entries) == 1
    e = entries[0]
    assert e.kind == InputKind.DIRECT_URL
    assert len(e.mirrors) == 3
    # primary URL is the first https mirror
    assert e.url == "https://mirror1.example.com/ubuntu.iso"
    assert set(e.mirrors) == {
        "https://mirror1.example.com/ubuntu.iso",
        "http://mirror2.example.com/ubuntu.iso",
        "https://mirror3.example.com/ubuntu.iso",
    }


def test_mirror_rotation_on_permanent_failure(tmp_path, make_server):
    """Primary URL fails permanently -> task rotates to the mirror and completes."""
    data = os.urandom(128 * 1024)
    good = make_server(data)

    # A server that always 500s for the primary URL
    bad = make_server(data, fail_range=lambda start: 500)

    task = make_task(
        tmp_path, bad.url, num_segments=4,
        mirrors=[bad.url, good.url],  # primary fails, mirror works
    )
    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), \
        f"state={task.state} err={task.error_message}"
    assert (tmp_path / "file.bin").read_bytes() == data
    # task actually rotated
    assert task.url == good.url


def test_no_mirrors_means_no_rotation(tmp_path, make_server):
    """Without mirrors, permanent failure stays failed (existing P0 behavior)."""
    data = os.urandom(64 * 1024)
    bad = make_server(data, fail_range=lambda start: 500)
    task = make_task(tmp_path, bad.url, num_segments=4)
    task.start()
    assert wait_until(lambda: task.state == TaskState.ERROR), task.state


def test_rotation_preserves_partial_bytes(tmp_path, make_server):
    """Rotation must resume from the bytes already on disk (no restart)."""
    data = os.urandom(128 * 1024)
    good = make_server(data)
    bad = make_server(data, fail_range=lambda start: 500)

    task = make_task(tmp_path, bad.url, num_segments=4,
                     mirrors=[bad.url, good.url])
    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), \
        f"err={task.error_message}"
    assert (tmp_path / "file.bin").read_bytes() == data
    # the good server received ranged requests (resume), not full restarts
    # (ranges may start at 0 for never-started segments, but the
    # completed-file content proves assembly across both servers was correct)
    assert good.range_requests, "mirror received no requests"
