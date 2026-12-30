"""Authenticated REST API & responsive Mobile Web UI for remote control.

Bound to ``127.0.0.1`` by default. Every ``/api/*`` endpoint requires a valid
Bearer token checked with ``hmac.compare_digest``.
"""
from __future__ import annotations

import hmac
import logging
import threading
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from engine.downloader import _validate_url
from engine.paths import APP_NAME, APP_VERSION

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
  const r = await fetch('/api/tasks', { headers: hdr() });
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
  const r = await fetch('/api/tasks', { method:'POST', headers:hdr(), body:JSON.stringify({ url }) });
  if (r.ok) { document.getElementById('url').value=''; refresh(); }
}
async function act(id, action) {
  await fetch(`/api/tasks/${encodeURIComponent(id)}/${encodeURIComponent(action)}`, { method:'POST', headers:hdr() });
  refresh();
}
</script>
</body>
</html>
"""


class AddTaskRequest(BaseModel):
    url: str = Field(..., min_length=4, max_length=4096)
    filename: Optional[str] = Field(default=None, max_length=240)
    engine: str = Field(default="requests")


def create_remote_api_app(manager, auth_token: str) -> FastAPI:
    """Create a FastAPI app wrapping ``DownloadManager`` with Bearer auth."""
    if not auth_token or len(auth_token) < 8:
        raise ValueError("Remote API requires an auth token of at least 8 characters.")

    app = FastAPI(title=f"{APP_NAME} Remote API", version=APP_VERSION)

    def _require_auth(authorization: str = Header(default="")) -> None:
        prefix = "Bearer "
        supplied = authorization[len(prefix):] if authorization.startswith(prefix) else ""
        if not supplied or not hmac.compare_digest(supplied, auth_token):
            raise HTTPException(status_code=401, detail="Invalid or missing Bearer token")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return _MOBILE_HTML

    @app.get("/api/status", dependencies=[Depends(_require_auth)])
    def status():
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "active": manager.get_active_count(),
            "speed_bps": manager.get_total_speed(),
            "task_count": len(manager.tasks),
        }

    @app.get("/api/tasks", dependencies=[Depends(_require_auth)])
    def list_tasks():
        items = []
        with manager._tasks_lock:
            tasks = list(manager.tasks.values())
        for t in tasks:
            items.append({
                "id": t.task_id,
                "filename": t.filename,
                "state": t.state.name,
                "downloaded": t.downloaded,
                "total_size": t.total_size,
                "speed_bps": t.speed,
                "engine": t.engine,
            })
        return {"active": manager.get_active_count(), "tasks": items}

    @app.post("/api/tasks", dependencies=[Depends(_require_auth)])
    def add_task(req: AddTaskRequest):
        if not _validate_url(req.url):
            raise HTTPException(status_code=400, detail="URL rejected by SSRF guard")
        eng = req.engine if req.engine in ("requests", "yt-dlp", "aria2") else "requests"
        if req.url.startswith("magnet:") or req.url.lower().endswith(".torrent"):
            eng = "aria2"
        tid = manager.add_task(req.url, filename=req.filename, engine=eng)
        manager.start_task(tid)
        return {"id": tid, "status": "queued"}

    @app.post("/api/tasks/{task_id}/{action}", dependencies=[Depends(_require_auth)])
    def task_action(task_id: str, action: str):
        if task_id not in manager.tasks:
            raise HTTPException(status_code=404, detail="Task not found")
        if action == "pause":
            manager.pause_task(task_id)
        elif action == "resume":
            manager.resume_task(task_id)
        elif action == "stop":
            manager.stop_task(task_id)
        else:
            raise HTTPException(status_code=400, detail="Unsupported action")
        return {"id": task_id, "action": action, "ok": True}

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


__all__ = ["AddTaskRequest", "create_remote_api_app", "RemoteApiServer"]
