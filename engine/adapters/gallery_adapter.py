"""Image gallery transfer engine adapter (optional gallery-dl)."""
from __future__ import annotations

import importlib.util
import shutil
from typing import Tuple
from urllib.parse import urlparse

from engine.adapters.base import EngineCapabilities, TransferEngineAdapter

_GALLERY_HOSTS = (
    "imgur.com", "flickr.com", "deviantart.com", "artstation.com",
    "pixiv.net", "behance.net", "danbooru.donmai.us", "pinterest.com",
)


class GalleryEngineAdapter(TransferEngineAdapter):
    name = "gallery-dl"

    def capabilities(self) -> EngineCapabilities:
        ok = importlib.util.find_spec("gallery_dl") is not None or shutil.which("gallery-dl") is not None
        return EngineCapabilities(
            name=self.name,
            protocols=("http", "https"),
            supports_resume=True,
            supports_segments=False,
            supports_playlists=True,
            supports_subtitles=False,
            supports_torrents=False,
            available=ok,
            unavailable_reason="" if ok else "gallery-dl is not installed",
        )

    def can_handle(self, url: str, resource_kind: str = "", mime_type: str = "") -> Tuple[bool, int]:
        parsed = urlparse(url)
        if (parsed.scheme or "").lower() not in ("http", "https"):
            return False, 0
        host = (parsed.hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in _GALLERY_HOSTS):
            return True, 88
        return False, 0
