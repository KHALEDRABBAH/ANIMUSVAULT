"""HTTP/HTTPS multi-segment transfer engine adapter."""
from __future__ import annotations

from typing import Tuple
from urllib.parse import urlparse

from engine.adapters.base import EngineCapabilities, TransferEngineAdapter

_DIRECT_EXTS = (
    ".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".iso", ".exe", ".msi",
    ".dmg", ".apk", ".deb", ".rpm", ".pdf", ".docx", ".xlsx", ".pptx",
    ".csv", ".json", ".bin", ".mp4", ".mkv", ".webm", ".mp3", ".flac",
    ".wav", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".parquet",
)


class HttpEngineAdapter(TransferEngineAdapter):
    name = "requests"

    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            name=self.name,
            protocols=("http", "https"),
            supports_resume=True,
            supports_segments=True,
            supports_playlists=False,
            supports_subtitles=False,
            supports_torrents=False,
            available=True,
        )

    def can_handle(self, url: str, resource_kind: str = "", mime_type: str = "") -> Tuple[bool, int]:
        scheme = (urlparse(url).scheme or "").lower()
        if scheme not in ("http", "https"):
            return False, 0
        lower_path = (urlparse(url).path or "").lower()
        lower_mime = (mime_type or "").lower()
        if lower_mime and not lower_mime.startswith(("text/html", "application/xhtml")):
            if any(k in lower_mime for k in ("octet-stream", "zip", "pdf", "video/", "audio/", "image/")):
                return True, 90
        if lower_path.endswith(_DIRECT_EXTS):
            return True, 80
        if resource_kind in ("archive", "executable", "installer", "document", "dataset", "image"):
            return True, 82
        return True, 45
