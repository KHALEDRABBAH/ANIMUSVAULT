"""Authenticated REST API (/api/v1/ + legacy /api/* aliases) & Mobile Web UI (Phase 9).

Bound to ``127.0.0.1`` by default. Features:
  - Constant-time Bearer token auth (``hmac.compare_digest``)
  - Sliding-window per-IP rate limiting (429 + ``Retry-After``)
  - Explicit restrictive localhost CORS policy (no wildcard with credentials)
  - Secret-redacted request logging
  - Full OpenAPI metadata under ``/api/v1/``
"""
from __future__ import annotations

import hmac
import logging
import threading
import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict, List, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from engine.adapters.registry import default_adapter_registry
from engine.database import DatabaseManager
from engine.downloader import _validate_url
from engine.library import ResourceLibrary
from engine.paths import APP_NAME, APP_VERSION
from engine.plugins import PluginRegistry
from engine.integrity import redact_url
from engine.router import IntelligentAcquisitionRouter
from engine.workflows import WorkflowEngine

logger = logging.getLogger(__name__)

_MOBILE_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>ANIMUSVAULT Remote</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; font-family:"Segoe UI",system-ui,sans-serif; background:#0b0c10; color:#f5f6f8; }
  header { padding:14px 16px; border-bottom:1px solid #262b38; display:flex; justify-content:space-between; align-items:center; }
  h1 { margin:0; font-size:16px; letter-spacing:.08em; }
  h1 span { color:#f05668; }
  main { padding:14px; max-width:720px; margin:0 auto; }
  .box { background:#13161e; border:1px solid #262b38; border-radius:10px; padding:12px; margin-bottom:12px; }
  input { width:100%; box-sizing:border-box; padding:10px; border-radius:8px; border:1px solid #353b4d; background:#0f1117; color:#fff; margin-bottom:8px; }
  button { background:#c82337; color:#fff; border:none; border-radius:8px; padding:9px 14px; font-weight:600; cursor:pointer; }
  button.sec { background:#1f2330; border:1px solid #353b4d; }
  .row { display:flex; gap:8px; flex-wrap:wrap; }
  .task { border-top:1px solid #1f2330; padding:10px 0; }
  .meta { font-size:12px; color:#8b92a3; margin:4px 0 6px; }
  .bar { height:6px; background:#1f2330; border-radius:3px; overflow:hidden; margin-bottom:6px; }
  .fill { height:100%; background:#f05668; }
</style>
</head>
<body>
<header><h1>ANIMUS<span>VAULT</span> REMOTE</h1><small id="stat">—</small></header>
<main>
  <div class="box">
    <input id="tok" type="password" placeholder="Bridge Auth Token" />
    <input id="url" type="url" placeholder="Paste download URL or magnet link..." />
    <div class="row">
      <button onclick="addTask()">+ Add Download</button>
      <button class="sec" onclick="refresh()">Refresh</button>
    </div>
  </div>
  <div class="box" id="list">Enter your token and tap Refresh.</div>
</main>
<script>
const tokEl = document.getElementById('tok');
tokEl.value = localStorage.getItem('av_token') || '';
tokEl.addEventListener('change', () => localStorage.setItem('av_token', tokEl.value));
const hdr = () => ({ 'Authorization': 'Bearer ' + tokEl.value.trim(), 'Content-Type': 'application/json' });
async function refresh() {
  const listEl = document.getElementById('list');
  const r = await fetch('/api/v1/tasks', { headers: hdr() });
  if (!r.ok) { listEl.textContent = 'Auth error (' + r.status + ')'; return; }
  const data = await r.json();
  document.getElementById('stat').textContent = data.active + ' active · ' + data.tasks.length + ' total';
  listEl.replaceChildren();
  if (!data.tasks.length) {
    listEl.textContent = 'No downloads yet.';
    return;
  }
  for (const t of data.tasks) {
    const pct = t.total_size > 0 ? Math.min(100, Math.round(t.downloaded * 100 / t.total_size)) : 0;
    const card = document.createElement('div');
    card.className = 'task';
    const title = document.createElement('strong');
    title.textContent = String(t.filename || '');
    const meta = document.createElement('div');
    meta.className = 'meta';
    meta.textContent = `${String(t.state || '')} · ${pct}%`;
    const bar = document.createElement('div');
    bar.className = 'bar';
    const fill = document.createElement('div');
    fill.className = 'fill';
    fill.style.width = `${pct}%`;
    bar.appendChild(fill);
    const row = document.createElement('div');
    row.className = 'row';
    for (const [label, action] of [['Pause', 'pause'], ['Resume', 'resume'], ['Stop', 'stop']]) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'sec';
      btn.textContent = label;
      btn.addEventListener('click', () => act(String(t.id), action));
      row.appendChild(btn);
    }
    card.append(title, meta, bar, row);
    listEl.appendChild(card);
  }
}
async function addTask() {
  const url = document.getElementById('url').value.trim();
  if (!url) return;
  const r = await fetch('/api/v1/tasks', { method:'POST', headers:hdr(), body:JSON.stringify({ url }) });
  if (r.ok) { document.getElementById('url').value=''; refresh(); }
}
async function act(id, action) {
  await fetch(`/api/v1/tasks/${encodeURIComponent(id)}/${encodeURIComponent(action)}`, { method:'POST', headers:hdr() });
  refresh();
}
</script>
</body>
</html>
"""


class AddTaskRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=4096)
    filename: Optional[str] = Field(default=None, max_length=240)
    engine: Optional[str] = Field(default=None)


class BatchTaskRequest(BaseModel):
    urls: List[str] = Field(..., min_length=1, max_length=200)


class UrlRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=4096)
    probe: bool = Field(default=False)


class RunWorkflowRequest(BaseModel):
    context: Dict[str, Any] = Field(default_factory=dict)


class MediaFileRequest(BaseModel):
    file_path: str = Field(..., min_length=1, max_length=1024)


class MediaExtractAudioRequest(BaseModel):
    input_path: str = Field(..., min_length=1, max_length=1024)
    output_path: str = Field(..., min_length=1, max_length=1024)
    codec: str = Field(default="mp3", max_length=32)
    bitrate: str = Field(default="192k", max_length=16)


class MediaTrimRequest(BaseModel):
    input_path: str = Field(..., min_length=1, max_length=1024)
    output_path: str = Field(..., min_length=1, max_length=1024)
    start_sec: float = Field(..., ge=0.0)
    end_sec: float = Field(..., gt=0.0)
    reencode: bool = Field(default=False)


class MediaConvertRequest(BaseModel):
    input_path: str = Field(..., min_length=1, max_length=1024)
    output_path: str = Field(..., min_length=1, max_length=1024)
    video_codec: Optional[str] = Field(default=None, max_length=32)
    audio_codec: Optional[str] = Field(default=None, max_length=32)


class _RateLimiter:
    def __init__(self, max_requests: int = 120, window_seconds: float = 60.0) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1.0, float(window_seconds))
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, client_key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            dq = self._hits[client_key]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - dq[0])))
                return False, retry_after
            dq.append(now)
            return True, 0


def _serialize_task(t) -> Dict[str, Any]:
    return {
        "id": t.task_id,
        "filename": t.filename,
        "state": t.state.name,
        "downloaded": t.downloaded,
        "total_size": t.total_size,
        "speed_bps": t.speed,
        "engine": t.engine,
    }


def create_remote_api_app(
    manager,
    auth_token: str,
    *,
    db=None,
    plugin_registry: Optional[PluginRegistry] = None,
    rate_limit_per_min: int = 120,
) -> FastAPI:
    """Create a FastAPI app wrapping ``DownloadManager`` with Bearer auth and ``/api/v1/`` routes."""
    if not auth_token or len(auth_token) < 8:
        raise ValueError("Remote API requires an auth token of at least 8 characters.")

    app = FastAPI(
        title=f"{APP_NAME} Remote API",
        version=APP_VERSION,
        description="Local-first Universal Acquisition Platform API (Bearer token authenticated).",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1", "http://localhost"],
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    limiter = _RateLimiter(max_requests=rate_limit_per_min, window_seconds=60.0)
    router_engine = IntelligentAcquisitionRouter()

    @app.middleware("http")
    async def rate_limit_and_log(request: Request, call_next):
        client_ip = request.client.host if request.client else "unknown"
        ok, retry_after = limiter.allow(client_ip)
        if not ok:
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded"},
                headers={"Retry-After": str(retry_after)},
            )
        t0 = time.monotonic()
        response = await call_next(request)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        # Never log Authorization headers or raw query tokens
        logger.debug("[REMOTE-API] %s %s -> %d (%.1fms)", request.method, redact_url(str(request.url.path)), response.status_code, elapsed_ms)
        return response

    def _require_auth(authorization: str = Header(default="")) -> None:
        prefix = "Bearer "
        supplied = authorization[len(prefix):] if authorization.startswith(prefix) else ""
        if not supplied or not hmac.compare_digest(supplied, auth_token):
            raise HTTPException(status_code=401, detail="Invalid or missing Bearer token")

    def _db():
        return db or getattr(manager, "db", None) or DatabaseManager()

    def _plugins() -> PluginRegistry:
        return plugin_registry or PluginRegistry()

    def _status_payload() -> Dict[str, Any]:
        with manager._tasks_lock:
            task_count = len(manager.tasks)
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "active": manager.get_active_count(),
            "speed_bps": manager.get_total_speed(),
            "task_count": task_count,
        }

    def _list_tasks_payload() -> Dict[str, Any]:
        with manager._tasks_lock:
            tasks = list(manager.tasks.values())
        return {"active": manager.get_active_count(), "tasks": [_serialize_task(t) for t in tasks]}

    def _create_task_impl(req: AddTaskRequest) -> Dict[str, Any]:
        is_magnet = req.url.strip().lower().startswith("magnet:")
        if not is_magnet and not _validate_url(req.url):
            raise HTTPException(status_code=400, detail="URL rejected by SSRF guard")
        plan = router_engine.plan(req.url, probe=False)
        allowed_engines = ("requests", "yt-dlp", "aria2")
        if req.engine and req.engine in allowed_engines:
            eng = req.engine
        else:
            eng = plan.selected_engine if plan.selected_engine in allowed_engines else "requests"
        if is_magnet or req.url.lower().endswith(".torrent"):
            eng = "aria2"
        tid = manager.add_task(req.url, filename=req.filename, engine=eng)
        manager.start_task(tid)
        return {"id": tid, "engine": eng, "status": "queued"}

    def _task_action_impl(task_id: str, action: str) -> Dict[str, Any]:
        with manager._tasks_lock:
            if task_id not in manager.tasks:
                raise HTTPException(status_code=404, detail="Task not found")
        if action == "pause":
            manager.pause_task(task_id)
        elif action == "resume":
            manager.resume_task(task_id)
        elif action in ("stop", "cancel"):
            manager.stop_task(task_id)
        elif action == "retry":
            manager.start_task(task_id)
        else:
            raise HTTPException(status_code=400, detail="Unsupported action")
        return {"id": task_id, "action": action, "ok": True}

    # -- Mobile UI --
    @app.get("/", response_class=HTMLResponse, tags=["ui"])
    def index():
        return _MOBILE_HTML

    # -- Legacy /api/* aliases (backward compatible) --
    @app.get("/api/status", dependencies=[Depends(_require_auth)], tags=["legacy"])
    def legacy_status():
        return _status_payload()

    @app.get("/api/tasks", dependencies=[Depends(_require_auth)], tags=["legacy"])
    def legacy_list_tasks():
        return _list_tasks_payload()

    @app.post("/api/tasks", dependencies=[Depends(_require_auth)], tags=["legacy"])
    def legacy_add_task(req: AddTaskRequest):
        return _create_task_impl(req)

    @app.post("/api/tasks/{task_id}/{action}", dependencies=[Depends(_require_auth)], tags=["legacy"])
    def legacy_task_action(task_id: str, action: str):
        return _task_action_impl(task_id, action)

    # -- Versioned /api/v1/ router --
    v1 = APIRouter(prefix="/api/v1")

    @v1.get("/health", tags=["system"])
    def v1_health():
        return {"status": "ok", "app": APP_NAME, "version": APP_VERSION}

    @v1.get("/status", dependencies=[Depends(_require_auth)], tags=["system"])
    def v1_status():
        return _status_payload()

    @v1.get("/capabilities", dependencies=[Depends(_require_auth)], tags=["system"])
    def v1_capabilities():
        from authentication.storage import storage_capabilities
        from engine.media_processor import find_ffmpeg, find_ffprobe
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "adapters": default_adapter_registry().list_capabilities(),
            "workflow_actions": WorkflowEngine(db=None).supported_actions,
            "secret_storage": storage_capabilities(),
            "media_tools": {"ffmpeg": find_ffmpeg() is not None, "ffprobe": find_ffprobe() is not None},
        }

    @v1.post("/resolve", dependencies=[Depends(_require_auth)], tags=["discovery"])
    def v1_resolve(req: UrlRequest):
        plan = router_engine.plan(req.url, probe=req.probe)
        if not plan.allowed:
            raise HTTPException(status_code=400, detail=plan.error or "URL rejected by SSRF guard")
        return plan.to_dict()

    @v1.post("/inspect", dependencies=[Depends(_require_auth)], tags=["discovery"])
    def v1_inspect(req: UrlRequest):
        plan = router_engine.plan(req.url, probe=req.probe)
        if not plan.allowed:
            raise HTTPException(status_code=400, detail=plan.error or "URL rejected by SSRF guard")
        return plan.to_dict()

    @v1.post("/discover", dependencies=[Depends(_require_auth)], tags=["discovery"])
    def v1_discover(req: UrlRequest):
        if not _validate_url(req.url):
            raise HTTPException(status_code=400, detail="URL rejected by SSRF guard")
        from discovery.engine import discover_page
        from discovery.resource_graph import build_resource_graph
        return build_resource_graph(discover_page(req.url)).to_dict()

    @v1.get("/tasks", dependencies=[Depends(_require_auth)], tags=["tasks"])
    def v1_list_tasks():
        return _list_tasks_payload()

    @v1.post("/tasks", dependencies=[Depends(_require_auth)], tags=["tasks"])
    def v1_add_task(req: AddTaskRequest):
        return _create_task_impl(req)

    @v1.post("/tasks/batch", dependencies=[Depends(_require_auth)], tags=["tasks"])
    def v1_batch_tasks(req: BatchTaskRequest):
        accepted, rejected = [], []
        for u in req.urls:
            try:
                accepted.append(_create_task_impl(AddTaskRequest(url=u)))
            except HTTPException as exc:
                rejected.append({"url": redact_url(u), "reason": exc.detail})
        return {"accepted": accepted, "rejected": rejected}

    @v1.get("/tasks/{task_id}", dependencies=[Depends(_require_auth)], tags=["tasks"])
    def v1_get_task(task_id: str):
        with manager._tasks_lock:
            task = manager.tasks.get(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        return _serialize_task(task)

    @v1.delete("/tasks/{task_id}", dependencies=[Depends(_require_auth)], tags=["tasks"])
    def v1_delete_task(task_id: str):
        with manager._tasks_lock:
            if task_id not in manager.tasks:
                raise HTTPException(status_code=404, detail="Task not found")
        manager.remove_task(task_id)
        return {"id": task_id, "deleted": True}

    @v1.post("/tasks/{task_id}/{action}", dependencies=[Depends(_require_auth)], tags=["tasks"])
    def v1_task_action(task_id: str, action: str):
        return _task_action_impl(task_id, action)

    @v1.get("/statistics", dependencies=[Depends(_require_auth)], tags=["system"])
    def v1_statistics():
        by_state: Dict[str, int] = {}
        with manager._tasks_lock:
            tasks = list(manager.tasks.values())
        for t in tasks:
            by_state[t.state.name] = by_state.get(t.state.name, 0) + 1
        return {"active": manager.get_active_count(), "total": len(tasks), "speed_bps": manager.get_total_speed(), "by_state": by_state}

    @v1.get("/plugins", dependencies=[Depends(_require_auth)], tags=["plugins"])
    def v1_list_plugins():
        items = _plugins().list_plugins()
        return {"count": len(items), "plugins": items}

    @v1.post("/plugins/{plugin_id}/enable", dependencies=[Depends(_require_auth)], tags=["plugins"])
    def v1_enable_plugin(plugin_id: str):
        if not _plugins().enable_plugin(plugin_id):
            raise HTTPException(status_code=404, detail="Plugin not found")
        return {"id": plugin_id, "enabled": True}

    @v1.post("/plugins/{plugin_id}/disable", dependencies=[Depends(_require_auth)], tags=["plugins"])
    def v1_disable_plugin(plugin_id: str):
        if not _plugins().disable_plugin(plugin_id):
            raise HTTPException(status_code=404, detail="Plugin not found")
        return {"id": plugin_id, "enabled": False}

    @v1.get("/workflows", dependencies=[Depends(_require_auth)], tags=["workflows"])
    def v1_list_workflows():
        items = WorkflowEngine(_db()).list_workflows()
        return {"count": len(items), "workflows": items}

    @v1.post("/workflows/{workflow_id}/run", dependencies=[Depends(_require_auth)], tags=["workflows"])
    def v1_run_workflow(workflow_id: str, req: RunWorkflowRequest):
        eng = WorkflowEngine(_db(), manager=manager, library=ResourceLibrary(_db()))
        try:
            return eng.run_workflow(workflow_id, context=req.context)
        except KeyError:
            raise HTTPException(status_code=404, detail="Workflow not found")

    @v1.get("/workflows/runs/{run_id}", dependencies=[Depends(_require_auth)], tags=["workflows"])
    def v1_get_workflow_run(run_id: str):
        run = WorkflowEngine(_db()).get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Workflow run not found")
        return run

    @v1.get("/library", dependencies=[Depends(_require_auth)], tags=["library"])
    def v1_library_search(query: str = "", category: str = "", tag: str = "", limit: int = 50):
        items = ResourceLibrary(_db()).search(query=query, category=category, tag=tag, limit=limit)
        return {"count": len(items), "items": items}

    @v1.get("/library/duplicates", dependencies=[Depends(_require_auth)], tags=["library"])
    def v1_library_duplicates():
        groups = ResourceLibrary(_db()).find_duplicates()
        return {"group_count": len(groups), "groups": groups}

    @v1.post("/media/probe", dependencies=[Depends(_require_auth)], tags=["media"])
    def v1_media_probe(req: MediaFileRequest):
        from engine.media_processor import probe_media
        try:
            return probe_media(req.file_path)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @v1.post("/media/validate", dependencies=[Depends(_require_auth)], tags=["media"])
    def v1_media_validate(req: MediaFileRequest):
        from engine.media_processor import validate_media
        return validate_media(req.file_path)

    @v1.post("/media/extract-audio", dependencies=[Depends(_require_auth)], tags=["media"])
    def v1_media_extract_audio(req: MediaExtractAudioRequest):
        from engine.media_processor import extract_audio
        try:
            return extract_audio(req.input_path, req.output_path, codec=req.codec, bitrate=req.bitrate)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @v1.post("/media/trim", dependencies=[Depends(_require_auth)], tags=["media"])
    def v1_media_trim(req: MediaTrimRequest):
        from engine.media_processor import trim_media
        try:
            return trim_media(req.input_path, req.output_path, req.start_sec, req.end_sec, reencode=req.reencode)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @v1.post("/media/convert", dependencies=[Depends(_require_auth)], tags=["media"])
    def v1_media_convert(req: MediaConvertRequest):
        from engine.media_processor import convert_media
        try:
            return convert_media(req.input_path, req.output_path, video_codec=req.video_codec, audio_codec=req.audio_codec)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    app.include_router(v1)
    return app


class RemoteApiServer:
    """Background Uvicorn server runner managed by the desktop app."""

    def __init__(self, manager, auth_token: str, host: str = "127.0.0.1", port: int = 9910) -> None:
        self.app = create_remote_api_app(manager, auth_token)
        self.host = host
        self.port = int(port)
        self._server = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        import uvicorn
        cfg = uvicorn.Config(self.app, host=self.host, port=self.port, log_level="warning")
        self._server = uvicorn.Server(cfg)
        self._thread = threading.Thread(target=self._server.run, daemon=True, name="remote-api")
        self._thread.start()
        logger.info("[REMOTE-API] Listening on http://%s:%d", self.host, self.port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True


__all__ = ["AddTaskRequest", "BatchTaskRequest", "UrlRequest", "create_remote_api_app", "RemoteApiServer"]
