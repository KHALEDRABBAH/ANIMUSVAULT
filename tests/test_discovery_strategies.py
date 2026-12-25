"""Sections 5-6: strategy architecture + browser strategy behavior,
and section 9: authentication integration tests."""
import threading
from datetime import time as datetime_time  # noqa: F401

import pytest

from conftest import wait_until, make_server  # noqa: F401
from discovery.engine import DiscoveryEngine
from discovery.models import ResourceKind
from discovery.strategies import (
    PageContext, StaticHTMLStrategy, MediaDOMStrategy, MetadataStrategy,
)


# ----------------------------------------------------------------------
# Strategy isolation: one failing strategy must not kill the analysis
# ----------------------------------------------------------------------

class _BoomStrategy(StaticHTMLStrategy):
    name = "boom"
    def run(self, ctx):
        raise RuntimeError("strategy exploded")


def test_failing_strategy_is_isolated(base):
    import requests
    engine = DiscoveryEngine(session=requests.Session(),
                             url_validator=lambda u: True)
    engine._strategies.append(_BoomStrategy())
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    # other strategies still delivered their findings
    assert any("slides.pdf" in r.url for r in result.resources)


def test_page_context_image_budget():
    from bs4 import BeautifulSoup
    from discovery.models import DiscoveryResult

    soup = BeautifulSoup(
        "<img src='/a.png'><img src='/b.png'><img src='/c.png'>", "html.parser")
    result = DiscoveryResult()
    added = []
    ctx = PageContext(
        page_url="https://x.com/", soup=soup, result=result,
        is_allowed=lambda u: True, is_same_site=lambda a, b: True,
        add_resource=lambda url, **kw: added.append(url),
        image_budget=[2],  # only two images allowed
    )
    MediaDOMStrategy().run(ctx)
    assert len(added) == 2


# ----------------------------------------------------------------------
# Auth detection (section 9)
# ----------------------------------------------------------------------

class _AuthHandler:
    """Serves a page whose /files/ links answer 401 on HEAD (auth needed)."""
    from http.server import BaseHTTPRequestHandler

    PAGE = """<html><body>
    <a href="/files/protected.pdf">protected.pdf</a>
    </body></html>"""


def test_401_probe_marks_auth_required(base):
    import requests
    # our shared mock server has no 401 logic; emulate via validator-free
    # engine against a tiny inline server
    import http.server

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass
        def do_GET(self):
            body = b"<html><body><a href='/files/x.pdf'>x.pdf</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_HEAD(self):
            if self.path.startswith("/files/"):
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        engine = DiscoveryEngine(session=requests.Session(),
                                 url_validator=lambda u: True)
        result = engine.analyze(f"http://127.0.0.1:{srv.server_address[1]}/",
                                probe_sizes=True)
        res = [r for r in result.resources if r.url.endswith("x.pdf")]
        assert res and res[0].auth_required is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_login_form_detection_notes_auth():
    import requests
    from http.server import BaseHTTPRequestHandler
    import http.server

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass
        def do_GET(self):
            body = b"""<html><body>
            <form action='/login'><input type='text' name='u'>
            <input type='password' name='p'></form>
            <a href='/files/free.pdf'>free.pdf</a>
            </body></html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        engine = DiscoveryEngine(session=requests.Session(),
                                 url_validator=lambda u: True)
        result = engine.analyze(f"http://127.0.0.1:{srv.server_address[1]}/",
                                probe_sizes=False)
        assert any("sign-in form" in n for n in result.notes)
    finally:
        srv.shutdown()
        srv.server_close()


def test_browser_escalation_only_when_allowed(base):
    """Without allow_browser the browser strategy is never invoked."""
    import requests
    from unittest.mock import patch
    engine = DiscoveryEngine(session=requests.Session(),
                             url_validator=lambda u: True)
    with patch("discovery.browser_strategy.BrowserDiscoveryStrategy.discover") as m:
        m.return_value = ([], "", True)
        engine.analyze(f"{base}/page", probe_sizes=False)
        m.assert_not_called()


def test_cookies_passed_to_fetch():
    """Session cookies flow into engine requests (authenticated re-analysis)."""
    import requests
    seen = {}

    class _FakeResp:
        status_code = 200
        url = "https://x.com/page"
        headers = {"content-type": "text/html"}
        encoding = "utf-8"
        def iter_content(self, chunk_size):
            yield b"<html><body>hi</body></html>"
        def close(self): pass

    class _FakeSession:
        def get(self, url, **kw):
            seen["cookies"] = kw.get("cookies")
            return _FakeResp()
        def head(self, url, **kw):
            raise OSError("no head")

    engine = DiscoveryEngine(session=_FakeSession(),
                             url_validator=lambda u: True,
                             cookies={"session": "abc"})
    engine.analyze("https://x.com/page", probe_sizes=False)
    assert seen.get("cookies") == {"session": "abc"}
