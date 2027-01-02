"""First-class CLI for ANIMUSVAULT reusing core acquisition services (Phase 9)."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from typing import Any, List, Optional

from bridge.mcp_server import (
    _build_capabilities,
    _build_system_status,
    _list_all_downloads,
    _read_bridge_info,
    _send_to_bridge,
)
from engine.database import DatabaseManager
from engine.library import ResourceLibrary
from engine.media_processor import probe_media
from engine.plugins import PluginRegistry, validate_plugin_dir
from engine.router import IntelligentAcquisitionRouter
from engine.workflows import WorkflowEngine


def _emit(payload: Any, as_json: bool) -> None:
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    elif isinstance(payload, dict):
        for k, v in payload.items():
            sys.stdout.write(f"{k}: {v}\n")
    else:
        sys.stdout.write(str(payload) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="animus", description="ANIMUSVAULT Universal Acquisition Platform CLI")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON output")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show application & download status")
    sub.add_parser("capabilities", help="List available engines, tools, and auth storage")

    p_res = sub.add_parser("resolve", help="Resolve and select the best engine for a URL")
    p_res.add_argument("url")
    p_res.add_argument("--probe", action="store_true")

    p_insp = sub.add_parser("inspect", help="Inspect a resource URL (verified vs estimated fields)")
    p_insp.add_argument("url")
    p_insp.add_argument("--probe", action="store_true", default=True)

    p_dl = sub.add_parser("download", help="Send a validated download URL to the running app")
    p_dl.add_argument("url")

    p_list = sub.add_parser("list", help="List downloads from persisted state")
    p_list.add_argument("--state", default="")
    p_list.add_argument("--limit", type=int, default=50)

    for act in ("pause", "resume", "cancel"):
        p_act = sub.add_parser(act, help=f"{act.title()} a download task (requires running app)")
        p_act.add_argument("task_id")

    p_media = sub.add_parser("media", help="Media inspection utilities")
    media_sub = p_media.add_subparsers(dest="media_cmd", required=True)
    p_minsp = media_sub.add_parser("inspect", help="Probe a local media file via FFprobe/FFmpeg")
    p_minsp.add_argument("file")

    p_ext = sub.add_parser("extensions", help="Manage manifest-driven plugins")
    ext_sub = p_ext.add_subparsers(dest="ext_cmd", required=True)
    ext_sub.add_parser("list", help="List installed plugins")
    p_eval = ext_sub.add_parser("validate", help="Validate a plugin directory without executing it")
    p_eval.add_argument("path")

    p_wf = sub.add_parser("workflow", help="Manage and run declarative workflows")
    wf_sub = p_wf.add_subparsers(dest="wf_cmd", required=True)
    wf_sub.add_parser("list", help="List saved workflows")
    p_wrun = wf_sub.add_parser("run", help="Run a saved workflow by ID")
    p_wrun.add_argument("workflow_id")

    p_lib = sub.add_parser("library", help="Query the local-first Resource Library")
    lib_sub = p_lib.add_subparsers(dest="lib_cmd", required=True)
    p_lsearch = lib_sub.add_parser("search", help="Search indexed library items")
    p_lsearch.add_argument("query", nargs="?", default="")
    p_lsearch.add_argument("--category", default="")
    p_lsearch.add_argument("--tag", default="")
    p_lsearch.add_argument("--limit", type=int, default=50)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(args.json)
    cmd = args.command

    if cmd == "status":
        _emit(_build_system_status(), as_json)
        return 0
    if cmd == "capabilities":
        _emit(_build_capabilities(), as_json)
        return 0
    if cmd in ("resolve", "inspect"):
        plan = IntelligentAcquisitionRouter().plan(args.url, probe=bool(args.probe))
        _emit(plan.to_dict(), as_json)
        return 0 if plan.allowed else 2
    if cmd == "download":
        info = _read_bridge_info()
        if not info:
            _emit({"ok": False, "error": "ANIMUSVAULT desktop app is not running."}, as_json)
            return 2
        reply = asyncio.run(_send_to_bridge(args.url, info))
        _emit(reply, as_json)
        return 0
    if cmd == "list":
        _emit(_list_all_downloads(state=args.state, limit=args.limit), as_json)
        return 0
    if cmd in ("pause", "resume", "cancel"):
        _emit({"ok": False, "error": f"Use desktop UI or REST API /api/v1/tasks/{args.task_id}/{cmd} while app is running."}, as_json)
        return 2
    if cmd == "media" and args.media_cmd == "inspect":
        _emit(probe_media(args.file), as_json)
        return 0
    if cmd == "extensions":
        if args.ext_cmd == "list":
            _emit({"extensions": PluginRegistry().list_plugins()}, as_json)
            return 0
        if args.ext_cmd == "validate":
            ok, errors, manifest = validate_plugin_dir(args.path)
            _emit({"valid": ok, "errors": errors, "manifest": manifest.to_dict() if manifest else None}, as_json)
            return 0 if ok else 2
    if cmd == "workflow":
        eng = WorkflowEngine(DatabaseManager(), library=ResourceLibrary(DatabaseManager()))
        if args.wf_cmd == "list":
            _emit({"workflows": eng.list_workflows()}, as_json)
            return 0
        if args.wf_cmd == "run":
            res = eng.run_workflow(args.workflow_id)
            _emit(res, as_json)
            return 0 if res.get("status") == "completed" else 1
    if cmd == "library" and args.lib_cmd == "search":
        items = ResourceLibrary(DatabaseManager()).search(
            query=args.query, category=args.category, tag=args.tag, limit=args.limit
        )
        _emit({"count": len(items), "items": items}, as_json)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
