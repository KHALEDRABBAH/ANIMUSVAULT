"""
WebSocket bridge to receive URLs from Browser Extensions.
Listens on ws://127.0.0.1:9898

C7 fix: Generates a shared secret token on startup. Extensions must
send {"token": "<secret>", "url": "..."} for requests to be accepted.
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from typing import Optional

import websockets
from PySide6.QtCore import QThread, Signal
from app_brand import resolve_app_data_dir
from integrity import redact_url

logger = logging.getLogger(__name__)


class ExtensionBridge(QThread):
    # Signals to communicate with the main GUI thread
    link_received = Signal(str, dict)  # url, headers/metadata
    download_received = Signal(str, dict, dict)  # url, HTTP headers, Chrome download metadata
    sharepoint_session_received = Signal(str, dict)  # active SharePoint page + user-approved cookies
    sharepoint_manifest_received = Signal(str, dict, dict)  # view-only SharePoint DASH videomanifest
    
    def __init__(self, auth_token: str, port: int = 9898, parent=None):
        super().__init__(parent)
        self.port = port
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.server: Optional[websockets.WebSocketServer] = None
        self._running = True
        self._auth_token = auth_token
        self._info_path: Optional[str] = None
        self._rate_limit = 30  # Max messages per minute per connection
        logger.info("[BRIDGE] Extension bridge started with auth token")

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
        if origin and not (origin.startswith("chrome-extension://") or origin.startswith("moz-extension://") or origin.startswith("edge-extension://")):
            logger.warning("[SECURITY] Rejected WebSocket connection from untrusted origin: %s", origin)
            return
            
        request_path = getattr(request, "path", None) or path or "/"
        logger.info("[BRIDGE] Browser extension connected on %s", request_path)
        msg_times = []  # Rate limiting: track message timestamps
        try:
            async for message in websocket:
                try:
                    # Rate limiting: reject if too many messages in the last minute
                    now = time.monotonic()
                    msg_times = [t for t in msg_times if now - t < 60]
                    if len(msg_times) >= self._rate_limit:
                        logger.warning("[SECURITY] Rate limit exceeded for connection")
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Rate limit exceeded. Please wait."
                        }))
                        continue
                    msg_times.append(now)

                    data = json.loads(message)
                    if not isinstance(data, dict):
                        logger.warning("[BRIDGE] Rejected message — invalid schema")
                        continue

                    # C7: Validate auth token
                    token = data.get("token", "")
                    if not isinstance(token, str) or not secrets.compare_digest(token, self._auth_token):
                        logger.warning("[BRIDGE] Rejected message — invalid auth token")
                        await websocket.send(json.dumps({
                            "status": "error",
                            "message": "Invalid auth token"
                        }))
                        continue

                    message_type = data.get("type", "download")
                    if message_type == "ping":
                        await websocket.send(json.dumps({
                            "status": "ok",
                            "message": "ANIMUSVAULT bridge connected",
                        }))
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
                        from urllib.parse import urlsplit
                        parsed = urlsplit(url)
                        host = (parsed.hostname or "").lower().rstrip(".")
                        if (parsed.scheme.lower() != "https"
                                or not host.endswith(".sharepoint.com")
                                or host == "sharepoint.com"
                                or not parsed.path.lower().endswith("/_layouts/15/stream.aspx")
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
                        from sharepoint import is_videomanifest_url, clean_videomanifest_url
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

    async def _serve(self):
        import os
        port_range = range(9898, 9910)

        for p in port_range:
            try:
                self.server = await websockets.serve(
                    self._handle_client, "127.0.0.1", p,
                    max_size=65536,  # P0: 64KB message size limit to prevent OOM
                )
                self.port = p
                logger.info("[BRIDGE] WebSocket server listening on ws://127.0.0.1:%s", self.port)
                
                # Write bridge info for IPC
                save_dir = resolve_app_data_dir()
                os.makedirs(save_dir, exist_ok=True)
                info_path = os.path.join(save_dir, ".bridge_info")
                temp_path = info_path + ".tmp"
                try:
                    with open(temp_path, "w", encoding="utf-8") as f:
                        json.dump({"port": self.port, "token": self._auth_token}, f)
                    os.replace(temp_path, info_path)
                    self._info_path = info_path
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
        import os
        info_path = self._info_path or os.path.join(resolve_app_data_dir(), ".bridge_info")
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                info = json.load(f)
            if secrets.compare_digest(str(info.get("token", "")), self._auth_token):
                os.remove(info_path)
        except (OSError, ValueError, TypeError):
            pass

