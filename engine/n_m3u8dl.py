"""Optional N_m3u8DL-RE sidecar integration for fast HLS/DASH & live streams."""
from __future__ import annotations

import os
import shutil
from typing import Optional
from urllib.parse import urlsplit

from engine.paths import resolve_app_data_dir


def is_stream_manifest(url: str) -> bool:
    """Return True if ``url`` points to an HLS (.m3u8) or DASH (.mpd) manifest."""
    if not url:
        return False
    path = (urlsplit(url).path or "").lower()
    return path.endswith(".m3u8") or path.endswith(".mpd") or "videomanifest" in path


def find_n_m3u8dl() -> Optional[str]:
    """Locate ``N_m3u8DL-RE`` in PATH or app-data ``bin/`` directory."""
    exe = shutil.which("N_m3u8DL-RE")
    if exe:
        return exe
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = [
        os.path.join(repo_root, "bin", "N_m3u8DL-RE.exe"),
        os.path.join(resolve_app_data_dir(local=True), "bin", "N_m3u8DL-RE.exe"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def build_n_m3u8dl_command(
    executable: str,
    url: str,
    save_dir: str,
    save_name: str,
    *,
    headers: Optional[dict] = None,
    threads: int = 16,
    ffmpeg_path: Optional[str] = None,
) -> list[str]:
    """Build a safe argument list (shell=False) for N_m3u8DL-RE."""
    cmd = [
        executable,
        url,
        "--save-dir", save_dir,
        "--save-name", save_name,
        "--thread-count", str(max(1, min(32, int(threads)))),
        "--auto-select",
        "--no-ansi-color",
    ]
    if ffmpeg_path and os.path.isfile(ffmpeg_path):
        cmd.extend(["--ffmpeg-binary-path", ffmpeg_path])
    for key, val in (headers or {}).items():
        if isinstance(key, str) and isinstance(val, str) and key.lower() in {"user-agent", "referer", "cookie"}:
            cmd.extend(["--header", f"{key}: {val}"])
    return cmd


__all__ = ["is_stream_manifest", "find_n_m3u8dl", "build_n_m3u8dl_command"]
