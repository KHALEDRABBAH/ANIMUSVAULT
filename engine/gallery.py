"""Optional gallery-dl adapter for image galleries, albums, and comics."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from typing import Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

GALLERY_DOMAINS = (
    "pinterest.", "pin.it", "pixiv.net", "deviantart.com",
    "artstation.com", "imgur.com", "flickr.com", "tumblr.com",
    "danbooru.donmai.us", "gelbooru.com", "behance.net",
)


def is_gallery_dl_available() -> bool:
    try:
        __import__("gallery_dl")
        return True
    except ImportError:
        return shutil.which("gallery-dl") is not None


def is_likely_gallery_url(url: str) -> bool:
    """Return True when ``url`` belongs to a known image-gallery platform."""
    host = (urlsplit(str(url or "")).hostname or "").lower().removeprefix("www.")
    if not host:
        return False
    return any(dom in host for dom in GALLERY_DOMAINS)


def build_gallery_dl_command(
    url: str,
    save_dir: str,
    *,
    cookie_file: Optional[str] = None,
) -> list[str]:
    """Build a safe argument list (shell=False) invoking gallery-dl."""
    exe = shutil.which("gallery-dl")
    cmd = [exe] if exe else [sys.executable, "-m", "gallery_dl"]
    cmd.extend(["--dest", os.path.abspath(save_dir)])
    if cookie_file and os.path.isfile(cookie_file):
        cmd.extend(["--cookies", cookie_file])
    cmd.append(url)
    return cmd


def download_gallery(
    url: str,
    save_dir: str,
    *,
    cookie_header: str = "",
    timeout: int = 300,
) -> tuple[bool, str]:
    """Download an image gallery via gallery-dl (returns ``(ok, message)``)."""
    if not is_gallery_dl_available():
        return False, "gallery-dl is not installed. Run: pip install gallery-dl"
    from authentication.browser_session import temp_netscape_cookiefile
    os.makedirs(save_dir, exist_ok=True)
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    with temp_netscape_cookiefile(cookie_header, url) as cookie_path:
        cmd = build_gallery_dl_command(url, save_dir, cookie_file=cookie_path)
        try:
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=timeout,
                creationflags=creationflags,
            )
            if res.returncode == 0:
                return True, f"Gallery saved to {save_dir}"
            err = (res.stderr or res.stdout or "").strip().splitlines()
            return False, err[-1] if err else f"gallery-dl exited with code {res.returncode}"
        except Exception as exc:
            return False, str(exc)


__all__ = [
    "GALLERY_DOMAINS",
    "is_gallery_dl_available",
    "is_likely_gallery_url",
    "build_gallery_dl_command",
    "download_gallery",
]
