"""P0-E: checksum / integrity verification."""
import hashlib
import os

from conftest import wait_until, make_task
from engine.downloader import TaskState


def _sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_checksum_success_sha256(tmp_path, make_server):
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url, expected_checksum=_sha256_bytes(data), checksum_algo="sha256")

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert task.integrity_status == "verified"

    rec = task.db.get_integrity(task.task_id)
    assert rec["status"] == "verified"
    assert rec["algo"] == "sha256"


def test_checksum_mismatch_marks_verification_failed(tmp_path, make_server):
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    wrong = "0" * 64
    task = make_task(tmp_path, srv.url, expected_checksum=wrong, checksum_algo="sha256")

    task.start()
    assert wait_until(lambda: task.state == TaskState.VERIFY_FAILED), task.state
    # File exists but is flagged, never silently deleted
    assert (tmp_path / "file.bin").read_bytes() == data
    assert "checksum" in task.error_message.lower()

    rec = task.db.get_integrity(task.task_id)
    assert rec["status"] == "failed"


def test_no_expected_checksum_is_unverified(tmp_path, make_server):
    """Without a trustworthy expected value, no verification is claimed."""
    data = os.urandom(80 * 1024)
    srv = make_server(data)
    task = make_task(tmp_path, srv.url)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert task.integrity_status == "unverified"

    rec = task.db.get_integrity(task.task_id)
    assert rec["status"] == "unverified"
    assert rec["expected"] == ""


def test_checksum_md5_and_sha1(tmp_path, make_server):
    data = os.urandom(60 * 1024)
    srv = make_server(data)

    md5 = hashlib.md5(data).hexdigest()
    task = make_task(tmp_path, srv.url, expected_checksum=md5, checksum_algo="md5")
    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert task.integrity_status == "verified"

    # Re-download under a new name with SHA-1
    (tmp_path / "file.bin").unlink()
    srv2 = make_server(data)
    sha1 = hashlib.sha1(data).hexdigest()
    task2 = make_task(tmp_path, srv2.url, name="file2.bin",
                      expected_checksum=sha1, checksum_algo="sha1", task_id="T002")
    task2.start()
    assert wait_until(lambda: task2.state == TaskState.COMPLETE), task2.error_message
    assert task2.integrity_status == "verified"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
