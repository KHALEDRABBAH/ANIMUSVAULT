"""MCP 2025-03-26 stdio server for ANIMUSVAULT (Phase 6).

Exposes structured, schema-validated tools and live read-only resources over
JSON-RPC 2.0 stdin/stdout without importing PySide6. Works both against the
running desktop app (via ``.bridge_info``) and directly against local SQLite v2
state / injected ``DownloadManager`` in headless or test mode.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from typing import Any, Dict, List, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from bridge.ipc_client import BridgeControlClient, BridgeUnavailableError, read_bridge_info
from engine.adapters.registry import default_adapter_registry
from engine.batch_patterns import expand_batch_pattern, extract_links_from_text
from engine.database import DatabaseManager
from engine.downloader import _validate_url
from engine.library import ResourceLibrary
from engine.paths import APP_NAME, APP_VERSION, resolve_app_data_dir
from engine.plugins import PluginRegistry
from engine.integrity import redact_url
from engine.router import IntelligentAcquisitionRouter
from engine.workflows import WorkflowEngine

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")

MCP_TOOLS: List[Dict[str, Any]] = [
    # -- Discovery --
    {
        "name": "resolve_url",
        "description": "Validate a URL and compute the recommended acquisition engine plan.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "probe": {"type": "boolean", "default": False},
            },
            "required": ["url"],
        },
    },
    {
        "name": "inspect_resource",
        "description": "Inspect a URL showing verified vs estimated metadata, provider, auth needs, and engine rationale.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "probe": {"type": "boolean", "default": True},
            },
            "required": ["url"],
        },
    },
    {
        "name": "discover_page_resources",
        "description": "Discover downloadable resources on a webpage and return a ResourceGraph JSON.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "expand_batch_pattern",
        "description": "Expand numeric or alphabetic URL batch patterns like https://host/file_[001-010].zip.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string"},
                "max_items": {"type": "integer", "default": 100},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "grab_links",
        "description": "Extract, deduplicate, and categorize downloadable links from raw text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "regex_filter": {"type": "string", "default": ""},
            },
            "required": ["text"],
        },
    },
    # -- Downloads --
    {
        "name": "add_download",
        "description": "Queue a validated HTTP/HTTPS/magnet download in ANIMUSVAULT.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    {
        "name": "create_download",
        "description": "Create a validated download task with optional filename and engine selection.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "filename": {"type": "string"},
                "engine": {"type": "string"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "create_download_batch",
        "description": "Queue multiple validated download URLs in a single batch call.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["urls"],
        },
    },
    {
        "name": "list_downloads",
        "description": "List downloads from live manager or persisted SQLite state with pagination.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "state": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 50},
                "offset": {"type": "integer", "default": 0},
            },
        },
    },
    {
        "name": "get_download",
        "description": "Fetch full status details for a single download task ID.",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    {
        "name": "get_download_status",
        "description": "Fetch concise state and progress percentage for a download task ID.",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    {
        "name": "get_download_statistics",
        "description": "Return aggregate download counts by state and active transfer totals.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "pause_download",
        "description": "Pause an active download task (requires attached manager).",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    {
        "name": "resume_download",
        "description": "Resume a paused download task (requires attached manager).",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    {
        "name": "cancel_download",
        "description": "Stop/cancel an active download task (requires attached manager).",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    {
        "name": "retry_download",
        "description": "Retry a failed or stopped download task (requires attached manager).",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    {
        "name": "delete_download",
        "description": "Remove a task record from the download queue (never deletes completed user files).",
        "inputSchema": {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
    },
    # -- Media --
    {
        "name": "list_media_formats",
        "description": "List available video/audio formats for a validated media URL via yt-dlp.",
        "inputSchema": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
    },
    {
        "name": "get_media_metadata",
        "description": "Probe metadata, streams, and duration for a local media file via FFprobe/FFmpeg.",
        "inputSchema": {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]},
    },
    {
        "name": "validate_media",
        "description": "Validate that a local media file is readable and has at least one playable stream.",
        "inputSchema": {"type": "object", "properties": {"file_path": {"type": "string"}}, "required": ["file_path"]},
    },
    {
        "name": "extract_audio",
        "description": "Extract audio from a local media file into a new output path (never overwrites input).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "codec": {"type": "string", "default": "mp3"},
                "bitrate": {"type": "string", "default": "192k"},
            },
            "required": ["input_path", "output_path"],
        },
    },
    {
        "name": "trim_media",
        "description": "Trim a local media file to [start_sec, end_sec] into a new output path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "start_sec": {"type": "number"},
                "end_sec": {"type": "number"},
                "reencode": {"type": "boolean", "default": False},
            },
            "required": ["input_path", "output_path", "start_sec", "end_sec"],
        },
    },
    {
        "name": "convert_media",
        "description": "Convert a local media file to a new output format/codecs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "video_codec": {"type": "string"},
                "audio_codec": {"type": "string"},
            },
            "required": ["input_path", "output_path"],
        },
    },
    {
        "name": "embed_media_metadata",
        "description": "Embed safe key/value metadata tags into a copy of a local media file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_path": {"type": "string"},
                "output_path": {"type": "string"},
                "metadata": {"type": "object"},
            },
            "required": ["input_path", "output_path", "metadata"],
        },
    },
    # -- Automation --
    {
        "name": "list_workflows",
        "description": "List configured declarative automation workflows.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "run_workflow",
        "description": "Execute a saved declarative workflow with optional input context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workflow_id": {"type": "string"},
                "context": {"type": "object", "default": {}},
            },
            "required": ["workflow_id"],
        },
    },
    {
        "name": "get_workflow_status",
        "description": "Fetch status and step logs for a persisted workflow run ID.",
        "inputSchema": {"type": "object", "properties": {"run_id": {"type": "string"}}, "required": ["run_id"]},
    },
    # -- Extensions / Plugins --
    {
        "name": "list_extensions",
        "description": "List manifest-driven plugins and their enable/disable state.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_extension",
        "description": "Fetch details and permissions for one plugin ID.",
        "inputSchema": {"type": "object", "properties": {"plugin_id": {"type": "string"}}, "required": ["plugin_id"]},
    },
    {
        "name": "enable_extension",
        "description": "Enable a validated plugin by ID.",
        "inputSchema": {"type": "object", "properties": {"plugin_id": {"type": "string"}}, "required": ["plugin_id"]},
    },
    {
        "name": "disable_extension",
        "description": "Disable a plugin by ID.",
        "inputSchema": {"type": "object", "properties": {"plugin_id": {"type": "string"}}, "required": ["plugin_id"]},
    },
    # -- Local Library --
    {
        "name": "search_library",
        "description": "Search the local-first Resource Library by query, category, or tag.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "category": {"type": "string", "default": ""},
                "tag": {"type": "string", "default": ""},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "find_library_duplicates",
        "description": "Find library items sharing identical non-empty SHA-256 digests.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    # -- System --
    {
        "name": "get_system_status",
        "description": "Return application version, bridge connectivity, and download summary.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_storage_status",
        "description": "Return free/total disk space for the ANIMUSVAULT app-data directory.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_application_capabilities",
        "description": "List transfer engine adapters, workflow actions, auth storage, and media tool availability.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]

MCP_RESOURCES: List[Dict[str, Any]] = [
    {"uri": "animusvault://system/status", "name": "System Status", "mimeType": "application/json"},
    {"uri": "animusvault://system/capabilities", "name": "Capabilities", "mimeType": "application/json"},
    {"uri": "animusvault://downloads/list", "name": "Downloads List", "mimeType": "application/json"},
    {"uri": "animusvault://library/items", "name": "Library Items", "mimeType": "application/json"},
    {"uri": "animusvault://plugins/list", "name": "Plugins List", "mimeType": "application/json"},
    {"uri": "animusvault://workflows/list", "name": "Workflows List", "mimeType": "application/json"},
]

_TOOL_INDEX = {t["name"]: t for t in MCP_TOOLS}


class _InvalidParamsError(ValueError):
    """Maps to JSON-RPC -32602 Invalid params."""


def _read_bridge_info() -> Optional[dict]:
    return read_bridge_info()


def _send_to_bridge(url: str, info: dict) -> dict:
    # Kept for backward compatibility; uses authenticated control channel.
    return BridgeControlClient().call("create_task", {"url": url})


def _ok_result(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "structuredContent": payload,
    }


def _err_result(message: str) -> Dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": str(message)}]}


def _require_fields(tool_name: str, arguments: Dict[str, Any]) -> None:
    schema = _TOOL_INDEX.get(tool_name, {}).get("inputSchema", {})
    for req in schema.get("required") or []:
        if req not in arguments or arguments[req] is None:
            raise _InvalidParamsError(f"Missing required parameter '{req}' for tool '{tool_name}'.")


def _serialize_manager_task(task) -> Dict[str, Any]:
    total = int(getattr(task, "total_size", 0) or 0)
    done = int(getattr(task, "downloaded", 0) or 0)
    pct = round(min(100.0, done * 100.0 / total), 2) if total > 0 else 0.0
    state_obj = getattr(task, "state", None)
    state_name = state_obj.name if hasattr(state_obj, "name") else str(state_obj)
    return {
        "id": task.task_id,
        "url": redact_url(getattr(task, "original_url", "") or getattr(task, "url", "")),
        "filename": getattr(task, "filename", ""),
        "state": state_name,
        "downloaded": done,
        "total_size": total,
        "progress_pct": pct,
        "speed_bps": float(getattr(task, "speed", 0.0) or 0.0),
        "engine": getattr(task, "engine", ""),
    }


def _serialize_db_task(row: Dict[str, Any]) -> Dict[str, Any]:
    total = int(row.get("total_size") or 0)
    done = int(row.get("downloaded") or 0)
    pct = round(min(100.0, done * 100.0 / total), 2) if total > 0 else 0.0
    return {
        "id": row.get("id"),
        "url": redact_url(row.get("url") or ""),
        "filename": row.get("filename") or "",
        "state": row.get("state") or "IDLE",
        "downloaded": done,
        "total_size": total,
        "progress_pct": pct,
        "speed_bps": 0.0,
        "engine": row.get("engine") or "requests",
        "error_msg": row.get("error_msg") or "",
    }


def _list_all_downloads(manager=None, db=None, state: str = "", limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    if manager is not None:
        with manager._tasks_lock:
            items = [_serialize_manager_task(t) for t in manager.tasks.values()]
        source = "manager"
    else:
        ipc = BridgeControlClient()
        if ipc.is_available():
            try:
                return ipc.call("list_tasks", {"state": state, "limit": limit, "offset": offset})
            except Exception:
                pass
        database = db or DatabaseManager()
        items = [_serialize_db_task(r) for r in database.get_all_tasks()]
        source = "sqlite_offline"
    if state:
        wanted = state.strip().upper()
        items = [i for i in items if str(i.get("state", "")).upper() == wanted]
    total = len(items)
    start = max(0, int(offset))
    end = start + max(1, int(limit))
    return {"total": total, "offset": start, "limit": max(1, int(limit)), "source": source, "tasks": items[start:end]}


def _build_capabilities() -> Dict[str, Any]:
    from authentication.storage import storage_capabilities
    from engine.media_processor import find_ffmpeg, find_ffprobe
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "protocol_versions": list(SUPPORTED_PROTOCOL_VERSIONS),
        "adapters": default_adapter_registry().list_capabilities(),
        "workflow_actions": WorkflowEngine(db=None).supported_actions,
        "secret_storage": storage_capabilities(),
        "media_tools": {
            "ffmpeg": find_ffmpeg() is not None,
            "ffprobe": find_ffprobe() is not None,
        },
    }


def _build_system_status(manager=None, db=None) -> Dict[str, Any]:
    if manager is None:
        ipc = BridgeControlClient()
        if ipc.is_available():
            try:
                live = ipc.call("status")
                live["app"] = APP_NAME
                live["version"] = APP_VERSION
                return live
            except Exception:
                pass
    listing = _list_all_downloads(manager=manager, db=db, limit=10000)
    by_state: Dict[str, int] = {}
    for t in listing["tasks"]:
        st = str(t.get("state") or "UNKNOWN")
        by_state[st] = by_state.get(st, 0) + 1
    return {
        "app": APP_NAME,
        "version": APP_VERSION,
        "bridge_running": _read_bridge_info() is not None,
        "manager_attached": manager is not None,
        "total_tasks": listing["total"],
        "by_state": by_state,
        "active": manager.get_active_count() if manager is not None else by_state.get("DOWNLOADING", 0),
    }


def handle_tool_call(
    name: str,
    arguments: Dict[str, Any],
    *,
    manager=None,
    db=None,
    plugin_registry: Optional[PluginRegistry] = None,
) -> Dict[str, Any]:
    """Dispatch one MCP tool call synchronously and return structured MCP content."""
    if name not in _TOOL_INDEX:
        return _err_result(f"Unknown tool: {name}")
    _require_fields(name, arguments)
    database = db or DatabaseManager()
    plugins = plugin_registry or PluginRegistry()
    router = IntelligentAcquisitionRouter()

    # -- Discovery --
    if name in ("resolve_url", "inspect_resource"):
        url = str(arguments["url"]).strip()
        probe = bool(arguments.get("probe", name == "inspect_resource"))
        plan = router.plan(url, probe=probe)
        if not plan.allowed:
            return _err_result(plan.error or "URL rejected by SSRF guard.")
        return _ok_result(plan.to_dict())

    if name == "discover_page_resources":
        url = str(arguments["url"]).strip()
        if not _validate_url(url):
            return _err_result("URL rejected by SSRF guard.")
        from discovery.engine import discover_page
        from discovery.resource_graph import build_resource_graph
        result = discover_page(url)
        graph = build_resource_graph(result)
        return _ok_result(graph.to_dict())

    if name == "expand_batch_pattern":
        urls = expand_batch_pattern(
            str(arguments.get("pattern") or ""),
            max_items=int(arguments.get("max_items") or 100),
        )
        return _ok_result({"count": len(urls), "urls": urls})

    if name == "grab_links":
        links = extract_links_from_text(
            str(arguments.get("text") or ""),
            regex_filter=str(arguments.get("regex_filter") or ""),
        )
        payload = [{"url": x.url, "filename": x.filename, "category": x.category, "package": x.package} for x in links]
        return _ok_result({"count": len(payload), "links": payload})

    # -- Downloads --
    if name in ("add_download", "create_download"):
        url = str(arguments["url"]).strip()
        is_magnet = url.lower().startswith("magnet:")
        if not is_magnet and not _validate_url(url):
            return _err_result("URL rejected by SSRF guard.")
        if manager is not None:
            plan = router.plan(url, probe=False)
            eng = str(arguments.get("engine") or plan.selected_engine or "requests")
            tid = manager.add_task(url, filename=arguments.get("filename"), engine=eng)
            manager.start_task(tid)
            return _ok_result({"status": "queued", "task_id": tid, "engine": eng})
        try:
            reply = BridgeControlClient().call("create_task", {
                "url": url,
                "filename": arguments.get("filename"),
                "engine": arguments.get("engine"),
            })
            return _ok_result(reply)
        except (BridgeUnavailableError, RuntimeError) as exc:
            return _err_result(str(exc))

    if name == "create_download_batch":
        urls = list(arguments.get("urls") or [])
        if manager is None:
            try:
                return _ok_result(BridgeControlClient().call("create_batch", {"urls": urls}))
            except (BridgeUnavailableError, RuntimeError) as exc:
                return _err_result(str(exc))
        accepted: List[Dict[str, Any]] = []
        rejected: List[Dict[str, Any]] = []
        for raw_url in urls:
            u = str(raw_url or "").strip()
            if not u.lower().startswith("magnet:") and not _validate_url(u):
                rejected.append({"url": redact_url(u), "reason": "SSRF guard"})
                continue
            plan = router.plan(u, probe=False)
            tid = manager.add_task(u, engine=plan.selected_engine)
            manager.start_task(tid)
            accepted.append({"url": redact_url(u), "task_id": tid, "engine": plan.selected_engine})
        return _ok_result({"accepted": accepted, "rejected": rejected})

    if name == "list_downloads":
        return _ok_result(_list_all_downloads(
            manager=manager, db=database,
            state=str(arguments.get("state") or ""),
            limit=int(arguments.get("limit") or 50),
            offset=int(arguments.get("offset") or 0),
        ))

    if name in ("get_download", "get_download_status"):
        tid = str(arguments["task_id"])
        data = _list_all_downloads(manager=manager, db=database, limit=10000)
        match = next((t for t in data["tasks"] if t["id"] == tid), None)
        if not match:
            return _err_result(f"Task not found: {tid}")
        if name == "get_download_status":
            return _ok_result({
                "id": match["id"], "state": match["state"],
                "progress_pct": match["progress_pct"],
                "downloaded": match["downloaded"], "total_size": match["total_size"],
            })
        return _ok_result(match)

    if name == "get_download_statistics":
        return _ok_result(_build_system_status(manager=manager, db=database))

    if name in ("pause_download", "resume_download", "cancel_download", "retry_download", "delete_download"):
        tid = str(arguments["task_id"])
        action_map = {
            "pause_download": "pause_task",
            "resume_download": "resume_task",
            "cancel_download": "cancel_task",
            "retry_download": "retry_task",
            "delete_download": "delete_task",
        }
        if manager is None:
            try:
                return _ok_result(BridgeControlClient().call(action_map[name], {"task_id": tid}))
            except (BridgeUnavailableError, RuntimeError) as exc:
                return _err_result(str(exc))
        with manager._tasks_lock:
            if tid not in manager.tasks:
                return _err_result(f"Task not found: {tid}")
        if name == "pause_download":
            manager.pause_task(tid)
        elif name == "resume_download":
            manager.resume_task(tid)
        elif name == "cancel_download":
            manager.stop_task(tid)
        elif name == "retry_download":
            manager.start_task(tid)
        elif name == "delete_download":
            manager.remove_task(tid)
        return _ok_result({"ok": True, "task_id": tid, "action": name})

    # -- Media --
    if name == "list_media_formats":
        url = str(arguments["url"]).strip()
        if not _validate_url(url):
            return _err_result("URL rejected by SSRF guard.")
        from engine.video_formats import fetch_formats
        formats = fetch_formats(url)
        return _ok_result({"url": redact_url(url), "count": len(formats or []), "formats": formats or []})

    if name == "get_media_metadata":
        from engine.media_processor import probe_media
        return _ok_result(probe_media(str(arguments["file_path"])))

    if name == "validate_media":
        from engine.media_processor import validate_media
        return _ok_result(validate_media(str(arguments["file_path"])))

    if name == "extract_audio":
        from engine.media_processor import extract_audio
        return _ok_result(extract_audio(
            str(arguments["input_path"]),
            str(arguments["output_path"]),
            codec=str(arguments.get("codec") or "mp3"),
            bitrate=str(arguments.get("bitrate") or "192k"),
        ))

    if name == "trim_media":
        from engine.media_processor import trim_media
        return _ok_result(trim_media(
            str(arguments["input_path"]),
            str(arguments["output_path"]),
            float(arguments["start_sec"]),
            float(arguments["end_sec"]),
            reencode=bool(arguments.get("reencode", False)),
        ))

    if name == "convert_media":
        from engine.media_processor import convert_media
        return _ok_result(convert_media(
            str(arguments["input_path"]),
            str(arguments["output_path"]),
            video_codec=arguments.get("video_codec"),
            audio_codec=arguments.get("audio_codec"),
        ))

    if name == "embed_media_metadata":
        from engine.media_processor import embed_metadata
        return _ok_result(embed_metadata(
            str(arguments["input_path"]),
            str(arguments["output_path"]),
            dict(arguments.get("metadata") or {}),
        ))

    # -- Automation --
    if name == "list_workflows":
        wfs = WorkflowEngine(database).list_workflows()
        return _ok_result({"count": len(wfs), "workflows": wfs})

    if name == "run_workflow":
        eng = WorkflowEngine(database, manager=manager, library=ResourceLibrary(database))
        res = eng.run_workflow(str(arguments["workflow_id"]), context=dict(arguments.get("context") or {}))
        return _ok_result(res)

    if name == "get_workflow_status":
        run = WorkflowEngine(database).get_run(str(arguments["run_id"]))
        if not run:
            return _err_result(f"Workflow run not found: {arguments['run_id']}")
        return _ok_result(run)

    # -- Extensions / Plugins --
    if name == "list_extensions":
        items = plugins.list_plugins()
        return _ok_result({"count": len(items), "extensions": items})

    if name == "get_extension":
        item = plugins.get_plugin(str(arguments["plugin_id"]))
        if not item:
            return _err_result(f"Extension not found: {arguments['plugin_id']}")
        return _ok_result(item)

    if name == "enable_extension":
        ok = plugins.enable_plugin(str(arguments["plugin_id"]))
        return _ok_result({"ok": ok, "plugin_id": arguments["plugin_id"], "enabled": True}) if ok else _err_result("Extension not found.")

    if name == "disable_extension":
        ok = plugins.disable_plugin(str(arguments["plugin_id"]))
        return _ok_result({"ok": ok, "plugin_id": arguments["plugin_id"], "enabled": False}) if ok else _err_result("Extension not found.")

    # -- Library --
    if name == "search_library":
        items = ResourceLibrary(database).search(
            query=str(arguments.get("query") or ""),
            category=str(arguments.get("category") or ""),
            tag=str(arguments.get("tag") or ""),
            limit=int(arguments.get("limit") or 50),
        )
        return _ok_result({"count": len(items), "items": items})

    if name == "find_library_duplicates":
        groups = ResourceLibrary(database).find_duplicates()
        return _ok_result({"group_count": len(groups), "groups": groups})

    # -- System --
    if name == "get_system_status":
        return _ok_result(_build_system_status(manager=manager, db=database))

    if name == "get_storage_status":
        data_dir = resolve_app_data_dir()
        usage = shutil.disk_usage(data_dir)
        return _ok_result({
            "app_data_dir": data_dir,
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
        })

    if name == "get_application_capabilities":
        return _ok_result(_build_capabilities())

    return _err_result(f"Unhandled tool: {name}")


def read_resource(uri: str, *, manager=None, db=None, plugin_registry: Optional[PluginRegistry] = None) -> Dict[str, Any]:
    """Resolve one MCP read-only resource URI to structured JSON contents."""
    database = db or DatabaseManager()
    plugins = plugin_registry or PluginRegistry()
    mapping = {
        "animusvault://system/status": lambda: _build_system_status(manager=manager, db=database),
        "animusvault://system/capabilities": _build_capabilities,
        "animusvault://downloads/list": lambda: _list_all_downloads(manager=manager, db=database, limit=100),
        "animusvault://library/items": lambda: {"items": ResourceLibrary(database).search(limit=100)},
        "animusvault://plugins/list": lambda: {"extensions": plugins.list_plugins()},
        "animusvault://workflows/list": lambda: {"workflows": WorkflowEngine(database).list_workflows()},
    }
    loader = mapping.get(uri)
    if loader is None:
        raise KeyError(f"Resource not found: {uri}")
    data = loader()
    return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data)}]}


def handle_rpc_request(
    msg: Dict[str, Any],
    *,
    manager=None,
    db=None,
    plugin_registry: Optional[PluginRegistry] = None,
) -> Optional[Dict[str, Any]]:
    """Process one JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        requested = str(params.get("protocolVersion") or SUPPORTED_PROTOCOL_VERSIONS[0])
        negotiated = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": APP_NAME, "version": APP_VERSION},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "resources/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": MCP_RESOURCES}}
    if method == "resources/read":
        uri = str(params.get("uri") or "")
        if not uri:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Missing resource uri"}}
        try:
            res = read_resource(uri, manager=manager, db=db, plugin_registry=plugin_registry)
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        except KeyError as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32002, "message": str(exc)}}
    if method == "tools/call":
        try:
            res = handle_tool_call(
                str(params.get("name") or ""),
                dict(params.get("arguments") or {}),
                manager=manager,
                db=db,
                plugin_registry=plugin_registry,
            )
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        except _InvalidParamsError as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": str(exc)}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "result": _err_result(str(exc))}
    if req_id is None:
        return None
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            resp = handle_rpc_request(msg)
        except Exception as exc:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
