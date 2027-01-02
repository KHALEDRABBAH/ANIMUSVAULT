"""End-to-end IPC tests: real ExtensionBridge + stdio MCP subprocess + CLI."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time

import websockets

import engine.downloader as dl_mod
from bridge.bridge_protocol import client_handshake
from bridge.cli import main as cli_main
from bridge.extension_bridge import ExtensionBridge
from engine.transfer_core import TaskState


class _LiveTask:
    def __init__(self, tid: str, url: str, engine: str = "requests"):
        self.task_id = tid
        self.original_url = url
        self.url = url
        self.filename = "payload.bin"
        self.state = TaskState.QUEUED
        self.downloaded = 10
        self.total_size = 100
        self.speed = 50.0
        self.engine = engine


class _LiveManager:
    def __init__(self):
        self.tasks = {}
        self._tasks_lock = threading.Lock()
        self._seq = 0

    def get_active_count(self):
        return sum(1 for t in self.tasks.values() if t.state is TaskState.DOWNLOADING)

    def get_total_speed(self):
        return sum(t.speed for t in self.tasks.values() if t.state is TaskState.DOWNLOADING)

    def add_task(self, url, filename=None, engine="requests"):
        self._seq += 1
        tid = f"live_{self._seq}"
        with self._tasks_lock:
            self.tasks[tid] = _LiveTask(tid, url, engine=engine)
        return tid

    def start_task(self, tid):
        with self._tasks_lock:
            self.tasks[tid].state = TaskState.DOWNLOADING

    def pause_task(self, tid):
        with self._tasks_lock:
            self.tasks[tid].state = TaskState.PAUSED

    def resume_task(self, tid):
        with self._tasks_lock:
            self.tasks[tid].state = TaskState.DOWNLOADING

    def stop_task(self, tid):
        with self._tasks_lock:
            self.tasks[tid].state = TaskState.STOPPED

    def remove_task(self, tid):
        with self._tasks_lock:
            self.tasks.pop(tid, None)


def _wait_for_info(path: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.isfile(path):
            try:
                data = json.load(open(path, "r", encoding="utf-8"))
                if data.get("port"):
                    return data
            except (OSError, ValueError):
                pass
        time.sleep(0.05)
    raise AssertionError(f"Bridge info file did not appear: {path}")


def _rpc_roundtrip(proc: subprocess.Popen, msg: dict) -> dict:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    assert line, "MCP server exited without responding"
    return json.loads(line)


def test_real_bridge_stdio_mcp_cli_and_origin_block(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    info_file = str(tmp_path / ".bridge_info")
    token = "e2e-test-bridge-token-123456"
    mgr = _LiveManager()
    bridge = ExtensionBridge(token, port=0, manager=mgr, info_path=info_file)
    bridge.start()
    try:
        info = _wait_for_info(info_file)
        port = info["port"]

        # Security regression: browser Origin must NEVER be allowed to invoke "control"
        async def _try_browser_control():
            headers = {"Origin": "chrome-extension://abcdefghijklmnop"}
            async with websockets.connect(f"ws://127.0.0.1:{port}", additional_headers=headers) as ws:
                auth = await client_handshake(ws, token)
                await ws.send(json.dumps({"type": "control", "auth": auth, "action": "status"}))
                return json.loads(await ws.recv())

        browser_reply = asyncio.run(_try_browser_control())
        assert browser_reply["status"] == "error"
        assert "restricted" in browser_reply["message"].lower()

        # Spawn REAL standalone stdio MCP server pointed at isolated .bridge_info
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ)
        env["ANIMUSVAULT_BRIDGE_INFO"] = info_file
        env["DOWNLOADER_ALLOW_PRIVATE"] = "0"
        mcp_proc = subprocess.Popen(
            [sys.executable, os.path.join(repo_root, "bridge", "mcp_server.py")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        try:
            init = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            })
            assert init["result"]["protocolVersion"] == "2025-03-26"

            created = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "create_download", "arguments": {"url": "https://example.com/a.zip"}},
            })
            tid = created["result"]["structuredContent"]["task_id"]
            assert tid in mgr.tasks

            paused = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "pause_download", "arguments": {"task_id": tid}},
            })
            assert paused["result"]["structuredContent"]["state"] == "PAUSED"

            resumed = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "resume_download", "arguments": {"task_id": tid}},
            })
            assert resumed["result"]["structuredContent"]["state"] == "DOWNLOADING"

            bat = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "create_download_batch", "arguments": {
                    "urls": ["https://example.com/b.zip", "http://127.0.0.1/blocked"],
                }},
            })
            assert len(bat["result"]["structuredContent"]["accepted"]) == 1
            assert len(bat["result"]["structuredContent"]["rejected"]) == 1

            cancelled = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 6, "method": "tools/call",
                "params": {"name": "cancel_download", "arguments": {"task_id": tid}},
            })
            assert cancelled["result"]["structuredContent"]["state"] == "STOPPED"

            deleted = _rpc_roundtrip(mcp_proc, {
                "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                "params": {"name": "delete_download", "arguments": {"task_id": tid}},
            })
            assert deleted["result"]["structuredContent"]["ok"] is True
            assert tid not in mgr.tasks
        finally:
            mcp_proc.terminate()
            mcp_proc.wait(timeout=5)

        # CLI live control against the same running bridge
        monkeypatch.setenv("ANIMUSVAULT_BRIDGE_INFO", info_file)
        monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
        capsys.readouterr()
        assert cli_main(["--json", "download", "https://example.com/cli.zip"]) == 0
        cli_tid = json.loads(capsys.readouterr().out)["task_id"]
        assert cli_main(["--json", "pause", cli_tid]) == 0
        assert json.loads(capsys.readouterr().out)["state"] == "PAUSED"
        assert cli_main(["--json", "resume", cli_tid]) == 0
        assert json.loads(capsys.readouterr().out)["state"] == "DOWNLOADING"
        assert cli_main(["--json", "get", cli_tid]) == 0
        assert json.loads(capsys.readouterr().out)["id"] == cli_tid
        assert cli_main(["--json", "cancel", cli_tid]) == 0
        assert json.loads(capsys.readouterr().out)["state"] == "STOPPED"
        assert cli_main(["--json", "delete", cli_tid]) == 0
        assert cli_tid not in mgr.tasks
    finally:
        bridge.stop()
        bridge.wait(3000)

    # Disconnected bridge must return explicit error (never fake success)
    monkeypatch.setenv("ANIMUSVAULT_BRIDGE_INFO", str(tmp_path / "missing.bridge_info"))
    capsys.readouterr()
    assert cli_main(["--json", "pause", "live_1"]) == 2
    err_out = json.loads(capsys.readouterr().out)
    assert err_out["ok"] is False
