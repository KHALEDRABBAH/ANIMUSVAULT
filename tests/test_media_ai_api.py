"""End-to-end tests for safe media ops via MCP, REST /api/v1/media/*, and CLI."""
from __future__ import annotations

import json
import subprocess
import threading

import pytest
from fastapi.testclient import TestClient

from bridge.cli import main as cli_main
from bridge.mcp_server import handle_rpc_request
from bridge.rest_api import create_remote_api_app
from engine.database import DatabaseManager
from engine.media_processor import find_ffmpeg, trim_media


class _StubManager:
    def __init__(self, db):
        self.db = db
        self.tasks = {}
        self._tasks_lock = threading.Lock()

    def get_active_count(self):
        return 0

    def get_total_speed(self):
        return 0.0


def _make_video(path: str, ffmpeg: str) -> None:
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=160x120:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            path,
        ],
        check=True,
        shell=False,
        timeout=30,
    )


def test_media_inplace_overwrite_blocked_and_surfaces_work(tmp_path, capsys):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not installed")
    src = str(tmp_path / "src.mp4")
    _make_video(src, ffmpeg)

    with pytest.raises(ValueError, match="in-place"):
        trim_media(src, src, 0.0, 1.0)

    # MCP media tools
    mcp_val = handle_rpc_request({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "validate_media", "arguments": {"file_path": src}},
    })
    assert mcp_val["result"]["structuredContent"]["valid"] is True

    out_mcp = str(tmp_path / "mcp_out.mp3")
    mcp_aud = handle_rpc_request({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "extract_audio", "arguments": {"input_path": src, "output_path": out_mcp}},
    })
    assert mcp_aud["result"]["structuredContent"]["ok"] is True

    # REST /api/v1/media/*
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "m.db"))
        app = create_remote_api_app(_StubManager(db), auth_token="secret-token-1234", db=db)
        client = TestClient(app)
        hdr = {"Authorization": "Bearer secret-token-1234"}
        assert client.post("/api/v1/media/validate", headers=hdr, json={"file_path": src}).json()["valid"] is True
        assert client.post("/api/v1/media/trim", headers=hdr, json={
            "input_path": src, "output_path": src, "start_sec": 0.0, "end_sec": 1.0,
        }).status_code == 400
        trim_dst = str(tmp_path / "rest_trim.mp4")
        assert client.post("/api/v1/media/trim", headers=hdr, json={
            "input_path": src, "output_path": trim_dst, "start_sec": 0.0, "end_sec": 1.0,
        }).status_code == 200
    finally:
        DatabaseManager.reset_instance()

    # CLI media validate
    capsys.readouterr()
    assert cli_main(["--json", "media", "validate", src]) == 0
    assert json.loads(capsys.readouterr().out)["valid"] is True
