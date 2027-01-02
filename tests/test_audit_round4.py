"""Round-4 audit regression tests: P0 security (XSS, SSRF), P1 engine/aria2 bugs,
P1.5 real runtime wiring (plugins, Debrid, N_m3u8DL, gallery-dl, curl_cffi, RSS, hash dedup),
and tabbed SettingsDialog verification.
"""
from __future__ import annotations

from types import SimpleNamespace

from bridge.rest_api import _MOBILE_HTML, create_remote_api_app
from discovery.browser_strategy import BrowserDiscoveryStrategy
from discovery.engine import DiscoveryEngine
from engine.database import DatabaseManager
from engine.download_manager import DownloadManager
from engine.downloader import DownloadTask, TaskState, _validate_url
from engine.feeds import FeedStore, FeedSubscription
from engine.link_resolver import LinkResolver
from engine.scheduler import Scheduler
from engine.site_handlers import MediafireHandler


def test_mobile_web_ui_has_no_innerhtml_xss():
    assert "innerHTML" not in _MOBILE_HTML
    assert "textContent" in _MOBILE_HTML
    assert "encodeURIComponent" in _MOBILE_HTML


def test_discovery_engine_fetch_blocks_ssrf_redirect(monkeypatch):
    monkeypatch.setattr("engine.downloader._ALLOW_PRIVATE_HOSTS", False)
    calls = []

    class FakeResp:
        def __init__(self, status_code, headers, url):
            self.status_code = status_code
            self.headers = headers
            self.url = url
            self.encoding = "utf-8"

        def iter_content(self, chunk_size=65536):
            yield b"<html>secret</html>"

        def close(self):
            pass

    class FakeSession:
        def get(self, url, **kwargs):
            calls.append((url, kwargs.get("allow_redirects")))
            assert kwargs.get("allow_redirects") is False
            if url.startswith("https://public.example"):
                return FakeResp(302, {"Location": "http://127.0.0.1:9910/api/tasks"}, url)
            raise AssertionError("SSRF target must never be requested")

    eng = DiscoveryEngine(session=FakeSession(), url_validator=_validate_url)
    html, _final, _mime = eng._fetch("https://public.example/page")
    assert html == ""
    assert len(calls) == 1 and calls[0][1] is False


def test_browser_discovery_blocks_unsafe_url_before_playwright(monkeypatch):
    monkeypatch.setattr("engine.downloader._ALLOW_PRIVATE_HOSTS", False)
    strat = BrowserDiscoveryStrategy(url_validator=_validate_url)
    resources, html, ok = strat.discover("http://127.0.0.1:9898/")
    assert resources == [] and html == "" and ok is False


def test_site_handler_blocks_ssrf_redirect_and_unsafe_href(monkeypatch):
    monkeypatch.setattr("engine.downloader._ALLOW_PRIVATE_HOSTS", False)

    class FakeResp:
        def __init__(self, status_code, text="", headers=None, url="https://mediafire.com/file/x"):
            self.status_code = status_code
            self.text = text
            self.headers = headers or {}
            self.url = url

        def close(self):
            pass

    class RedirectToLocalSession:
        def get(self, url, **kwargs):
            assert kwargs.get("allow_redirects") is False
            return FakeResp(302, headers={"Location": "http://127.0.0.1/admin"}, url=url)

    assert MediafireHandler().extract("https://mediafire.com/file/abc", RedirectToLocalSession()) is None

    class UnsafeHrefSession:
        def get(self, url, **kwargs):
            assert kwargs.get("allow_redirects") is False
            return FakeResp(200, text='<a id="downloadButton" href="http://127.0.0.1/evil.exe">DL</a>', url=url)

    assert MediafireHandler().extract("https://mediafire.com/file/abc", UnsafeHrefSession()) is None


def test_ytdlp_whisper_none_info_no_unbound_local_and_sponsorblock_ffmpeg_guard(tmp_path, monkeypatch):
    # 1. SponsorBlock requires FFmpeg when unavailable
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: None)
    task = DownloadTask(
        task_id="9001", url="https://video.example/v", save_dir=str(tmp_path),
        engine="yt-dlp", ytdlp_sponsorblock=True,
    )
    task._run_ytdlp()
    assert task.state == TaskState.ERROR
    assert "ffmpeg" in task.error_message.lower()

    # 2. Whisper enabled + extract_info returns None -> must NOT raise UnboundLocalError
    fake_ffmpeg = tmp_path / "ffmpeg.exe"
    fake_ffmpeg.write_bytes(b"")
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(fake_ffmpeg))

    class DummyYDL:
        def __init__(self, opts):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def extract_info(self, url, download=True):
            return None

    import yt_dlp
    monkeypatch.setattr(yt_dlp, "YoutubeDL", DummyYDL)
    task2 = DownloadTask(
        task_id="9002", url="https://video.example/v", save_dir=str(tmp_path),
        filename="missing.mp4", engine="yt-dlp", ytdlp_whisper_srt=True,
    )
    task2._run_ytdlp()
    assert "UnboundLocalError" not in task2.error_message
    task2.close_session()
    task2.close_session()  # idempotent


def test_content_hash_duplicate_recorded_in_metadata(tmp_path):
    existing = tmp_path / "original.bin"
    existing.write_bytes(b"exact-same-payload-bytes")
    new_file = tmp_path / "copy.bin"
    new_file.write_bytes(b"exact-same-payload-bytes")

    db = DatabaseManager()
    db.insert_task({
        "id": "9010", "url": "https://example.org/copy.bin",
        "resolved_url": "https://example.org/copy.bin",
        "filename": "copy.bin", "save_dir": str(tmp_path),
        "total_size": len(b"exact-same-payload-bytes"), "engine": "requests",
        "metadata": {},
    })
    task = DownloadTask(
        task_id="9010", url="https://example.org/copy.bin",
        save_dir=str(tmp_path), filename="copy.bin",
        total_size=len(b"exact-same-payload-bytes"),
    )
    task._complete()
    assert task.state == TaskState.COMPLETE
    rows = db.execute_read("SELECT metadata_json FROM tasks WHERE id = ?", ("9010",))
    assert "original.bin" in rows[0][0]


def test_link_resolver_wires_plugins_n_m3u8dl_gallery_debrid_and_curl_cffi(tmp_path, monkeypatch):
    # 1. Plugin wiring
    plugin_file = tmp_path / "p_custom.py"
    plugin_file.write_text(
        'PLUGIN_NAME = "unit-plugin"\n'
        'def match(url): return "plug.example" in url\n'
        'def resolve(url, headers=None): return {"direct_url": "https://cdn.example/out.zip", "filename": "out.zip"}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr("engine.plugins.default_plugins_dir", lambda: str(tmp_path))
    DatabaseManager().set_setting("allow_legacy_inprocess_plugins", True)
    resolver = LinkResolver()
    r_plug = resolver.resolve("https://plug.example/page/1")
    assert r_plug.direct_url == "https://cdn.example/out.zip" and r_plug.filename == "out.zip"

    # 2. N_m3u8DL-RE fast path
    monkeypatch.setattr("engine.n_m3u8dl.find_n_m3u8dl", lambda: str(tmp_path / "N_m3u8DL-RE.exe"))
    r_hls = resolver.resolve("https://cdn.example/live/master.m3u8")
    assert r_hls.engine == "n_m3u8dl"
    monkeypatch.setattr("engine.n_m3u8dl.find_n_m3u8dl", lambda: None)

    # 3. gallery-dl wiring
    monkeypatch.setattr(resolver, "_try_ytdlp", lambda _u: None)
    monkeypatch.setattr("engine.gallery.is_gallery_dl_available", lambda: True)
    r_gal = resolver.resolve("https://www.pinterest.com/pin/987654/")
    assert r_gal.engine == "gallery-dl"
    monkeypatch.setattr("engine.gallery.is_gallery_dl_available", lambda: False)

    # 4. Debrid wiring
    db = DatabaseManager()
    db.set_setting("debrid_provider", "real_debrid")
    monkeypatch.setattr("engine.debrid.load_debrid_token", lambda _p: "tok-12345678")
    from engine.debrid import DebridResult
    monkeypatch.setattr(
        "engine.debrid.DebridClient.unrestrict_link",
        lambda self, u: DebridResult("real_debrid", "https://rd.cdn.example/file.mkv", "file.mkv", 1024),
    )
    r_deb = resolver.resolve("https://hoster.example/abc")
    assert r_deb.direct_url == "https://rd.cdn.example/file.mkv" and r_deb.size == 1024

    # 5. curl_cffi 403 fallback wiring in _safe_request
    cffi_called = []

    class Fake403:
        status_code = 403
        headers = {}
        def close(self): pass

    class Fake200:
        status_code = 200
        headers = {"content-type": "application/zip"}
        url = "https://cf.example/file.zip"
        def close(self): pass

    class FakeCffi:
        def request(self, method, url, **kwargs):
            cffi_called.append((method, url, kwargs.get("allow_redirects")))
            return Fake200()

    monkeypatch.setattr(resolver._session, "request", lambda *a, **k: Fake403())
    monkeypatch.setattr("engine.link_resolver.is_curl_cffi_available", lambda: True)
    monkeypatch.setattr("engine.link_resolver.create_impersonated_session", lambda _imp="chrome": FakeCffi())
    resp = resolver._safe_request("HEAD", "https://cf.example/file.zip")
    assert resp.status_code == 200 and len(cffi_called) == 1 and cffi_called[0][2] is False


def test_scheduler_polls_rss_feeds_and_deduplicates(monkeypatch):
    mgr = DownloadManager()
    store = FeedStore(mgr.db)
    store.save([FeedSubscription(url="https://feeds.example.org/rss.xml", title_regex="1080p")])

    rss_xml = b"""<rss><channel>
      <item><title>Show S01E01 1080p</title><guid>s01e01</guid><link>https://dl.example.org/s01e01.mkv</link></item>
      <item><title>Show S01E02 480p</title><guid>s01e02</guid><link>https://dl.example.org/s01e02.mkv</link></item>
    </channel></rss>"""

    class FakeResp:
        status_code = 200
        headers = {}
        content = rss_xml
        def close(self): pass

    monkeypatch.setattr("requests.get", lambda *a, **k: FakeResp())
    started = []
    monkeypatch.setattr(mgr, "start_task", lambda tid: started.append(tid))

    sched = Scheduler(mgr)
    assert sched.poll_feeds_once() == 1
    assert len(started) == 1
    # Second poll must deduplicate and queue 0
    assert sched.poll_feeds_once() == 0


def test_tabbed_settings_dialog_and_rss_ui(qapp):
    from ui.dialogs.settings import SettingsDialog
    mgr = DownloadManager()
    dlg = SettingsDialog(mgr)
    assert dlg.tabs.count() == 4
    dlg.rss_url_edit.setText("https://example.org/feed.xml")
    dlg.rss_regex_edit.setText("Release")
    dlg._add_rss_feed()
    assert dlg.rss_list.count() == 1
    dlg.save()
    saved = FeedStore(mgr.db).load()
    assert len(saved) == 1 and saved[0].url == "https://example.org/feed.xml"
