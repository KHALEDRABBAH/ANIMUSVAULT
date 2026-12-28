"""Batch URL pattern expansion and JDownloader-style LinkGrabber parsing."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, List, Optional
from urllib.parse import unquote, urlsplit

MAX_BATCH_EXPANSION = 500

# Matches numeric `[001-050]`, `[1-10:2]`, or single-letter `[a-f]` patterns.
_NUM_RANGE_RE = re.compile(r"\[(\d+)-(\d+)(?::(\d+))?\]")
_ALPHA_RANGE_RE = re.compile(r"\[([a-zA-Z])-([a-zA-Z])\]")

# Extracts http/https/magnet URLs from arbitrary pasted text, preserving `[start-end]` batch ranges.
_URL_EXTRACT_RE = re.compile(
    r"(?:https?://(?:[^\s<>\"'`)\[\]]|\[[a-zA-Z0-9:-]+\])+|magnet:\?[^\s<>\"'`)\]]+)",
    re.IGNORECASE,
)

_EXT_GROUPS = {
    "videos": frozenset({"mp4", "mkv", "avi", "mov", "webm", "wmv", "flv", "ts", "m3u8", "mpd"}),
    "music": frozenset({"mp3", "flac", "wav", "m4a", "aac", "ogg", "opus", "wma"}),
    "compressed": frozenset({"zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso"}),
    "documents": frozenset({"pdf", "doc", "docx", "txt", "epub", "pptx", "xlsx", "csv", "srt"}),
    "programs": frozenset({"exe", "msi", "apk", "dmg", "deb", "rpm", "sh", "bin"}),
    "images": frozenset({"jpg", "jpeg", "png", "webp", "gif", "bmp", "svg", "avif"}),
}


@dataclass(frozen=True)
class GrabbedLink:
    url: str
    domain: str
    filename: str
    category: str
    package: str


def has_batch_pattern(url: str) -> bool:
    """Return True if ``url`` contains a supported ``[start-end]`` range token."""
    return bool(_NUM_RANGE_RE.search(url or "") or _ALPHA_RANGE_RE.search(url or ""))


def expand_batch_pattern(url: str, max_items: int = MAX_BATCH_EXPANSION) -> List[str]:
    """Expand one numeric or alphabetic bracket range in a URL.

    Examples:
        ``https://example.org/img_[001-005].jpg`` -> 5 zero-padded URLs
        ``https://example.org/p_[0-10:2].png`` -> 0, 2, 4, 6, 8, 10
        ``https://example.org/part_[a-c].zip`` -> part_a, part_b, part_c
    """
    raw = str(url or "").strip()
    if not raw:
        return []
    cap = max(1, min(int(max_items), 2000))

    match = _NUM_RANGE_RE.search(raw)
    if match:
        s_str, e_str, step_str = match.group(1), match.group(2), match.group(3)
        start, end = int(s_str), int(e_str)
        step = int(step_str) if step_str else 1
        if step <= 0:
            raise ValueError("Batch pattern step must be positive.")
        if end < start:
            raise ValueError("Batch pattern end must be >= start.")
        width = len(s_str) if s_str.startswith("0") and len(s_str) > 1 else 0
        count = ((end - start) // step) + 1
        if count > cap:
            raise ValueError(f"Batch pattern expands to {count} URLs (limit: {cap}).")
        prefix, suffix = raw[: match.start()], raw[match.end() :]
        return [
            f"{prefix}{val:0{width}d}{suffix}" if width else f"{prefix}{val}{suffix}"
            for val in range(start, end + 1, step)
        ]

    amatch = _ALPHA_RANGE_RE.search(raw)
    if amatch:
        c_start, c_end = amatch.group(1), amatch.group(2)
        if c_start.islower() != c_end.islower():
            raise ValueError("Alphabetic batch bounds must have the same case.")
        o_start, o_end = ord(c_start), ord(c_end)
        if o_end < o_start:
            raise ValueError("Batch pattern end must be >= start.")
        count = o_end - o_start + 1
        if count > cap:
            raise ValueError(f"Batch pattern expands to {count} URLs (limit: {cap}).")
        prefix, suffix = raw[: amatch.start()], raw[amatch.end() :]
        return [f"{prefix}{chr(code)}{suffix}" for code in range(o_start, o_end + 1)]

    return [raw]


def _classify_link(url: str) -> tuple[str, str, str]:
    if url.lower().startswith("magnet:"):
        return "magnet", "Magnet Link", "torrents"
    parsed = urlsplit(url)
    host = (parsed.hostname or "unknown").lower().removeprefix("www.")
    name = unquote(parsed.path.rsplit("/", 1)[-1]) or host
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext == "torrent":
        return host, name, "torrents"
    for cat, exts in _EXT_GROUPS.items():
        if ext in exts:
            return host, name, cat
    if any(k in host for k in ("youtube.", "youtu.be", "tiktok.", "instagram.", "facebook.", "vimeo.", "twitch.")):
        return host, name, "videos"
    return host, name, "others"


def extract_links_from_text(
    text: str,
    *,
    regex_filter: str = "",
    expand_patterns: bool = True,
    max_items: int = MAX_BATCH_EXPANSION,
) -> List[GrabbedLink]:
    """Extract, optionally expand, deduplicate, and classify links from raw text."""
    if not text:
        return []
    pattern: Optional[re.Pattern] = None
    if regex_filter.strip():
        pattern = re.compile(regex_filter.strip(), re.IGNORECASE)

    seen: set[str] = set()
    results: List[GrabbedLink] = []
    for raw_match in _URL_EXTRACT_RE.findall(text):
        cleaned = raw_match.rstrip(".,;:!?'\"")
        if not cleaned:
            continue
        candidates = [cleaned]
        if expand_patterns and has_batch_pattern(cleaned):
            try:
                candidates = expand_batch_pattern(cleaned, max_items=max_items)
            except ValueError:
                candidates = [cleaned]
        for url in candidates:
            if url in seen:
                continue
            if pattern is not None and not pattern.search(url):
                continue
            seen.add(url)
            domain, fname, cat = _classify_link(url)
            pkg = f"{domain} · {cat.capitalize()}"
            results.append(GrabbedLink(url=url, domain=domain, filename=fname, category=cat, package=pkg))
            if len(results) >= max_items:
                return results
    return results


def group_links_by_package(links: Iterable[GrabbedLink]) -> dict[str, List[GrabbedLink]]:
    """Group grabbed links into JDownloader-style logical packages."""
    grouped: dict[str, List[GrabbedLink]] = {}
    for item in links:
        grouped.setdefault(item.package, []).append(item)
    return grouped


__all__ = [
    "MAX_BATCH_EXPANSION",
    "GrabbedLink",
    "has_batch_pattern",
    "expand_batch_pattern",
    "extract_links_from_text",
    "group_links_by_package",
]
