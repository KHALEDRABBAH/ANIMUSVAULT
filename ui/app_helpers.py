"""Pure utility helpers shared by the GUI shell."""

from __future__ import annotations

import ctypes
import hashlib
import os
import sys


def _url_basename(url: str) -> str:
    """Best-effort filename from a URL (universal input display)."""
    try:
        from urllib.parse import urlparse, unquote
        return unquote(os.path.basename(urlparse(url).path))
    except Exception:
        return ""


def _clipboard_fingerprint(text: str) -> tuple[int, bytes]:
    """Return a bounded deduplication key without retaining clipboard text."""
    text = text or ""
    sample = text[:256 * 1024]
    digest = hashlib.blake2s(sample.encode("utf-8", errors="replace"), digest_size=16).digest()
    return len(text), digest


def resource_path(relative_path):
    """Get absolute path to resource, works for dev and PyInstaller."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative_path)


def enable_dark_titlebar(hwnd):
    """Force dark title bar on Windows 10/11."""
    try:
        DWMWA = 20
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA, ctypes.byref(ctypes.c_int(1)), ctypes.sizeof(ctypes.c_int))
    except Exception:
        pass


def get_file_category(filename):
    """Classify a file into a category based on extension."""
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if ext in ('mp4', 'mkv', 'avi', 'mov', 'webm', 'wmv', 'flv', 'ts'):
        return 'videos'
    if ext in ('mp3', 'wav', 'flac', 'm4a', 'aac', 'ogg', 'wma'):
        return 'music'
    if ext in ('pdf', 'doc', 'docx', 'txt', 'epub', 'pptx', 'xlsx', 'csv', 'rtf'):
        return 'documents'
    if ext in ('zip', 'rar', '7z', 'tar', 'gz', 'bz2', 'xz'):
        return 'compressed'
    if ext in ('exe', 'msi', 'bin', 'sh', 'dmg', 'deb', 'rpm', 'apk'):
        return 'programs'
    return 'others'


def get_auto_save_dir(filename, db=None):
    """Return the appropriate user directory for a file type.
    If db is provided, checks user-configured category directories first."""
    cat = get_file_category(filename)
    # Check user-configured custom directories first
    if db and db.get_setting("use_category_dirs", False):
        custom = db.get_setting(f"dir_{cat}", "")
        if custom and os.path.isdir(custom):
            return custom
    if db:
        default_dir = db.get_setting("download_dir") or db.get_setting("save_dir")
        if default_dir and os.path.isdir(default_dir):
            return default_dir
    home = os.path.expanduser('~')
    dirs = {
        'videos': os.path.join(home, 'Videos'),
        'music': os.path.join(home, 'Music'),
        'documents': os.path.join(home, 'Documents'),
        'compressed': os.path.join(home, 'Downloads', 'Compressed'),
        'programs': os.path.join(home, 'Downloads', 'Programs'),
        'others': os.path.join(home, 'Downloads', 'Others')
    }
    d = dirs.get(cat, os.path.join(home, 'Downloads'))
    os.makedirs(d, exist_ok=True)
    return d


def pick_task_url(res) -> str:
    """Pick the right URL for the download engine.

    For yt-dlp we normally hand back the original page URL so yt-dlp can run
    its own extraction. If the resolver rewrote a blocked site (e.g. Spotify),
    direct_url holds the working replacement URL.
    """
    if res.engine == "yt-dlp":
        if res.original_url != res.direct_url and "spotify.com" in res.original_url:
            return res.direct_url
        return res.original_url
    return res.direct_url


def parse_cookie_dict(hdrs: dict | None) -> dict:
    """Parse a Cookie header dict into a plain {name: value} mapping."""
    cookies = {}
    if not hdrs:
        return cookies
    raw = next((v for k, v in hdrs.items() if k.lower() == "cookie"), "")
    for part in (raw or "").split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


def playlist_index(video, fallback: int = 1) -> int:
    """Extract a 1-based playlist index from a resolved item's metadata."""
    try:
        return max(1, int((getattr(video, "metadata", {}) or {}).get("playlist_index", fallback)))
    except (TypeError, ValueError):
        return fallback


__all__ = ["_url_basename", "_clipboard_fingerprint", "resource_path", "enable_dark_titlebar", "get_file_category", "get_auto_save_dir", "pick_task_url", "parse_cookie_dict", "playlist_index"]
