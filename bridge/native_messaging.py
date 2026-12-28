"""Chrome / Edge Native Messaging host registration and framing utilities.

Allows the ANIMUSVAULT browser extension to wake up ANIMUSVAULT automatically
even when the desktop app is closed, without requiring manual token copying.
"""
from __future__ import annotations

import json
import os
import struct
import sys
from typing import BinaryIO, Iterable, Optional

from engine.paths import resolve_app_data_dir

NATIVE_HOST_NAME = "com.animusvault.downloader"


def encode_native_message(payload: dict) -> bytes:
    """Encode a dict into Chrome's 4-byte little-endian length-prefixed JSON frame."""
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return struct.pack("<I", len(body)) + body


def decode_native_message(stream: BinaryIO, max_bytes: int = 1024 * 1024) -> Optional[dict]:
    """Read one length-prefixed JSON message from a binary stream."""
    raw_len = stream.read(4)
    if not raw_len or len(raw_len) < 4:
        return None
    length = struct.unpack("<I", raw_len)[0]
    if length <= 0 or length > max_bytes:
        raise ValueError(f"Invalid native message length: {length}")
    body = stream.read(length)
    if len(body) < length:
        raise ValueError("Truncated native message body")
    data = json.loads(body.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Native message payload must be a JSON object")
    return data


def build_native_host_manifest(
    host_path: str,
    allowed_extension_ids: Optional[Iterable[str]] = None,
) -> dict:
    """Create a Chrome/Edge Native Messaging host manifest dictionary."""
    origins = []
    for ext_id in (allowed_extension_ids or []):
        clean = str(ext_id or "").strip()
        if clean:
            if not clean.startswith("chrome-extension://"):
                clean = f"chrome-extension://{clean}/"
            if not clean.endswith("/"):
                clean += "/"
            origins.append(clean)
    return {
        "name": NATIVE_HOST_NAME,
        "description": "ANIMUSVAULT Native Messaging Bridge",
        "path": os.path.abspath(host_path),
        "type": "stdio",
        "allowed_origins": origins,
    }


def register_windows_native_host(
    allowed_extension_ids: Iterable[str],
    app_dir: Optional[str] = None,
) -> tuple[bool, str]:
    """Write the native host launcher + manifest and register in HKCU (no admin required)."""
    if sys.platform != "win32":
        return False, "Windows Registry registration is only supported on Windows."

    origins = [str(eid).strip() for eid in allowed_extension_ids if str(eid).strip()]
    if not origins:
        return False, "Provide your unpacked Chrome/Edge extension ID from chrome://extensions."

    base_dir = os.path.abspath(app_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    data_dir = resolve_app_data_dir(local=True)
    host_dir = os.path.join(data_dir, "native_host")
    os.makedirs(host_dir, exist_ok=True)

    bat_path = os.path.join(host_dir, "animusvault_native_host.bat")
    native_py = os.path.join(base_dir, "bridge", "native_host.py")
    if not os.path.isfile(native_py):
        native_py = os.path.join(base_dir, "native_host.py")
    python_exe = sys.executable

    bat_content = f'@echo off\r\n"{python_exe}" "{native_py}"\r\n'
    with open(bat_path, "w", encoding="utf-8") as fh:
        fh.write(bat_content)

    manifest = build_native_host_manifest(bat_path, origins)
    manifest_path = os.path.join(host_dir, f"{NATIVE_HOST_NAME}.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    import winreg
    reg_paths = [
        rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
        rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
        rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{NATIVE_HOST_NAME}",
    ]
    for reg_path in reg_paths:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, manifest_path)

    return True, f"Native Messaging host registered at {manifest_path}"
