"""HLS / DASH adaptive stream adapter (N_m3u8DL-RE with yt-dlp/FFmpeg fallback)."""
from __future__ import annotations

import shutil
from typing import Tuple
from urllib.parse import urlparse

from engine.adapters.base import EngineCapabilities, TransferEngineAdapter


class StreamEngineAdapter(TransferEngineAdapter):
    name = "stream"

    def capabilities(self) -> EngineCapabilities:
        has_re = shutil.which("N_m3u8DL-RE") is not None
        has_ffmpeg = shutil.which("ffmpeg") is not None
        available = has_re or has_ffmpeg
        reason = "" if available else "Neither N_m3u8DL-RE nor ffmpeg is installed"
        return EngineCapabilities(
            name=self.name,
            protocols=("http", "https"),
            supports_resume=has_re,
            supports_segments=True,
            supports_playlists=True,
            supports_subtitles=True,
            supports_torrents=False,
            available=available,
            unavailable_reason=reason,
        )

    def can_handle(self, url: str, resource_kind: str = "", mime_type: str = "") -> Tuple[bool, int]:
        parsed = urlparse(url)
        if (parsed.scheme or "").lower() not in ("http", "https"):
            return False, 0
        path = (parsed.path or "").lower()
        mime = (mime_type or "").lower()
        if path.endswith((".m3u8", ".mpd")) or any(
            m in mime for m in ("mpegurl", "dash+xml")
        ) or resource_kind == "media_manifest":
            return True, 96
        return False, 0
