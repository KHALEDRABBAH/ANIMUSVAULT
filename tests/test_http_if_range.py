"""Integration test for RFC 9110 ETag / If-Range resume validation using local HTTP server."""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import engine.downloader as dl_mod
from engine.database import DatabaseManager
from engine.downloader import DownloadTask
from engine.signals import DownloadSignals
from engine.transfer_core import SegmentSpec


def test_segment_sends_if_range_and_restarts_cleanly_on_200(tmp_path, monkeypatch):
    payload_v1 = b"A" * 100
    payload_v2 = b"B" * 100
    seen_if_range: list[str | None] = []
    phase = {"version": 2}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("ETag", '"v1"')
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(payload_v1)))
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()

        def do_GET(self):
            ifr = self.headers.get("If-Range")
            seen_if_range.append(ifr)
            rng = self.headers.get("Range", "")
            # First ranged request sees stale validator "v1" while server has "v2" -> RFC 9110 200 OK
            if phase["version"] == 2 and ifr == '"v1"':
                self.send_response(200)
                self.send_header("ETag", '"v2"')
                self.send_header("Content-Length", str(len(payload_v2)))
                self.end_headers()
                self.wfile.write(payload_v2)
                return
            if rng.startswith("bytes="):
                start_s, end_s = rng[6:].split("-", 1)
                start, end = int(start_s), int(end_s)
                chunk = payload_v2[start:end + 1]
                self.send_response(206)
                self.send_header("ETag", '"v2"')
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload_v2)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(payload_v2)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", True)
        DatabaseManager.reset_instance()
        db = DatabaseManager(str(tmp_path / "test.db"))
        save_dir = tmp_path / "dl"
        save_dir.mkdir()
        task = DownloadTask(
            "t_ifr",
            f"http://127.0.0.1:{port}/file.bin",
            str(save_dir),
            filename="file.bin",
            signals=DownloadSignals(),
            num_segments=1,
            max_retries=2,
        )
        task.total_size = len(payload_v2)
        assert task._probe_server() is True
        assert task._etag == '"v1"'

        part_path = str(save_dir / "file.bin.part0")
        # Simulate stale partial segment from v1
        with open(part_path, "wb") as fh:
            fh.write(payload_v1[:40])
        task._segment_progress[0] = 40
        spec = SegmentSpec(seg_id=0, start=0, end=len(payload_v2) - 1, part_path=part_path)

        err = task._download_segment(spec)
        assert err is None
        assert '"v1"' in seen_if_range
        with open(part_path, "rb") as fh:
            assert fh.read() == payload_v2
        task.close_session()
    finally:
        server.shutdown()
        server.server_close()
        DatabaseManager.reset_instance()
