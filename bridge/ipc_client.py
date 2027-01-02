"""Headless authenticated local IPC client for ANIMUSVAULT (zero PySide6 imports).

Communicates with ``ExtensionBridge`` over loopback WebSocket using HMAC-SHA256
challenge-response protocol v2 and the ``control`` verb (accepted ONLY when
WebSocket ``Origin`` is empty, so browser extensions retain least privilege).
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Dict, Optional

from bridge.bridge_protocol import client_handshake
from engine.paths import resolve_app_data_dir

ENV_BRIDGE_INFO = "ANIMUSVAULT_BRIDGE_INFO"


class BridgeUnavailableError(RuntimeError):
    """Raised when the desktop bridge is not running or cannot be reached."""


def default_bridge_info_path() -> str:
    override = os.environ.get(ENV_BRIDGE_INFO, "").strip()
    if override:
        return override
    return os.path.join(resolve_app_data_dir(), ".bridge_info")


def read_bridge_info(info_path: Optional[str] = None) -> Optional[dict]:
    """Read ``{port, token}`` from ``.bridge_info`` (honors ``ANIMUSVAULT_BRIDGE_INFO``)."""
    path = info_path or default_bridge_info_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if (
            isinstance(data, dict)
            and isinstance(data.get("port"), int)
            and 1 <= data["port"] <= 65535
            and isinstance(data.get("token"), str)
            and data["token"]
        ):
            return data
        return None
    except (OSError, ValueError):
        return None


class BridgeControlClient:
    """Synchronous facade over the authenticated loopback control channel."""

    def __init__(self, info_path: Optional[str] = None, timeout: float = 5.0) -> None:
        self.info_path = info_path
        self.timeout = float(timeout)

    def is_available(self) -> bool:
        return read_bridge_info(self.info_path) is not None

    async def _send_async(self, action: str, params: Dict[str, Any], info: dict) -> Dict[str, Any]:
        import websockets

        uri = f"ws://127.0.0.1:{info['port']}"
        async with websockets.connect(uri, open_timeout=min(3.0, self.timeout), close_timeout=2.0) as ws:
            auth = await asyncio.wait_for(client_handshake(ws, info["token"]), timeout=self.timeout)
            await ws.send(json.dumps({
                "type": "control",
                "auth": auth,
                "action": action,
                "params": params,
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=self.timeout)
            return json.loads(raw)

    def call(self, action: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Execute one authenticated control action against the running desktop bridge."""
        info = read_bridge_info(self.info_path)
        if not info:
            raise BridgeUnavailableError(
                "ANIMUSVAULT desktop app is not running; start ANIMUSVAULT to control live transfers."
            )
        try:
            reply = asyncio.run(self._send_async(action, dict(params or {}), info))
        except BridgeUnavailableError:
            raise
        except Exception as exc:
            raise BridgeUnavailableError(f"Could not reach ANIMUSVAULT bridge: {exc}") from exc
        if not isinstance(reply, dict):
            raise RuntimeError("Invalid response received from ANIMUSVAULT bridge.")
        if reply.get("status") != "ok":
            raise RuntimeError(str(reply.get("message") or f"Bridge rejected action '{action}'."))
        data = reply.get("data")
        return data if isinstance(data, dict) else reply


__all__ = [
    "ENV_BRIDGE_INFO",
    "BridgeUnavailableError",
    "default_bridge_info_path",
    "read_bridge_info",
    "BridgeControlClient",
]
