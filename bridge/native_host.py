"""Standalone Chrome/Edge Native Messaging stdio host for ANIMUSVAULT.

Reads one length-prefixed JSON payload from stdin, ensures ANIMUSVAULT is
running (launching main.py/ANIMUSVAULT.exe if needed), forwards the payload to
the local authenticated WebSocket bridge using `.bridge_info`, and replies over
stdout.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from ui.app_brand import resolve_app_data_dir
from bridge.bridge_protocol import client_handshake
from bridge.native_messaging import decode_native_message, encode_native_message


def _read_bridge_info() -> dict | None:
    info_path = os.path.join(resolve_app_data_dir(), ".bridge_info")
    if not os.path.isfile(info_path):
        return None
    try:
        with open(info_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and data.get("port") and data.get("token"):
            return data
    except (OSError, ValueError):
        return None
    return None


def _launch_app() -> None:
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    exe = os.path.join(app_dir, "ANIMUSVAULT.exe")
    creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    if os.path.isfile(exe):
        subprocess.Popen([exe], cwd=app_dir, creationflags=creationflags)
    else:
        pyw = sys.executable.replace("python.exe", "pythonw.exe")
        runner = pyw if os.path.isfile(pyw) else sys.executable
        subprocess.Popen([runner, os.path.join(app_dir, "main.py")], cwd=app_dir, creationflags=creationflags)


async def _forward(payload: dict, info: dict) -> dict:
    import websockets
    async with websockets.connect(f"ws://127.0.0.1:{info['port']}", open_timeout=3) as ws:
        # Challenge-response: prove token knowledge, never send the token.
        auth = await asyncio.wait_for(client_handshake(ws, info["token"]), timeout=5)
        msg = dict(payload)
        msg.pop("token", None)
        msg["auth"] = auth
        await ws.send(json.dumps(msg))
        raw = await asyncio.wait_for(ws.recv(), timeout=5)
        return json.loads(raw)


def main() -> None:
    try:
        payload = decode_native_message(sys.stdin.buffer)
        if not payload:
            return
        info = _read_bridge_info()
        if not info:
            _launch_app()
            for _ in range(30):
                time.sleep(0.5)
                info = _read_bridge_info()
                if info:
                    break
        if not info:
            reply = {"status": "error", "message": "ANIMUSVAULT did not start in time."}
        else:
            try:
                reply = asyncio.run(_forward(payload, info))
            except Exception:
                _launch_app()
                time.sleep(2.5)
                info = _read_bridge_info() or info
                reply = asyncio.run(_forward(payload, info))
    except Exception as exc:
        reply = {"status": "error", "message": str(exc)}

    sys.stdout.buffer.write(encode_native_message(reply))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
