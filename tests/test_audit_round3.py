"""Regression tests for round-3 audit fixes:
  - _validate_url blocks IPv4-mapped IPv6 loopback (::ffff:127.0.0.1), 0.0.0.0, multicast
  - Aria2Engine._find_free_local_port falls back when preferred port is occupied
  - SettingsDialog unifies legacy shutdown_on_complete into post_action_combo
  - DownloadTask.cookie_scope_host accepts sovereign SharePoint clouds (.us/.de/.cn)
  - GoogleDriveHandler blocks SSRF redirects
"""
from __future__ import annotations

import socket

import engine.downloader as dl_mod
from engine.aria2_engine import _find_free_local_port
from engine.site_handlers import GoogleDriveHandler
from ui.ui_components import SettingsDialog


def test_validate_url_blocks_ipv4_mapped_and_unspecified(monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    assert dl_mod._validate_url("http://0.0.0.0/secret") is False
    assert dl_mod._validate_url("http://[::ffff:127.0.0.1]/admin") is False
    assert dl_mod._validate_url("http://[::]/admin") is False
    assert dl_mod._validate_url("http://224.0.0.1/stream") is False


def test_aria2_find_free_local_port_avoids_conflict():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        busy_port = blocker.getsockname()[1]
        picked = _find_free_local_port(busy_port)
        assert picked != busy_port
        assert picked > 0


def test_settings_dialog_migrates_legacy_shutdown_flag(qapp):
    mgr = dl_mod.DownloadManager()
    mgr.db.set_setting("post_queue_action", "none")
    mgr.db.set_setting("shutdown_on_complete", True)

    dlg = SettingsDialog(mgr)
    assert dlg.shutdown_cb is None
    assert dlg.post_action_combo.currentData() == "shutdown"

    dlg.post_action_combo.setCurrentIndex(dlg.post_action_combo.findData("sleep"))
    dlg.save()
    assert mgr.db.get_setting("post_queue_action") == "sleep"
    assert mgr.db.get_setting("shutdown_on_complete") is False


def test_sovereign_sharepoint_cookie_scope_host(tmp_path):
    for host in ("tenant.sharepoint.com", "tenant.sharepoint.us", "tenant.sharepoint.de", "tenant.sharepoint.cn"):
        task = dl_mod.DownloadTask(
            task_id="SP01", url=f"https://{host}/file.mp4",
            save_dir=str(tmp_path), cookie_scope_host=host,
        )
        assert task.cookie_scope_host == host

    bad = dl_mod.DownloadTask(
        task_id="SP02", url="https://sharepoint.com/file.mp4",
        save_dir=str(tmp_path), cookie_scope_host="sharepoint.com",
    )
    assert bad.cookie_scope_host == ""


def test_google_drive_handler_blocks_ssrf_redirect(monkeypatch):
    class FakeResp:
        def __init__(self, status_code, location=""):
            self.status_code = status_code
            self.headers = {"Location": location} if location else {}
            self.url = "https://drive.usercontent.google.com/download"

        def close(self):
            pass

    class FakeSession:
        def get(self, *args, **kwargs):
            return FakeResp(302, "http://127.0.0.1:8080/internal")

    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    result = GoogleDriveHandler().extract(
        "https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view",
        FakeSession(),
    )
    assert result is None


def test_download_task_http_request_safe_blocks_ssrf_redirect(tmp_path, monkeypatch):
    import pytest

    class FakeResp:
        def __init__(self, code, location=""):
            self.status_code = code
            self.headers = {"Location": location} if location else {}

        def close(self):
            pass

    task = dl_mod.DownloadTask(
        task_id="SSRF1", url="https://example.com/file.bin", save_dir=str(tmp_path)
    )
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    monkeypatch.setattr(
        task._session, "get",
        lambda url, **kw: FakeResp(302, "http://[::ffff:127.0.0.1]:9898/"),
    )
    with pytest.raises(ValueError, match="Blocked unsafe"):
        task._http_request_safe("GET", "https://example.com/file.bin", stream=True)

