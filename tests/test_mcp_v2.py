"""Tests for MCP 2025-03-26 server (structuredContent, resources/*, tool families)."""
from __future__ import annotations

import json
import threading

import engine.downloader as dl_mod
from bridge.mcp_server import handle_rpc_request
from engine.database import DatabaseManager
from engine.library import ResourceLibrary
from engine.plugins import PluginRegistry
from engine.transfer_core import TaskState
from engine.workflows import WorkflowDefinition, WorkflowEngine, WorkflowStep


class _FakeTask:
    def __init__(self, tid: str, url: str, engine: str = "requests"):
        self.task_id = tid
        self.original_url = url
        self.url = url
        self.filename = "x.zip"
        self.state = TaskState.QUEUED
        self.downloaded = 25
        self.total_size = 100
        self.speed = 0.0
        self.engine = engine


class _FakeManager:
    def __init__(self):
        self.tasks = {}
        self._tasks_lock = threading.Lock()
        self._n = 0

    def get_active_count(self):
        return 0

    def add_task(self, url, filename=None, engine="requests"):
        self._n += 1
        tid = f"t{self._n}"
        self.tasks[tid] = _FakeTask(tid, url, engine=engine)
        return tid

    def start_task(self, tid):
        self.tasks[tid].state = TaskState.DOWNLOADING

    def pause_task(self, tid):
        self.tasks[tid].state = TaskState.PAUSED

    def resume_task(self, tid):
        self.tasks[tid].state = TaskState.DOWNLOADING

    def stop_task(self, tid):
        self.tasks[tid].state = TaskState.STOPPED

    def remove_task(self, tid):
        self.tasks.pop(tid, None)


def test_mcp_2025_handshake_resources_and_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "mcp.db"))
        mgr = _FakeManager()
        preg = PluginRegistry(plugins_dir=str(tmp_path / "plugins"))
        wf_eng = WorkflowEngine(db, manager=mgr, library=ResourceLibrary(db))
        wf_eng.save_workflow(WorkflowDefinition(
            id="demo", name="Demo", steps=[WorkflowStep(id="n1", action="log_note", params={"message": "hi"})]
        ))

        init = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        assert init["result"]["protocolVersion"] == "2025-03-26"
        assert "resources" in init["result"]["capabilities"]

        # Invalid params -> -32602
        bad = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "resolve_url", "arguments": {}}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        assert bad["error"]["code"] == -32602

        # Unknown method -> -32601
        unk = handle_rpc_request({"jsonrpc": "2.0", "id": 3, "method": "nope/method"}, manager=mgr, db=db)
        assert unk["error"]["code"] == -32601

        # SSRF blocked
        ssrf = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "resolve_url", "arguments": {"url": "http://127.0.0.1/x"}}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        assert ssrf["result"]["isError"] is True

        # Structured tool call + download lifecycle
        created = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "create_download", "arguments": {"url": "https://example.com/a.zip"}}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        sc = created["result"]["structuredContent"]
        assert sc["status"] == "queued"
        tid = sc["task_id"]

        st = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "get_download_status", "arguments": {"task_id": tid}}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        assert st["result"]["structuredContent"]["progress_pct"] == 25.0

        # Run workflow via MCP
        wf = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "run_workflow", "arguments": {"workflow_id": "demo"}}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        assert wf["result"]["structuredContent"]["status"] == "completed"

        # Resources list + read
        rlist = handle_rpc_request({"jsonrpc": "2.0", "id": 8, "method": "resources/list"}, manager=mgr, db=db)
        assert len(rlist["result"]["resources"]) >= 6
        rread = handle_rpc_request(
            {"jsonrpc": "2.0", "id": 9, "method": "resources/read", "params": {"uri": "animusvault://system/capabilities"}},
            manager=mgr, db=db, plugin_registry=preg,
        )
        data = json.loads(rread["result"]["contents"][0]["text"])
        assert "adapters" in data
    finally:
        DatabaseManager.reset_instance()
