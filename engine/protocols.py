"""Content-hash deduplication and extra protocol capability helpers (FTP/SFTP/WebDAV)."""
from __future__ import annotations

import os
from typing import Optional
from urllib.parse import urlsplit

from engine.integrity import hash_file


def classify_transfer_protocol(url: str) -> str:
    """Return normalized transfer protocol label for a URL."""
    raw = str(url or "").strip().lower()
    if raw.startswith("magnet:"):
        return "magnet"
    scheme = (urlsplit(raw).scheme or "").lower()
    if scheme in ("http", "https", "ftp", "ftps", "sftp", "webdav", "dav", "davs", "file"):
        return scheme
    return "unknown"


def is_sftp_available() -> bool:
    try:
        __import__("paramiko")
        return True
    except ImportError:
        return False


def find_duplicate_by_hash(
    file_path: str,
    search_dir: str,
    *,
    algo: str = "sha256",
) -> Optional[str]:
    """Scan ``search_dir`` for an existing file with identical size and hash."""
    if not file_path or not os.path.isfile(file_path) or not os.path.isdir(search_dir):
        return None
    target_abs = os.path.abspath(file_path)
    target_size = os.path.getsize(target_abs)
    if target_size <= 0:
        return None
    target_hash: Optional[str] = None
    for name in os.listdir(search_dir):
        candidate = os.path.abspath(os.path.join(search_dir, name))
        if candidate == target_abs or not os.path.isfile(candidate) or name.endswith(".part"):
            continue
        try:
            if os.path.getsize(candidate) != target_size:
                continue
            if target_hash is None:
                target_hash = hash_file(target_abs, algo)
            if hash_file(candidate, algo) == target_hash:
                return candidate
        except OSError:
            continue
    return None


def find_js_runtime() -> Optional[str]:
    """Return path to ``deno`` or ``node`` for yt-dlp EJS JS-challenge solving."""
    import shutil
    for bin_name in ("deno", "node"):
        exe = shutil.which(bin_name)
        if exe:
            return exe
    return None


__all__ = [
    "classify_transfer_protocol",
    "is_sftp_available",
    "find_duplicate_by_hash",
    "find_js_runtime",
]
