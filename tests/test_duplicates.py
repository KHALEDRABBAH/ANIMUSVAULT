"""P0-F: duplicate detection and existing-file protection."""
import os

from conftest import wait_until, make_task
from engine.downloader import TaskState, DownloadManager


def test_collision_auto_renames_by_default(tmp_path, make_server):
    """Without a GUI hook the default is a collision-safe rename — never overwrite."""
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url)  # no duplicate_query → default "rename"

    existing = tmp_path / "file.bin"
    existing_content = os.urandom(30 * 1024)
    existing.write_bytes(existing_content)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message

    # Original file untouched; new download went to "file (1).bin"
    assert existing.read_bytes() == existing_content
    assert (tmp_path / "file (1).bin").read_bytes() == data
    assert task.filename == "file (1).bin"


def test_different_size_auto_renames_without_prompt(tmp_path, make_server):
    """Mismatched sizes are treated as distinct files and auto-renamed without prompting."""
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    called = []
    task = make_task(tmp_path, srv.url, duplicate_query=lambda fp, size, t: (called.append(fp) or ("cancel", None)))

    existing = tmp_path / "file.bin"
    existing_content = os.urandom(30 * 1024)
    existing.write_bytes(existing_content)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert not called
    assert existing.read_bytes() == existing_content
    assert (tmp_path / "file (1).bin").read_bytes() == data
    assert task.filename == "file (1).bin"


def test_use_existing_skips_download(tmp_path, make_server):
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, duplicate_query=lambda fp, size, t: ("use_existing", None))

    existing = tmp_path / "file.bin"
    existing_content = os.urandom(len(data))
    existing.write_bytes(existing_content)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.state
    assert srv.get_requests == 0  # nothing was downloaded
    assert existing.read_bytes() == existing_content
    assert task.total_size == len(existing_content)


def test_cancel_stops_without_downloading(tmp_path, make_server):
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, duplicate_query=lambda fp, size, t: ("cancel", None))

    existing = tmp_path / "file.bin"
    existing_content = os.urandom(len(data))
    existing.write_bytes(existing_content)

    task.start()
    assert wait_until(lambda: task.state == TaskState.STOPPED), task.state
    assert srv.get_requests == 0
    assert existing.read_bytes() == existing_content
    assert not os.path.exists(tmp_path / "file (1).bin")


def test_download_anyway_keeps_old_file_as_stale(tmp_path, make_server):
    """Explicit user-authorized overwrite still preserves the old file as .stale."""
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, duplicate_query=lambda fp, size, t: ("download_anyway", None))

    existing = tmp_path / "file.bin"
    existing_content = os.urandom(len(data))
    existing.write_bytes(existing_content)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
    assert (tmp_path / "file.bin.stale").read_bytes() == existing_content


def test_custom_name_via_hook(tmp_path, make_server):
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url,
                     duplicate_query=lambda fp, size, t: ("rename", "my-report.bin"))

    (tmp_path / "file.bin").write_bytes(os.urandom(len(data)))

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "my-report.bin").read_bytes() == data
    assert task.filename == "my-report.bin"


def test_manager_checksum_roundtrip(tmp_path):
    """Manager set/clear checksum persists via task metadata."""
    import engine.database as database_mod
    db = database_mod.DatabaseManager()
    db.insert_task({"id": "0001", "url": "http://x/y", "resolved_url": "http://x/y",
                    "filename": "y", "save_dir": str(tmp_path), "engine": "requests"})

    mgr = DownloadManager(save_dir=str(tmp_path))
    tid = mgr.add_task("http://x/y", save_dir=str(tmp_path))
    valid = "a" * 64
    assert mgr.set_task_checksum(tid, valid, "sha256")
    assert mgr.tasks[tid].expected_checksum == valid
    assert mgr.set_task_checksum(tid, None, "sha256")
    assert mgr.tasks[tid].expected_checksum is None
    # Invalid hash rejected
    assert not mgr.set_task_checksum(tid, "not-hex", "sha256")
    assert not mgr.set_task_checksum(tid, "a" * 64, "sha1")  # wrong length for sha1
