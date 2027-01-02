"""Transfer Engine Adapter interface and capability descriptor (Phase 3)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class EngineCapabilities:
    name: str
    protocols: Tuple[str, ...] = field(default_factory=tuple)
    supports_resume: bool = False
    supports_segments: bool = False
    supports_playlists: bool = False
    supports_subtitles: bool = False
    supports_torrents: bool = False
    available: bool = True
    unavailable_reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "protocols": list(self.protocols),
            "supports_resume": self.supports_resume,
            "supports_segments": self.supports_segments,
            "supports_playlists": self.supports_playlists,
            "supports_subtitles": self.supports_subtitles,
            "supports_torrents": self.supports_torrents,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
        }


class TransferEngineAdapter(ABC):
    """Stable contract implemented by every transfer engine adapter."""

    name: str = ""

    @abstractmethod
    def capabilities(self) -> EngineCapabilities:
        raise NotImplementedError

    @abstractmethod
    def can_handle(self, url: str, resource_kind: str = "", mime_type: str = "") -> Tuple[bool, int]:
        """Return ``(handled, confidence_score_0_100)``."""
        raise NotImplementedError

    def validate(self, url: str) -> Tuple[bool, str]:
        from engine.downloader import _validate_url
        if not url or not isinstance(url, str):
            return False, "Empty URL"
        if not _validate_url(url):
            return False, "URL rejected by SSRF guard"
        caps = self.capabilities()
        if not caps.available:
            return False, caps.unavailable_reason or f"Engine '{self.name}' is unavailable"
        return True, ""

    def prepare(self, url: str, **kwargs) -> Dict[str, Any]:
        """Return normalized transfer launch metadata after validation."""
        ok, err = self.validate(url)
        if not ok:
            raise ValueError(err)
        return {
            "engine": self.name,
            "url": url,
            "capabilities": self.capabilities().to_dict(),
            "options": dict(kwargs),
        }


__all__ = ["EngineCapabilities", "TransferEngineAdapter"]
