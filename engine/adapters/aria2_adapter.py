"""aria2 BitTorrent / Magnet / Metalink transfer engine adapter."""
from __future__ import annotations

import shutil
from typing import Tuple
from urllib.parse import urlparse

from engine.adapters.base import EngineCapabilities, TransferEngineAdapter


class Aria2EngineAdapter(TransferEngineAdapter):
    name = "aria2"

    def _is_available(self) -> Tuple[bool, str]:
        if shutil.which("aria2c"):
            return True, ""
        return False, "aria2c binary not found in PATH"

    def capabilities(self) -> EngineCapabilities:
        ok, reason = self._is_available()
        return EngineCapabilities(
            name=self.name,
            protocols=("magnet", "torrent", "metalink", "http", "https", "ftp"),
            supports_resume=True,
            supports_segments=True,
            supports_playlists=False,
            supports_subtitles=False,
            supports_torrents=True,
            available=ok,
            unavailable_reason=reason,
        )

    def can_handle(self, url: str, resource_kind: str = "", mime_type: str = "") -> Tuple[bool, int]:
        lower = (url or "").strip().lower()
        path = (urlparse(url).path or "").lower()
        if lower.startswith("magnet:") or path.endswith((".torrent", ".metalink", ".meta4")):
            return True, 100
        if "bittorrent" in (mime_type or "").lower() or "metalink" in (mime_type or "").lower():
            return True, 98
        return False, 0

    def validate(self, url: str) -> Tuple[bool, str]:
        lower = (url or "").strip().lower()
        if lower.startswith("magnet:"):
            if "xt=urn:btih:" in lower or "xt=urn:btmh:" in lower:
                caps = self.capabilities()
                if not caps.available:
                    return False, caps.unavailable_reason
                return True, ""
            return False, "Invalid magnet URI (missing xt=urn:btih/btmh)"
        return super().validate(url)
