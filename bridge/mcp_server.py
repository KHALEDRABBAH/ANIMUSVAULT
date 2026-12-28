"""Minimal stdio Model Context Protocol (MCP) server for ANIMUSVAULT.

Exposes safe tools to AI agents (Claude, Antigravity, Cursor) over JSON-RPC 2.0
stdin/stdout without importing PySide6. Connects to the running desktop bridge
via ``.bridge_info`` when adding downloads, and handles pattern expansion and
LinkGrabber extraction purely locally.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from bridge.bridge_protocol import client_handshake
from engine.batch_patterns import expand_batch_pattern, extract_links_from_text
from engine.downloader import _validate_url
from engine.paths import APP_NAME, APP_VERSION, resolve_app_data_dir

MCP_TOOLS = [
    {
        "name": "add_download",
        "description": "Queue a validated HTTP/HTTPS/magnet download in the running ANIMUSVAULT app.",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "Target URL or magnet link"}},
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
]


def _read_bridge_info() -> Optional[dict]:
    path = os.path.join(resolve_app_data_dir(), ".bridge_info")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) and data.get("port") and data.get("token") else None
    except (OSError, ValueError):
        return None


async def _send_to_bridge(url: str, info: dict) -> dict:
    import websockets
    async with websockets.connect(f"ws://127.0.0.1:{info['port']}", open_timeout=3) as ws:
        auth = await asyncio.wait_for(client_handshake(ws, info["token"]), timeout=5)
        await ws.send(json.dumps({"type": "link", "auth": auth, "url": url}))
        return json.loads(await asyncio.wait_for(ws.recv(), timeout=5))


def handle_tool_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Dispatch one MCP tool call synchronously and return an MCP content result."""
    if name == "expand_batch_pattern":
        urls = expand_batch_pattern(
            str(arguments.get("pattern") or ""),
            max_items=int(arguments.get("max_items") or 100),
        )
        return {"content": [{"type": "text", "text": json.dumps({"count": len(urls), "urls": urls})}]}

    if name == "grab_links":
        links = extract_links_from_text(
            str(arguments.get("text") or ""),
            regex_filter=str(arguments.get("regex_filter") or ""),
        )
        payload = [{"url": x.url, "filename": x.filename, "category": x.category, "package": x.package} for x in links]
        return {"content": [{"type": "text", "text": json.dumps({"count": len(payload), "links": payload})}]}

    if name == "add_download":
        url = str(arguments.get("url") or "").strip()
        if not _validate_url(url):
            return {"isError": True, "content": [{"type": "text", "text": "URL rejected by SSRF guard."}]}
        info = _read_bridge_info()
        if not info:
            return {"isError": True, "content": [{"type": "text", "text": "ANIMUSVAULT desktop app is not running."}]}
        reply = asyncio.run(_send_to_bridge(url, info))
        return {"content": [{"type": "text", "text": json.dumps(reply)}]}

    return {"isError": True, "content": [{"type": "text", "text": f"Unknown tool: {name}"}]}


def handle_rpc_request(msg: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Process one JSON-RPC 2.0 MCP message and return a response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": APP_NAME, "version": APP_VERSION},
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
    if method == "tools/call":
        try:
            res = handle_tool_call(str(params.get("name") or ""), dict(params.get("arguments") or {}))
            return {"jsonrpc": "2.0", "id": req_id, "result": res}
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": True, "content": [{"type": "text", "text": str(exc)}]},
            }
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
