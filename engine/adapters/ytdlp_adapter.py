"""yt-dlp media & social platform transfer engine adapter."""
from __future__ import annotations

import importlib.util
import shutil
from typing import Tuple
from urllib.parse import urlparse

from engine.adapters.base import EngineCapabilities, TransferEngineAdapter

_MEDIA_HOSTS = (
    "youtube.com", "youtu.be", "music.youtube.com", "vimeo.com",
    "dailymotion.com", "tiktok.com", "instagram.com", "facebook.com",
    "fb.watch", "twitter.com", "x.com", "reddit.com", "twitch.tv",
    "soundcloud.com", "bilibili.com", "rumble.com", "udemy.com",
)


class YtDlpEngineAdapter(TransferEngineAdapter):
    name = "yt-dlp"

    def _is_available(self) -> Tuple[bool, str]:
        if importlib.util.find_spec("yt_dlp") is not None or shutil.which("yt-dlp"):
            return True, ""
        return False, "yt-dlp is not installed"

    def capabilities(self) -> EngineCapabilities:
        ok, reason = self._is_available()
        return EngineCapabilities(
            name=self.name,
            protocols=("http", "https"),
            supports_resume=True,
            supports_segments=True,
            supports_playlists=True,
            supports_subtitles=True,
            supports_torrents=False,
            available=ok,
            unavailable_reason=reason,
        )

    def can_handle(self, url: str, resource_kind: str = "", mime_type: str = "") -> Tuple[bool, int]:
        parsed = urlparse(url)
        if (parsed.scheme or "").lower() not in ("http", "https"):
            return False, 0
        host = (parsed.hostname or "").lower()
        if any(host == h or host.endswith("." + h) for h in _MEDIA_HOSTS):
            return True, 95
        if resource_kind in ("video", "audio") and "text/html" in (mime_type or "").lower():
            return True, 85
        if resource_kind == "media_manifest":
            return True, 75
        return False, 0
