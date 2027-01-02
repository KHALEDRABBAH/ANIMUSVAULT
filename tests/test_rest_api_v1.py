"""Tests for versioned REST API /api/v1/, auth, SSRF, CORS, and rate limiting."""
from __future__ import annotations

import threading
from types import SimpleNamespace

from fastapi.testclient import TestClient

import engine.downloader as dl_mod
from bridge.rest_api import create_remote_api_app
from engine.database import DatabaseManager
from engine.transfer_core import TaskState


class _FakeTask:
    def __init__(self, tid: str, url: str, engine: str = "requests"):
        self.task_id = tid
        self.url = url
        self.filename = "file.bin"
        self.state = TaskState.QUEUED
        self.downloaded = 0
        self.total_size = 100
        self.speed = 0.0
        self.engine = engine


class _FakeManager:
    def __init__(self, db):
        self.db = db
        self.tasks = {}
        self._tasks_lock = threading.Lock()
        self._seq = 0

    def get_active_count(self):
        return 0

    def get_total_speed(self):
        return 0.0

    def add_task(self, url, filename=None, engine="requests"):
        self._seq += 1
        tid = f"task_{self._seq}"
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


def test_rest_api_v1_endpoints_auth_ssrf_and_legacy_aliases(tmp_path, monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "api.db"))
        mgr = _FakeManager(db)
        app = create_remote_api_app(mgr, auth_token="secret-token-1234", db=db, rate_limit_per_min=100)
        client = TestClient(app)
        hdr = {"Authorization": "Bearer secret-token-1234"}

        # Health endpoint is unauthenticated liveness only
        r_health = client.get("/api/v1/health")
        assert r_health.status_code == 200 and r_health.json()["status"] == "ok"

        # Missing auth rejected
        assert client.get("/api/v1/status").status_code == 401
        assert client.get("/api/status").status_code == 401

        # Authenticated status & capabilities
        assert client.get("/api/v1/status", headers=hdr).status_code == 200
        caps = client.get("/api/v1/capabilities", headers=hdr)
        assert caps.status_code == 200 and "adapters" in caps.json()

        # SSRF rejection
        assert client.post("/api/v1/resolve", headers=hdr, json={"url": "http://127.0.0.1/secret"}).status_code == 400
        assert client.post("/api/v1/tasks", headers=hdr, json={"url": "http://169.254.169.254/latest"}).status_code == 400

        # Resolve + create + action + delete
        r_res = client.post("/api/v1/resolve", headers=hdr, json={"url": "https://example.com/a.zip"})
        assert r_res.status_code == 200 and r_res.json()["selected_engine"] == "requests"

        r_add = client.post("/api/v1/tasks", headers=hdr, json={"url": "https://example.com/a.zip"})
        assert r_add.status_code == 200
        tid = r_add.json()["id"]
        assert client.get(f"/api/v1/tasks/{tid}", headers=hdr).status_code == 200
        assert client.post(f"/api/v1/tasks/{tid}/pause", headers=hdr).status_code == 200
        assert client.post(f"/api/tasks/{tid}/resume", headers=hdr).status_code == 200  # legacy alias
        assert client.get("/api/v1/statistics", headers=hdr).json()["total"] == 1
        assert client.get("/api/v1/library", headers=hdr).status_code == 200
        assert client.get("/api/v1/workflows", headers=hdr).status_code == 200
        assert client.get("/api/v1/plugins", headers=hdr).status_code == 200
        assert client.delete(f"/api/v1/tasks/{tid}", headers=hdr).status_code == 200

        # OpenAPI schema exposes /api/v1/
        schema = client.get("/openapi.json").json()
        assert "/api/v1/tasks" in schema["paths"]
        assert "/api/v1/resolve" in schema["paths"]
    finally:
        DatabaseManager.reset_instance()


def test_rest_api_v1_rate_limiter_returns_429(tmp_path):
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "rl.db"))
        app = create_remote_api_app(_FakeManager(db), auth_token="secret-token-1234", db=db, rate_limit_per_min=3)
        client = TestClient(app)
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 200
        r4 = client.get("/api/v1/health")
        assert r4.status_code == 429
        assert "Retry-After" in r4.headers
    finally:
        DatabaseManager.reset_instance()
