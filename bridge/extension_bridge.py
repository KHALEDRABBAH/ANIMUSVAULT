"""
WebSocket bridge to receive URLs from Browser Extensions.
Listens on ws://127.0.0.1:9898 (first free port in 9898-9909).

Authentication is challenge-response (bridge_protocol v2): the client
sends a nonce, this bridge proves it knows the shared token, and only
then does the client send a payload carrying an HMAC proof. The token
itself is never sent over the wire, so probing the port range cannot
leak the token or site cookies to an unrelated local service.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from collections import deque
from typing import Iterable, Optional
from urllib.parse import urlsplit

import websockets
from PySide6.QtCore import QThread, Signal
from engine.paths import resolve_app_data_dir
from bridge.bridge_protocol import (
    PROTOCOL_VERSION,
    is_valid_nonce,
    new_nonce,
    server_proof,
    verify_client_proof,
)
from engine.integrity import redact_url

logger = logging.getLogger(__name__)


class ExtensionBridge(QThread):
    # Signals to communicate with the main GUI thread
    link_received = Signal(str, dict)  # url, headers/metadata
    download_received = Signal(str, dict, dict)  # url, HTTP headers, Chrome download metadata
    sharepoint_session_received = Signal(str, dict)  # active SharePoint page + user-approved cookies
    sharepoint_manifest_received = Signal(str, dict, dict)  # view-only SharePoint DASH videomanifest
    
    # Global across all connections: the extension opens a fresh
    # connection per message, so a per-connection limit limits nothing.
    _RATE_LIMIT_PER_MINUTE = 120
    _MAX_CONNECTIONS = 8
    _EXTENSION_ORIGIN_PREFIXES = (
        "chrome-extension://", "moz-extension://", "edge-extension://")

    def __init__(self, auth_token: str, port: int = 9898, parent=None,
                 allowed_extension_ids: Optional[Iterable[str]] = None,
                 manager=None,
                 info_path: Optional[str] = None):
        super().__init__(parent)
        self.port = port
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.server: Optional[websockets.WebSocketServer] = None
        self._running = True
        self._auth_token = auth_token
        self._manager = manager
        self._info_path_override = info_path
        self._info_path: Optional[str] = None
        self._allowed_extension_ids = {
            str(eid).strip().strip("/") for eid in (allowed_extension_ids or [])
            if str(eid).strip()}
        self._message_times: deque = deque()
        self._active_connections = 0
        logger.info("[BRIDGE] Extension bridge started with auth token")

    def rotate_token(self, new_token: str) -> None:
        """Replace the bridge token and refresh the IPC info file.

        Existing connections keep the proof they authenticated with only
        until their next message, which is checked against the new token.
        """
        if not isinstance(new_token, str) or len(new_token) < 16:
            raise ValueError("Bridge token must be at least 16 characters.")
        self._auth_token = new_token
        if self._info_path:
            self._write_info_file(self._info_path)
        logger.info("[BRIDGE] Bridge token rotated")

    def _origin_allowed(self, origin: str) -> bool:
        # No Origin: native host / second-instance IPC. Those still must
        # pass the challenge-response proof, which is the real barrier.
        if not origin:
            return True
        if not origin.startswith(self._EXTENSION_ORIGIN_PREFIXES):
            return False
        if not self._allowed_extension_ids:
            return True
        extension_id = origin.split("://", 1)[1].strip("/")
        return extension_id in self._allowed_extension_ids

    def _rate_limit_exceeded(self) -> bool:
        now = time.monotonic()
        while self._message_times and now - self._message_times[0] >= 60:
            self._message_times.popleft()
        if len(self._message_times) >= self._RATE_LIMIT_PER_MINUTE:
            return True
        self._message_times.append(now)
        return False

    @property
    def auth_token(self) -> str:
        """Return the auth token so the GUI can display/copy it."""
        return self._auth_token

    async def _handle_client(self, websocket, path: str | None = None):
        # websockets <= 13 passed (websocket, path), while the asyncio API in
        # newer releases passes a single connection with request metadata.
        request = getattr(websocket, "request", None)
        request_headers = getattr(request, "headers", None)
        if request_headers is None:
            request_headers = getattr(websocket, "request_headers", {})
        origin = request_headers.get("Origin", "")
        if not self._origin_allowed(origin):
            logger.warning("[SECURITY] Rejected WebSocket connection from untrusted origin: %s", origin)
            return
        if self._active_connections >= self._MAX_CONNECTIONS:
            logger.warning("[SECURITY] Rejected WebSocket connection: too many active connections")
            return
        self._active_connections += 1

        request_path = getattr(request, "path", None) or path or "/"
        logger.info("[BRIDGE] Browser extension connected on %s", request_path)
        # Challenge-response state: no payload is accepted before hello,
        # and every payload must carry the HMAC proof for this connection.
        client_nonce = ""
        server_nonce = ""
        authenticated = False
        try:
            async for message in websocket:
                try:
                    if self._rate_limit_exceeded():
                        logger.warning("[SECURITY] Bridge rate limit exceeded")
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Rate limit exceeded. Please wait."
                        }))
                        continue

                    data = json.loads(message)
                    if not isinstance(data, dict):
                        logger.warning("[BRIDGE] Rejected message — invalid schema")
                        continue

                    if "token" in data:
                        # Protocol v2: the token itself must never be sent.
                        logger.warning("[BRIDGE] Rejected message carrying a raw token")
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Bridge authentication failed",
                        }))
                        continue

                    if data.get("type") == "hello":
                        nonce = data.get("client_nonce", "")
                        if authenticated or not is_valid_nonce(nonce):
                            await websocket.send(json.dumps({
                                "status": "error",
                                "message": "Bridge authentication failed",
                            }))
                            continue
                        client_nonce = nonce
                        server_nonce = new_nonce()
                        authenticated = True
                        await websocket.send(json.dumps({
                            "status": "challenge",
                            "protocol": PROTOCOL_VERSION,
                            "server_nonce": server_nonce,
                            "proof": server_proof(
                                self._auth_token, client_nonce, server_nonce),
                        }))
                        continue

                    if not authenticated or not verify_client_proof(
                            self._auth_token, client_nonce, server_nonce,
                            data.get("auth")):
                        logger.warning("[BRIDGE] Rejected message — bad auth proof")
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Bridge authentication failed",
                        }))
                        continue

                    message_type = data.get("type", "download")
                    if message_type == "ping":
                        await websocket.send(json.dumps({
                            "status": "ok",
                            "message": "ANIMUSVAULT bridge connected",
                        }))
                        continue
                    if message_type == "control":
                        # Least privilege: browser origins may NEVER invoke task control actions.
                        if origin:
                            logger.warning("[SECURITY] Rejected control verb from browser origin: %s", origin)
                            await websocket.send(json.dumps({
                                "status": "error",
                                "message": "Control channel is restricted to local headless clients.",
                            }))
                            continue
                        resp = self._handle_control_action(
                            str(data.get("action") or ""),
                            data.get("params") if isinstance(data.get("params"), dict) else {},
                        )
                        await websocket.send(json.dumps(resp))
                        continue
                    if message_type not in ("download", "youtube", "link", "sharepoint-session", "sharepoint-manifest"):
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Unsupported message type",
                        }))
                        continue

                    url = data.get("url")
                    if not url or not isinstance(url, str) or len(url) > 8192:
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Invalid or oversized URL",
                        }))
                        continue
                    scheme = urlsplit(url).scheme.lower()
                    if message_type in ("download", "youtube"):
                        scheme_ok = scheme in ("http", "https")
                    elif message_type == "link":
                        scheme_ok = scheme in ("http", "https", "magnet") or (
                            scheme in ("", "file")
                            and url.lower().endswith(".torrent"))
                    else:
                        scheme_ok = scheme == "https"  # SharePoint types
                    if not scheme_ok:
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Unsupported URL scheme",
                        }))
                        continue

                    raw_headers = {
                        "User-Agent": data.get("userAgent", ""),
                        "Referer": data.get("referer", ""),
                        "Cookie": data.get("cookies", ""),
                    }
                    if any(not isinstance(value, str) or len(value) > 16384
                           for value in raw_headers.values()):
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Invalid request headers",
                        }))
                        continue
                    headers = raw_headers
                    # Clean up empty headers
                    headers = {k: v for k, v in headers.items() if v}

                    if message_type == "sharepoint-session":
                        from engine.sharepoint import _is_sharepoint_host
                        parsed = urlsplit(url)
                        host = (parsed.hostname or "").lower().rstrip(".")
                        path_low = (parsed.path or "").lower()
                        if (parsed.scheme.lower() != "https"
                                or not _is_sharepoint_host(host)
                                or not (path_low.endswith("/_layouts/15/stream.aspx") or "/:v:/" in path_low)
                                or not headers.get("Cookie")):
                            await websocket.send(json.dumps({
                                "status": "error",
                                "message": "Open a signed-in SharePoint recording page first.",
                            }))
                            continue
                        self.sharepoint_session_received.emit(url, headers)
                        await websocket.send(json.dumps({
                            "status": "ok",
                            "message": "SharePoint session sent to ANIMUSVAULT",
                        }))
                        continue

                    if message_type == "sharepoint-manifest":
                        from engine.sharepoint import is_videomanifest_url, clean_videomanifest_url
                        filename = data.get("filename", "")
                        total_size = data.get("totalBytes", 0)
                        if (not is_videomanifest_url(url)
                                or not isinstance(filename, str) or len(filename) > 2048
                                or isinstance(total_size, bool)
                                or not isinstance(total_size, int)
                                or total_size < 0 or total_size > 2**63 - 1):
                            await websocket.send(json.dumps({
                                "status": "error",
                                "message": "Invalid SharePoint video manifest.",
                            }))
                            continue
                        cleaned_url = clean_videomanifest_url(url)
                        self.sharepoint_manifest_received.emit(cleaned_url, headers, {
                            "filename": filename,
                            "total_size": total_size,
                        })
                        await websocket.send(json.dumps({
                            "status": "ok",
                            "message": "SharePoint video stream queued in ANIMUSVAULT",
                        }))
                        continue

                    if message_type == "download":
                        filename = data.get("filename", "")
                        mime_type = data.get("mimeType", "")
                        total_size = data.get("totalBytes", 0)
                        if (not isinstance(filename, str) or len(filename) > 2048
                                or not isinstance(mime_type, str) or len(mime_type) > 256
                                or isinstance(total_size, bool)
                                or not isinstance(total_size, int)
                                or total_size < 0 or total_size > 2**63 - 1):
                            await websocket.send(json.dumps({
                                "status": "error",
                                "message": "Invalid download metadata",
                            }))
                            continue
                        self.download_received.emit(url, headers, {
                            "filename": filename,
                            "mime_type": mime_type,
                            "total_size": total_size,
                        })
                    else:
                        self.link_received.emit(url, headers)
                    
                    logger.info("[BRIDGE] Received URL from extension: %s", redact_url(url))
                    
                    # Acknowledge receipt
                    await websocket.send(json.dumps({"status": "ok", "message": "Target received by ANIMUSVAULT"}))
                    
                except json.JSONDecodeError:
                    logger.error("[BRIDGE] Received invalid JSON from extension")
        except websockets.exceptions.ConnectionClosed:
            logger.debug("[BRIDGE] Extension connection closed")
        except Exception as e:
            logger.error("[BRIDGE] Extension handler error: %s", e)
        finally:
            self._active_connections = max(0, self._active_connections - 1)

    def _serialize_task(self, task) -> dict:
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

    def _handle_control_action(self, action: str, params: dict) -> dict:
        mgr = self._manager
        if mgr is None:
            return {"status": "error", "message": "DownloadManager is not attached to bridge."}
        from engine.downloader import _validate_url
        from engine.router import IntelligentAcquisitionRouter
        router = IntelligentAcquisitionRouter()

        try:
            if action == "status":
                with mgr._tasks_lock:
                    tasks = list(mgr.tasks.values())
                by_state: dict = {}
                for t in tasks:
                    st = t.state.name if hasattr(t.state, "name") else str(t.state)
                    by_state[st] = by_state.get(st, 0) + 1
                return {
                    "status": "ok",
                    "data": {
                        "active": mgr.get_active_count(),
                        "speed_bps": float(mgr.get_total_speed() if hasattr(mgr, "get_total_speed") else 0.0),
                        "total_tasks": len(tasks),
                        "by_state": by_state,
                        "manager_attached": True,
                        "bridge_running": True,
                    },
                }

            if action == "list_tasks":
                state_filter = str(params.get("state") or "").strip().upper()
                limit = max(1, min(1000, int(params.get("limit") or 50)))
                offset = max(0, int(params.get("offset") or 0))
                with mgr._tasks_lock:
                    items = [self._serialize_task(t) for t in mgr.tasks.values()]
                if state_filter:
                    items = [i for i in items if i["state"].upper() == state_filter]
                return {
                    "status": "ok",
                    "data": {
                        "total": len(items),
                        "offset": offset,
                        "limit": limit,
                        "source": "live_bridge",
                        "tasks": items[offset:offset + limit],
                    },
                }

            if action == "get_task":
                tid = str(params.get("task_id") or "")
                with mgr._tasks_lock:
                    task = mgr.tasks.get(tid)
                if task is None:
                    return {"status": "error", "message": f"Task not found: {tid}"}
                return {"status": "ok", "data": self._serialize_task(task)}

            if action == "create_task":
                url = str(params.get("url") or "").strip()
                is_magnet = url.lower().startswith("magnet:")
                if not url or (not is_magnet and not _validate_url(url)):
                    return {"status": "error", "message": "URL rejected by SSRF guard."}
                plan = router.plan(url, probe=False)
                if is_magnet and not plan.allowed:
                    return {"status": "error", "message": plan.error or "Invalid magnet URI."}
                allowed_engines = ("requests", "yt-dlp", "aria2")
                requested_eng = str(params.get("engine") or "").strip()
                if requested_eng and requested_eng in allowed_engines:
                    eng = requested_eng
                else:
                    eng = plan.selected_engine if plan.selected_engine in allowed_engines else "requests"
                tid = mgr.add_task(url, filename=params.get("filename"), engine=eng)
                mgr.start_task(tid)
                return {"status": "ok", "data": {"status": "queued", "task_id": tid, "engine": eng}}

            if action == "create_batch":
                urls = list(params.get("urls") or [])
                accepted, rejected = [], []
                allowed_engines = ("requests", "yt-dlp", "aria2")
                for raw_u in urls[:200]:
                    u = str(raw_u or "").strip()
                    is_mag = u.lower().startswith("magnet:")
                    if not u or (not is_mag and not _validate_url(u)):
                        rejected.append({"url": redact_url(u), "reason": "SSRF guard"})
                        continue
                    plan = router.plan(u, probe=False)
                    eng = plan.selected_engine if plan.selected_engine in allowed_engines else "requests"
                    tid = mgr.add_task(u, engine=eng)
                    mgr.start_task(tid)
                    accepted.append({"url": redact_url(u), "task_id": tid, "engine": eng})
                return {"status": "ok", "data": {"accepted": accepted, "rejected": rejected}}

            if action in ("pause_task", "resume_task", "cancel_task", "retry_task", "delete_task"):
                tid = str(params.get("task_id") or "")
                with mgr._tasks_lock:
                    if tid not in mgr.tasks:
                        return {"status": "error", "message": f"Task not found: {tid}"}
                if action == "pause_task":
                    mgr.pause_task(tid)
                elif action == "resume_task":
                    mgr.resume_task(tid)
                elif action == "cancel_task":
                    mgr.stop_task(tid)
                elif action == "retry_task":
                    mgr.start_task(tid)
                elif action == "delete_task":
                    mgr.remove_task(tid)
                state_after = ""
                with mgr._tasks_lock:
                    t_after = mgr.tasks.get(tid)
                    if t_after is not None:
                        state_after = t_after.state.name if hasattr(t_after.state, "name") else str(t_after.state)
                return {
                    "status": "ok",
                    "data": {"ok": True, "task_id": tid, "action": action, "state": state_after},
                }

            return {"status": "error", "message": f"Unsupported control action: {action}"}
        except Exception as exc:
            logger.warning("[BRIDGE] Control action '%s' failed: %s", action, exc)
            return {"status": "error", "message": str(exc)}

    def _write_info_file(self, info_path: str) -> None:
        """Atomically write {port, token} for native-host / IPC clients."""
        os.makedirs(os.path.dirname(info_path), exist_ok=True)
        temp_path = info_path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump({"port": self.port, "token": self._auth_token}, f)
        try:
            os.chmod(temp_path, 0o600)
        except OSError:
            pass
        os.replace(temp_path, info_path)
        self._info_path = info_path

    async def _serve(self):
        if self._info_path_override or self.port == 0 or self.port not in range(9898, 9910):
            port_range = [self.port]
        else:
            port_range = range(9898, 9910)

        for p in port_range:
            try:
                self.server = await websockets.serve(
                    self._handle_client, "127.0.0.1", p,
                    max_size=65536,  # P0: 64KB message size limit to prevent OOM
                )
                sock = self.server.sockets[0] if self.server.sockets else None
                self.port = int(sock.getsockname()[1]) if sock is not None else p
                logger.info("[BRIDGE] WebSocket server listening on ws://127.0.0.1:%s", self.port)
                
                # Write bridge info for IPC
                info_path = self._info_path_override or os.path.join(resolve_app_data_dir(), ".bridge_info")
                try:
                    self._write_info_file(info_path)
                except Exception as e:
                    logger.error("[BRIDGE] Failed to write .bridge_info: %s", e)
                    
                await self.server.wait_closed()
                self._remove_own_info_file()
                return  # If it bound successfully and later closed, we don't try other ports
            except OSError as e:
                if e.errno in (10048, 98):  # EADDRINUSE
                    logger.warning("[BRIDGE] Port %d is already in use. Trying next port...", p)
                else:
                    logger.error("[BRIDGE] Server failed: %s", e)
                    return
            except Exception as e:
                logger.error("[BRIDGE] Server failed to start: %s", e)
                return
                
        logger.error("[BRIDGE] Could not find an open port in range 9898-9909.")
            
    def run(self):
        """Runs in a separate QThread"""
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._serve())
        except Exception as e:
            if self._running:
                logger.error("[BRIDGE] Event loop error: %s", e)

    def stop(self):
        self._running = False
        if self.loop and self.loop.is_running():
            def close_server():
                if self.server:
                    self.server.close()
                else:
                    self.loop.stop()
            self.loop.call_soon_threadsafe(close_server)

    def _remove_own_info_file(self):
        """Remove the IPC file only after this bridge stops accepting clients."""
        info_path = self._info_path or os.path.join(resolve_app_data_dir(), ".bridge_info")
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                info = json.load(f)
            if secrets.compare_digest(str(info.get("token", "")), self._auth_token):
                os.remove(info_path)
        except (OSError, ValueError, TypeError):
            pass

