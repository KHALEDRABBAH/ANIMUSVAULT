"""
Test configuration: isolated databases, private-host allowance for local mock
servers, a configurable local HTTP server, and threading helpers.

Core tests never touch real third-party websites.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import re
from datetime import time as datetime_time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

import pytest

# Must be set before importing downloader (read at import time)
os.environ["DOWNLOADER_ALLOW_PRIVATE"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Legacy ad-hoc scripts that predate the pytest suite. They hit real
# websites, launch browsers, or build the GUI at import time, so they must
# NOT be collected. They remain runnable manually: python tests\<name>.py
collect_ignore = [
    "test_aria2.py",        # downloads a real magnet via aria2
    "test_chrome.py",       # launches real Chrome via Playwright
    "test_datanodes.py",    # scrapes datanodes.to (real site)
    "test_engine.py",       # downloads from thinkbroadband.com (real site)
    "test_font.py",         # QApplication font experiment
    "test_handler.py",      # scrapes datanodes.to (real site)
    "test_init.py",         # module-level GUI construction script
    "test_rpc.py",          # probes a running aria2 daemon
    "test_rpc2.py",         # probes a running aria2 daemon
    "test_ts.py",           # turnstile experiment (real site)
    "test_ts_persistent.py",# turnstile experiment (real site)
    "test_xfs.py",          # cloudscraper experiment (real site)
]

import engine.database as database_mod# noqa: E402
import engine.downloader as downloader_mod# noqa: E402


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Every test gets a fresh SQLite database in a temp directory."""
    db_path = tmp_path / "test.db"
    monkeypatch.setattr(database_mod, "_DEFAULT_DB_PATH", str(db_path))
    database_mod.DatabaseManager.reset_instance()
    # The manager singleton must not survive with a reference to the closed DB
    downloader_mod.DownloadManager._instance = None
    yield
    downloader_mod.DownloadManager._instance = None
    database_mod.DatabaseManager.reset_instance()


@pytest.fixture(autouse=True)
def fast_backoff(monkeypatch):
    """Make retry backoffs deterministic and fast."""
    monkeypatch.setattr(downloader_mod, "BACKOFF_BASE", 1)
    monkeypatch.setattr(downloader_mod.random, "uniform", lambda a, b: 0.0)


@pytest.fixture(scope="session")
def qapp():
    # QApplication (not QCoreApplication): dialog/widget tests need a real
    # GUI application instance, rendered offscreen.
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


class _MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self._serve(head_only=True)

    def do_GET(self):
        self._serve(head_only=False)

    def _serve(self, head_only):
        srv = self.server
        parts = urlsplit(self.path)
        query = parse_qs(parts.query)
        token = query.get("token", [None])[0]

        if not head_only and srv.tokens_valid is not None and token not in srv.tokens_valid:
            body = b"Request has expired"
            srv.expired_hits += 1
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if head_only:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(srv.data)))
            if not srv.no_ranges:
                self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            return

        srv.get_requests += 1

        rng = self.headers.get("Range")
        if rng:
            srv.range_requests.append(rng)

        if srv.always_403:
            body = b"Forbidden"
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        start, end = 0, len(srv.data) - 1
        partial = False
        if rng:
            m = re.match(r"bytes=(\d+)-(\d*)", rng)
            if m:
                start = int(m.group(1))
                if m.group(2):
                    end = int(m.group(2))
                if not srv.force_200:
                    partial = True

        if partial and srv.fail_range and srv.fail_range(start) is not None:
            status = srv.fail_range(start)
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if partial:
            if start > len(srv.data) - 1:
                self.send_response(416)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = srv.data[start:end + 1]
            self.send_response(206)
            cr_start = (start - 1) if srv.bad_content_range else start
            self.send_header("Content-Range", f"bytes {cr_start}-{end}/{len(srv.data)}")
        else:
            body = srv.data
            self.send_response(200)

        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        if not srv.no_ranges:
            self.send_header("Accept-Ranges", "bytes")
        self.end_headers()

        if not head_only:
            with srv._active_lock:
                srv._active_gets += 1
                srv.max_active_gets = max(srv.max_active_gets, srv._active_gets)
            try:
                if srv.response_delay:
                    time.sleep(srv.response_delay)
                if srv.cut_pred and srv.cut_pred(start):
                    # Simulate a dropped connection mid-transfer: force an immediate
                    # TCP reset so the client sees EOF without waiting for a read timeout
                    import socket as _socket
                    self.wfile.write(body[:len(body) // 2])
                    self.wfile.flush()
                    try:
                        self.connection.shutdown(_socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.connection.close()
                    return

                self.wfile.write(body)
            finally:
                with srv._active_lock:
                    srv._active_gets -= 1


class MockServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, data: bytes, **behaviors):
        super().__init__(("127.0.0.1", 0), _MockHandler)
        self.data = data
        self.get_requests = 0
        self._active_lock = threading.Lock()
        self._active_gets = 0
        self.max_active_gets = 0
        self.range_requests = []
        self.expired_hits = 0
        self.force_200 = behaviors.get("force_200", False)
        self.no_ranges = behaviors.get("no_ranges", False)
        self.response_delay = behaviors.get("response_delay", 0)
        self.bad_content_range = behaviors.get("bad_content_range", False)
        self.fail_range = behaviors.get("fail_range")        # callable(start) -> status or None
        self.cut_pred = behaviors.get("cut_pred")            # callable(start) -> bool
        self.always_403 = behaviors.get("always_403", False)
        self.tokens_valid = behaviors.get("tokens_valid", None)  # None = no enforcement

    @property
    def url(self) -> str:
        host, port = self.server_address[:2]
        return f"http://{host}:{port}/file.bin"


@pytest.fixture
def make_server():
    servers = []

    def _factory(data: bytes, **behaviors) -> MockServer:
        srv = MockServer(data, **behaviors)
        servers.append(srv)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        return srv

    yield _factory
    for srv in servers:
        srv.shutdown()
        srv.server_close()


# ----------------------------------------------------------------------
# Shared HTML discovery-page server (single source of truth for the
# discovery tests; mirrors test_discovery_engine's original fixture)
# ----------------------------------------------------------------------

DISCOVERY_PAGE = """<html><head><title>Course Page</title>
<meta property="og:title" content="Course">
<meta property="og:video" content="/media/lecture01.mp4">
<meta property="og:video:type" content="video/mp4">
<script type="application/ld+json">
{"@type": "VideoObject", "name": "Lecture 02",
 "contentUrl": "https://cdn.example.net/lectures/lecture02.mp4",
 "encodingFormat": "video/mp4", "contentSize": "980 MB"}
</script>
</head><body>
<a href="/files/slides.pdf">Slides.pdf</a>
<a href="/files/notes.pdf">notes.pdf</a>
<a href="/files/assets.zip">assets.zip</a>
<a href="/files/metadata.json">metadata.json</a>
<a href="https://external.example.org/tool.exe" download>tool.exe</a>
<a href="https://external.example.org/ignored.exe">unrelated external link</a>
<a href="/about">About the course</a>
<video src="/media/lecture03.mp4" poster="/media/poster.jpg"></video>
<video><source src="/media/lecture04.webm" type="video/webm"></video>
<img src="/images/cover.jpg" alt="Cover">
<img src="/images/tiny.png">
<iframe src="https://embed.example.net/player"></iframe>
</body></html>"""


class _PageHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _serve(self, head_only):
        if self.path == "/page":
            body = DISCOVERY_PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
        elif self.path.startswith(("/files/", "/media/", "/images/")):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", "12345")
            self.end_headers()
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_GET(self):
        self._serve(False)

    def do_HEAD(self):
        self._serve(True)


@pytest.fixture(scope="module")
def page_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _PageHandler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def base(page_server):
    return f"http://127.0.0.1:{page_server.server_address[1]}"


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def wait_until(cond, timeout=20.0, interval=0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(interval)
    return False


def make_task(tmp_path, url, name="file.bin", num_segments=8, total_size=0, **kwargs):
    """Build a DownloadTask bound to an isolated DB without starting it."""
    from engine.downloader import DownloadTask
    from engine.signals import DownloadSignals

    return DownloadTask(
        task_id=kwargs.pop("task_id", "T001"),
        url=url,
        save_dir=str(tmp_path),
        filename=name,
        total_size=total_size,
        signals=DownloadSignals(),
        num_segments=num_segments,
        **kwargs,
    )
