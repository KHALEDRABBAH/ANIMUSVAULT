"""Intelligent Acquisition Router & Universal Resource Inspector (Phases 3 & 5).

Evaluates a URL using canonical SSRF validation, provider detection, optional
safe HTTP HEAD probing (``allow_redirects=False``), and adapter capabilities
to return a transparent ``AcquisitionPlan`` separating verified fields from
estimated fields.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse

import requests

from engine.adapters.registry import AdapterRegistry, default_adapter_registry
from engine.downloader import _validate_url
from engine.integrity import redact_url
from engine.utils import sanitize_filename

logger = logging.getLogger(__name__)

_PROVIDER_RULES = [
    ("sharepoint", ("sharepoint.com",)),
    ("onedrive", ("1drv.ms", "onedrive.live.com")),
    ("google_drive", ("drive.google.com", "docs.google.com")),
    ("dropbox", ("dropbox.com", "dl.dropboxusercontent.com")),
    ("github", ("github.com", "raw.githubusercontent.com", "objects.githubusercontent.com")),
    ("huggingface", ("huggingface.co",)),
    ("gofile", ("gofile.io",)),
    ("youtube", ("youtube.com", "youtu.be", "music.youtube.com")),
    ("instagram", ("instagram.com",)),
    ("facebook", ("facebook.com", "fb.watch")),
    ("tiktok", ("tiktok.com",)),
    ("twitter_x", ("twitter.com", "x.com")),
    ("vimeo", ("vimeo.com",)),
    ("reddit", ("reddit.com",)),
    ("twitch", ("twitch.tv",)),
    ("soundcloud", ("soundcloud.com",)),
]

_AUTH_LIKELY_PROVIDERS = frozenset({"sharepoint", "onedrive", "google_drive"})


@dataclass
class AcquisitionPlan:
    url: str
    canonical_url: str
    selected_engine: str
    fallback_engines: List[str] = field(default_factory=list)
    resource_kind: str = "unknown"
    provider: str = "generic"
    filename: str = ""
    mime_type: str = ""
    auth_required: Optional[bool] = None
    estimated_size: int = 0
    supports_range: Optional[bool] = None
    recommended_segments: int = 4
    reasons: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    verified_fields: List[str] = field(default_factory=list)
    estimated_fields: List[str] = field(default_factory=list)
    allowed: bool = True
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": redact_url(self.url),
            "canonical_url": redact_url(self.canonical_url),
            "allowed": self.allowed,
            "error": self.error,
            "selected_engine": self.selected_engine,
            "fallback_engines": list(self.fallback_engines),
            "resource_kind": self.resource_kind,
            "provider": self.provider,
            "filename": self.filename,
            "mime_type": self.mime_type,
            "auth_required": self.auth_required,
            "estimated_size": self.estimated_size,
            "supports_range": self.supports_range,
            "recommended_segments": self.recommended_segments,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "verified_fields": sorted(set(self.verified_fields)),
            "estimated_fields": sorted(set(self.estimated_fields)),
        }


def _detect_provider(url: str) -> str:
    lower = (url or "").strip().lower()
    if lower.startswith("magnet:"):
        return "bittorrent"
    host = (urlparse(url).hostname or "").lower()
    for name, domains in _PROVIDER_RULES:
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    return "generic"


def _infer_filename_from_url(url: str) -> str:
    parsed = urlparse(url)
    base = unquote(os.path.basename(parsed.path or "")).strip()
    if base and "." in base and len(base) <= 180:
        return sanitize_filename(base)
    return ""


def _infer_kind_from_signals(url: str, mime_type: str, provider: str) -> str:
    lower_url = url.lower()
    lower_mime = (mime_type or "").lower()
    if lower_url.startswith("magnet:") or lower_url.endswith((".torrent", ".metalink", ".meta4")):
        return "torrent"
    if ".m3u8" in lower_url or ".mpd" in lower_url or "mpegurl" in lower_mime or "dash+xml" in lower_mime:
        return "media_manifest"
    if lower_mime.startswith("video/"):
        return "video"
    if lower_mime.startswith("audio/"):
        return "audio"
    if lower_mime.startswith("image/"):
        return "image"
    if "pdf" in lower_mime or "officedocument" in lower_mime:
        return "document"
    if any(k in lower_mime for k in ("zip", "gzip", "tar", "x-7z", "x-rar")):
        return "archive"
    if provider in ("youtube", "tiktok", "vimeo", "twitch", "instagram", "facebook", "twitter_x"):
        return "video"
    if provider == "soundcloud":
        return "audio"
    path = (urlparse(url).path or "").lower()
    if path.endswith((".mp4", ".mkv", ".webm", ".mov", ".avi")):
        return "video"
    if path.endswith((".mp3", ".flac", ".wav", ".m4a", ".ogg", ".opus")):
        return "audio"
    if path.endswith((".zip", ".rar", ".7z", ".tar", ".gz", ".xz")):
        return "archive"
    if path.endswith((".pdf", ".docx", ".xlsx", ".pptx", ".epub")):
        return "document"
    if path.endswith((".exe", ".msi", ".dmg", ".apk", ".deb", ".rpm")):
        return "executable"
    if path.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
        return "image"
    return "unknown"


def _parse_cd_filename(header_val: str) -> str:
    if not header_val:
        return ""
    m_star = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", header_val, re.I)
    if m_star:
        return sanitize_filename(unquote(m_star.group(1).strip().strip('"')))
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', header_val, re.I)
    if m:
        return sanitize_filename(m.group(1).strip())
    return ""


class IntelligentAcquisitionRouter:
    """Selects and explains the best available transfer engine for a resource URL."""

    def __init__(self, registry: Optional[AdapterRegistry] = None) -> None:
        self.registry = registry or default_adapter_registry()

    def _safe_head_probe(self, url: str, timeout: float = 5.0) -> Dict[str, Any]:
        """Perform up to 3 redirect-checked HEAD hops without ever bypassing SSRF validation."""
        current = url
        for _ in range(4):
            if not _validate_url(current):
                return {"error": "Redirect target rejected by SSRF guard"}
            resp = requests.head(current, allow_redirects=False, timeout=timeout)
            try:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("Location", "")
                    if not loc:
                        break
                    from urllib.parse import urljoin
                    next_url = urljoin(current, loc)
                    if not _validate_url(next_url):
                        return {"error": "Redirect target rejected by SSRF guard"}
                    current = next_url
                    continue
                size_str = resp.headers.get("Content-Length", "")
                size = int(size_str) if size_str.isdigit() else 0
                return {
                    "final_url": current,
                    "status_code": resp.status_code,
                    "mime_type": (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower(),
                    "size": size,
                    "accept_ranges": "bytes" in (resp.headers.get("Accept-Ranges") or "").lower(),
                    "filename": _parse_cd_filename(resp.headers.get("Content-Disposition") or ""),
                    "etag": (resp.headers.get("ETag") or "").strip(),
                    "last_modified": (resp.headers.get("Last-Modified") or "").strip(),
                }
            finally:
                resp.close()
        return {"error": "Too many redirects during probe"}

    def plan(self, url: str, *, probe: bool = False, timeout: float = 5.0) -> AcquisitionPlan:
        raw = (url or "").strip()
        if not raw:
            return AcquisitionPlan(
                url="", canonical_url="", selected_engine="", allowed=False,
                error="Empty URL", warnings=["No URL supplied."],
            )

        is_magnet = raw.lower().startswith("magnet:")
        if is_magnet:
            aria = self.registry.get("aria2")
            ok, err = (aria.validate(raw) if aria else (False, "aria2 adapter missing"))
            return AcquisitionPlan(
                url=raw,
                canonical_url=raw,
                selected_engine="aria2",
                fallback_engines=[],
                resource_kind="torrent",
                provider="bittorrent",
                auth_required=False,
                recommended_segments=1,
                reasons=["Magnet URI requires BitTorrent engine (aria2)."],
                warnings=[] if ok else [err],
                verified_fields=["provider", "resource_kind"],
                estimated_fields=[],
                allowed=True if "xt=urn:" in raw.lower() else False,
                error="" if "xt=urn:" in raw.lower() else err,
            )

        if not _validate_url(raw):
            return AcquisitionPlan(
                url=raw, canonical_url=raw, selected_engine="", allowed=False,
                error="URL rejected by SSRF guard",
                warnings=["Only public http/https URLs (or magnet URIs) are allowed."],
            )

        provider = _detect_provider(raw)
        verified: List[str] = ["url", "provider"]
        estimated: List[str] = []
        warnings: List[str] = []
        reasons: List[str] = []

        mime_type = ""
        size = 0
        supports_range: Optional[bool] = None
        filename = _infer_filename_from_url(raw)
        if filename:
            estimated.append("filename")
        canonical_url = raw
        auth_required: Optional[bool] = True if provider in _AUTH_LIKELY_PROVIDERS else None
        if auth_required is True:
            estimated.append("auth_required")
            reasons.append(f"Provider '{provider}' frequently requires authenticated browser cookies or session handoff.")

        if probe:
            try:
                info = self._safe_head_probe(raw, timeout=timeout)
                if "error" in info:
                    warnings.append(info["error"])
                else:
                    canonical_url = info.get("final_url") or raw
                    status = info.get("status_code", 0)
                    if status in (401, 403):
                        auth_required = True
                        verified.append("auth_required")
                        warnings.append(f"Server returned HTTP {status}; authentication or headers may be required.")
                    elif 200 <= status < 300:
                        auth_required = False
                        verified.append("auth_required")
                    if info.get("mime_type"):
                        mime_type = info["mime_type"]
                        verified.append("mime_type")
                    if info.get("size", 0) > 0:
                        size = info["size"]
                        verified.append("estimated_size")
                    if "accept_ranges" in info:
                        supports_range = bool(info["accept_ranges"])
                        verified.append("supports_range")
                    if info.get("filename"):
                        filename = info["filename"]
                        verified.append("filename")
                        if "filename" in estimated:
                            estimated.remove("filename")
            except Exception as exc:
                warnings.append(f"HEAD probe skipped: {exc}")

        kind = _infer_kind_from_signals(canonical_url, mime_type, provider)
        if "mime_type" in verified and kind != "unknown":
            verified.append("resource_kind")
        elif kind != "unknown":
            estimated.append("resource_kind")

        ranked = self.registry.rank_adapters(canonical_url, resource_kind=kind, mime_type=mime_type)
        if not ranked:
            ranked_all = self.registry.rank_adapters(
                canonical_url, resource_kind=kind, mime_type=mime_type, include_unavailable=True
            )
            if ranked_all:
                top_adapter = ranked_all[0][0]
                warnings.append(f"Best adapter '{top_adapter.name}' is unavailable: {top_adapter.capabilities().unavailable_reason}")
            selected = "requests"
            fallbacks: List[str] = []
            reasons.append("Defaulted to HTTP adapter ('requests').")
        else:
            selected = ranked[0][0].name
            fallbacks = [a.name for a, _ in ranked[1:]]
            reasons.append(f"Selected '{selected}' (confidence {ranked[0][1]}/100) for kind='{kind}', provider='{provider}'.")

        # Conservative segment recommendation based on known size & range support
        if selected != "requests" or supports_range is False:
            rec_segments = 1
        elif size >= 50 * 1024 * 1024:
            rec_segments = 8
        elif size >= 5 * 1024 * 1024:
            rec_segments = 4
        else:
            rec_segments = 2

        return AcquisitionPlan(
            url=raw,
            canonical_url=canonical_url,
            selected_engine=selected,
            fallback_engines=fallbacks,
            resource_kind=kind,
            provider=provider,
            filename=filename,
            mime_type=mime_type,
            auth_required=auth_required,
            estimated_size=size,
            supports_range=supports_range,
            recommended_segments=rec_segments,
            reasons=reasons,
            warnings=warnings,
            verified_fields=verified,
            estimated_fields=estimated,
            allowed=True,
        )

    def inspect_resource(self, url: str, *, probe: bool = True, timeout: float = 5.0) -> Dict[str, Any]:
        """Universal Resource Inspector payload shared by UI, CLI, MCP, and REST API."""
        plan = self.plan(url, probe=probe, timeout=timeout)
        return plan.to_dict()


__all__ = ["AcquisitionPlan", "IntelligentAcquisitionRouter"]
