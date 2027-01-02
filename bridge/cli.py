"""First-class CLI for ANIMUSVAULT reusing core acquisition services & live IPC."""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, List, Optional

from bridge.ipc_client import BridgeControlClient, BridgeUnavailableError
from bridge.mcp_server import _build_capabilities, _build_system_status, _list_all_downloads
from engine.batch_patterns import expand_batch_pattern
from engine.database import DatabaseManager
from engine.library import ResourceLibrary
from engine.media_processor import (
    convert_media,
    embed_metadata,
    extract_audio,
    probe_media,
    trim_media,
    validate_media,
)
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


def _parse_kv_pairs(pairs: List[str]) -> dict:
    out = {}
    for item in pairs:
        if "=" in item:
            k, v = item.split("=", 1)
            out[k.strip()] = v.strip()
    return out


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

    p_dl = sub.add_parser("download", help="Queue a validated download via the live desktop bridge")
    p_dl.add_argument("url")
    p_dl.add_argument("--engine", default=None)
    p_dl.add_argument("--filename", default=None)

    p_batch = sub.add_parser("batch", help="Queue multiple URLs or expand a batch pattern")
    p_batch.add_argument("urls", nargs="*")
    p_batch.add_argument("--pattern", default="")
    p_batch.add_argument("--max-items", type=int, default=100)

    p_list = sub.add_parser("list", help="List downloads (live bridge preferred, SQLite fallback)")
    p_list.add_argument("--state", default="")
    p_list.add_argument("--limit", type=int, default=50)

    p_get = sub.add_parser("get", help="Get status details for one task ID")
    p_get.add_argument("task_id")

    for act in ("pause", "resume", "cancel", "retry", "delete"):
        p_act = sub.add_parser(act, help=f"{act.title()} a task on the running desktop app")
        p_act.add_argument("task_id")

    p_media = sub.add_parser("media", help="Safe FFmpeg/FFprobe media utilities")
    media_sub = p_media.add_subparsers(dest="media_cmd", required=True)
    p_minsp = media_sub.add_parser("inspect", help="Probe a local media file")
    p_minsp.add_argument("file")
    p_mval = media_sub.add_parser("validate", help="Validate a local media file")
    p_mval.add_argument("file")
    p_maud = media_sub.add_parser("extract-audio", help="Extract audio track to a new file")
    p_maud.add_argument("input")
    p_maud.add_argument("output")
    p_maud.add_argument("--codec", default="mp3")
    p_maud.add_argument("--bitrate", default="192k")
    p_mtrim = media_sub.add_parser("trim", help="Trim media to [start, end] seconds")
    p_mtrim.add_argument("input")
    p_mtrim.add_argument("output")
    p_mtrim.add_argument("--start", type=float, required=True)
    p_mtrim.add_argument("--end", type=float, required=True)
    p_mtrim.add_argument("--reencode", action="store_true")
    p_mconv = media_sub.add_parser("convert", help="Convert media to a new container/codecs")
    p_mconv.add_argument("input")
    p_mconv.add_argument("output")
    p_mconv.add_argument("--vcodec", default=None)
    p_mconv.add_argument("--acodec", default=None)
    p_mmeta = media_sub.add_parser("embed-metadata", help="Embed metadata tags into a copy")
    p_mmeta.add_argument("input")
    p_mmeta.add_argument("output")
    p_mmeta.add_argument("--meta", action="append", default=[], help="key=value metadata tag")

    p_ext = sub.add_parser("extensions", help="Manage manifest-driven isolated plugins")
    ext_sub = p_ext.add_subparsers(dest="ext_cmd", required=True)
    ext_sub.add_parser("list", help="List installed plugins")
    p_eval = ext_sub.add_parser("validate", help="Validate a plugin directory without executing it")
    p_eval.add_argument("path")
    p_eval.add_argument("--require-sha256", action="store_true")
    for act in ("enable", "disable", "uninstall"):
        p_ea = ext_sub.add_parser(act, help=f"{act.title()} a plugin by ID")
        p_ea.add_argument("plugin_id")
    p_einst = ext_sub.add_parser("install", help="Validate and atomically install a plugin folder")
    p_einst.add_argument("path")
    ext_sub.add_parser("verify", help="Verify integrity of all installed plugins")

    p_wf = sub.add_parser("workflow", help="Manage and run declarative workflows")
    wf_sub = p_wf.add_subparsers(dest="wf_cmd", required=True)
    wf_sub.add_parser("list", help="List saved workflows")
    p_wrun = wf_sub.add_parser("run", help="Run a saved workflow by ID")
    p_wrun.add_argument("workflow_id")
    p_wrun.add_argument("--context", default="{}")
    p_wstat = wf_sub.add_parser("status", help="Inspect a workflow run by run_id")
    p_wstat.add_argument("run_id")

    p_lib = sub.add_parser("library", help="Query the local-first Resource Library")
    lib_sub = p_lib.add_subparsers(dest="lib_cmd", required=True)
    p_lsearch = lib_sub.add_parser("search", help="Search indexed library items")
    p_lsearch.add_argument("query", nargs="?", default="")
    p_lsearch.add_argument("--category", default="")
    p_lsearch.add_argument("--tag", default="")
    p_lsearch.add_argument("--limit", type=int, default=50)
    lib_sub.add_parser("duplicates", help="Report duplicate library items sharing SHA-256")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(args.json)
    cmd = args.command
    ipc = BridgeControlClient()

    try:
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
            res = ipc.call("create_task", {"url": args.url, "engine": args.engine, "filename": args.filename})
            _emit(res, as_json)
            return 0
        if cmd == "batch":
            urls = list(args.urls or [])
            if args.pattern:
                urls.extend(expand_batch_pattern(args.pattern, max_items=args.max_items))
            if not urls:
                _emit({"ok": False, "error": "Provide at least one URL or --pattern."}, as_json)
                return 2
            res = ipc.call("create_batch", {"urls": urls})
            _emit(res, as_json)
            return 0
        if cmd == "list":
            _emit(_list_all_downloads(state=args.state, limit=args.limit), as_json)
            return 0
        if cmd == "get":
            data = _list_all_downloads(limit=10000)
            match = next((t for t in data["tasks"] if t["id"] == args.task_id), None)
            if not match:
                _emit({"ok": False, "error": f"Task not found: {args.task_id}"}, as_json)
                return 2
            _emit(match, as_json)
            return 0
        if cmd in ("pause", "resume", "cancel", "retry", "delete"):
            res = ipc.call(f"{cmd}_task", {"task_id": args.task_id})
            _emit(res, as_json)
            return 0
        if cmd == "media":
            mc = args.media_cmd
            if mc == "inspect":
                _emit(probe_media(args.file), as_json)
            elif mc == "validate":
                res = validate_media(args.file)
                _emit(res, as_json)
                return 0 if res["valid"] else 1
            elif mc == "extract-audio":
                _emit(extract_audio(args.input, args.output, codec=args.codec, bitrate=args.bitrate), as_json)
            elif mc == "trim":
                _emit(trim_media(args.input, args.output, args.start, args.end, reencode=bool(args.reencode)), as_json)
            elif mc == "convert":
                _emit(convert_media(args.input, args.output, video_codec=args.vcodec, audio_codec=args.acodec), as_json)
            elif mc == "embed-metadata":
                _emit(embed_metadata(args.input, args.output, _parse_kv_pairs(args.meta)), as_json)
            return 0
        if cmd == "extensions":
            preg = PluginRegistry()
            ec = args.ext_cmd
            if ec == "list":
                _emit({"extensions": preg.list_plugins()}, as_json)
                return 0
            if ec == "validate":
                ok, errors, manifest = validate_plugin_dir(args.path, require_sha256=bool(args.require_sha256))
                _emit({"valid": ok, "errors": errors, "manifest": manifest.to_dict() if manifest else None}, as_json)
                return 0 if ok else 2
            if ec == "verify":
                _emit(preg.verify_all(), as_json)
                return 0
            if ec == "install":
                ok, errors, manifest = preg.install_plugin(args.path)
                _emit({"ok": ok, "errors": errors, "manifest": manifest.to_dict() if manifest else None}, as_json)
                return 0 if ok else 2
            if ec == "enable":
                ok = preg.enable_plugin(args.plugin_id)
                _emit({"ok": ok, "plugin_id": args.plugin_id, "enabled": True}, as_json)
                return 0 if ok else 2
            if ec == "disable":
                ok = preg.disable_plugin(args.plugin_id)
                _emit({"ok": ok, "plugin_id": args.plugin_id, "enabled": False}, as_json)
                return 0 if ok else 2
            if ec == "uninstall":
                ok = preg.uninstall_plugin(args.plugin_id)
                _emit({"ok": ok, "plugin_id": args.plugin_id}, as_json)
                return 0 if ok else 2
        if cmd == "workflow":
            eng = WorkflowEngine(DatabaseManager(), library=ResourceLibrary(DatabaseManager()))
            if args.wf_cmd == "list":
                _emit({"workflows": eng.list_workflows()}, as_json)
                return 0
            if args.wf_cmd == "status":
                run = eng.get_run(args.run_id)
                if not run:
                    _emit({"ok": False, "error": f"Run not found: {args.run_id}"}, as_json)
                    return 2
                _emit(run, as_json)
                return 0
            if args.wf_cmd == "run":
                ctx = json.loads(args.context or "{}")
                res = eng.run_workflow(args.workflow_id, context=ctx)
                _emit(res, as_json)
                return 0 if res.get("status") == "completed" else 1
        if cmd == "library":
            lib = ResourceLibrary(DatabaseManager())
            if args.lib_cmd == "search":
                items = lib.search(query=args.query, category=args.category, tag=args.tag, limit=args.limit)
                _emit({"count": len(items), "items": items}, as_json)
                return 0
            if args.lib_cmd == "duplicates":
                groups = lib.find_duplicates()
                _emit({"group_count": len(groups), "groups": groups}, as_json)
                return 0
    except BridgeUnavailableError as exc:
        _emit({"ok": False, "error": str(exc)}, as_json)
        return 2
    except (ValueError, FileNotFoundError, KeyError) as exc:
        _emit({"ok": False, "error": str(exc)}, as_json)
        return 2
    except Exception as exc:
        _emit({"ok": False, "error": str(exc)}, as_json)
        return 1

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
