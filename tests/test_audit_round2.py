"""Regression tests for audit round 2 security & stability fixes:
  - DPAPI archive password store & corrupt store backup
  - Zip-Bomb protection in archive_extractor
  - SSRF redirect blocking in LinkResolver._safe_request
  - Unique collision-free SharePoint /:v:/ filenames
  - Scheduler _paused_by_schedule persistence across restarts
  - Circular import broken (utils.sanitize_filename)
  - New Arabic translations present
"""
from __future__ import annotations

import os
import zipfile

import pytest

import engine.archive_extractor as archive_extractor
from authentication.credentials import (
    CredentialStore,
    load_archive_passwords,
    save_archive_passwords,
)
from engine.link_resolver import LinkResolver
from engine.scheduler import Scheduler
from engine.sharepoint import _unique_sharepoint_filename
from ui.translations import TRANSLATIONS
from engine.utils import sanitize_filename


def test_corrupt_credential_store_is_backed_up_before_overwrite(tmp_path):
    store_file = tmp_path / "credentials.bin"
    store_file.write_bytes(b"corrupted-not-dpapi-data")

    store = CredentialStore(path=str(store_file))
    assert store._corrupt_on_load is True

    if os.name == "nt":
        assert store.save("example.com", "alice", "secret123") is True
        backups = [p for p in tmp_path.iterdir() if ".corrupt." in p.name]
        assert len(backups) == 1
        assert backups[0].read_bytes() == b"corrupted-not-dpapi-data"


@pytest.mark.skipif(os.name != "nt", reason="Requires Windows DPAPI")
def test_archive_passwords_roundtrip_via_dpapi(tmp_path):
    store = CredentialStore(path=str(tmp_path / "creds.bin"))
    assert save_archive_passwords("pass1, pass2", store=store) is True
    assert load_archive_passwords(store=store) == "pass1, pass2"
    raw = (tmp_path / "creds.bin").read_bytes()
    assert b"pass1" not in raw and b"pass2" not in raw
    assert save_archive_passwords("", store=store) is True
    assert load_archive_passwords(store=store) == ""


def test_zip_bomb_file_count_and_budget_blocked(tmp_path, monkeypatch):
    zpath = tmp_path / "many.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        for i in range(5):
            zf.writestr(f"f{i}.txt", "hello")

    monkeypatch.setattr(archive_extractor, "MAX_ARCHIVE_FILES", 3)
    out = archive_extractor.extract_archive(str(zpath))
    assert not out.ok
    assert "too many entries" in out.message.lower()

    monkeypatch.setattr(archive_extractor, "MAX_ARCHIVE_FILES", 100)
    monkeypatch.setattr(archive_extractor, "MAX_EXTRACTED_BYTES", 10)
    out2 = archive_extractor.extract_archive(str(zpath))
    assert not out2.ok
    assert "zip bomb" in out2.message.lower() or "maximum safe" in out2.message.lower()


def test_link_resolver_safe_request_blocks_ssrf_redirect(monkeypatch):
    class FakeResp:
        def __init__(self, code, location=""):
            self.status_code = code
            self.headers = {"Location": location} if location else {}
            self.url = "https://public.example.com/start"

        def close(self):
            pass

    resolver = LinkResolver()
    monkeypatch.setattr(
        resolver._session, "request",
        lambda method, url, **kw: FakeResp(302, "http://169.254.169.254/latest/meta-data/"),
    )
    # Temporarily disable private escape hatch so SSRF check enforces real policy
    monkeypatch.setenv("DOWNLOADER_ALLOW_PRIVATE", "0")
    monkeypatch.setattr("engine.downloader._ALLOW_PRIVATE_HOSTS", False, raising=False)
    with pytest.raises(ValueError, match="Blocked unsafe"):
        resolver._safe_request("GET", "https://example.com/start")


def test_unique_sharepoint_filename_avoids_collisions():
    u1 = "https://contoso.sharepoint.com/:v:/s/team/AAA"
    u2 = "https://contoso.sharepoint.com/:v:/s/team/BBB"
    n1 = _unique_sharepoint_filename(u1)
    n2 = _unique_sharepoint_filename(u2)
    assert n1 != n2
    assert n1.endswith(".mp4") and n2.endswith(".mp4")
    assert _unique_sharepoint_filename(u1, "Week 1 Lecture - SharePoint") == "Week 1 Lecture.mp4"


def test_scheduler_persists_paused_by_schedule(tmp_path):
    from engine.downloader import DownloadManager, TaskState
    mgr = DownloadManager(save_dir=str(tmp_path))
    tid = mgr.add_task("https://example.com/a.zip", filename="a.zip")
    mgr.tasks[tid].state = TaskState.DOWNLOADING

    sched = Scheduler(mgr)
    sched._pause_for_schedule()
    assert tid in sched._paused_by_schedule

    # New scheduler instance reloads the persisted paused task IDs
    sched2 = Scheduler(mgr)
    assert tid in sched2._paused_by_schedule

    sched2._resume_from_schedule()
    assert len(sched2._paused_by_schedule) == 0
    assert mgr.db.get_setting("scheduler_paused_tasks", []) == []


def test_sanitize_filename_and_arabic_keys():
    assert sanitize_filename("../evil/CON.txt") == "_CON.txt"
    assert sanitize_filename("file*name?.mp4") == "file_name_.mp4"
    # On Windows, os.path.basename strips drive-like prefixes like "a:" safely
    assert ":" not in sanitize_filename("a:b*c?.mp4")
    ar = TRANSLATIONS["Arabic"]
    for key in ("Trim video", "Convert audio (optional)", "Archive passwords:", "Update yt-dlp Now"):
        assert key in ar and any("\u0600" <= ch <= "\u06FF" for ch in ar[key])
