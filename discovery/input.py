"""Universal input system (section 4).

Normalizes ANY user input into a list of canonical InputEntry objects:
  - single/multiple URLs (one per line OR embedded in arbitrary pasted text)
  - magnet links
  - local .torrent files (file:/// URIs or plain paths)
  - Metalink files (file:/// or http) — expanded into per-file entries with
    checksums, feeding the P0-E integrity pipeline

The GUI shows the user what was detected (entry.kind labels).
"""
from __future__ import annotations

import re
import os
import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger(__name__)

_URL_RE = re.compile(r"https?://[^\s<>\"'()\[\]{}]+", re.IGNORECASE)
# Local file URIs may contain spaces (e.g. C:/Users/John Smith/...) — capture
# to end-of-line, then trim trailing whitespace.
_FILE_URL_RE = re.compile(r"file:///[^\r\n]+", re.IGNORECASE)
_MAGNET_RE = re.compile(r"magnet:\?xt=urn:btih:[a-zA-Z0-9]+[^\s<>\"']*", re.IGNORECASE)


class InputKind:
    DIRECT_URL = "direct_url"        # probably a downloadable file
    WEBPAGE_URL = "webpage_url"      # probably a page needing discovery
    MEDIA_URL = "media_url"          # yt-dlp-supported video/audio page
    MAGNET = "magnet"
    TORRENT_FILE = "torrent_file"
    METALINK_FILE = "metalink_file"
    PLAYLIST_URL = "playlist_url"    # yt-dlp handled
    LOCAL_FILE = "local_file"


@dataclass
class InputEntry:
    kind: str
    url: str
    label: str = ""
    # Metalink expansion (optional)
    filename: str = ""
    size: int = 0
    expected_checksum: str = ""
    checksum_algo: str = "sha256"
    # Section 12: all verified mirrors of the same resource (from Metalink).
    # All mirrors describe the SAME file (same name/checksum) by definition
    # of the Metalink document — that is the resource-identity evidence.
    mirrors: List[str] = field(default_factory=list)


# Extensions that strongly suggest a DIRECT downloadable file vs a webpage
_DIRECT_EXTS = {
    "zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso",
    "mp4", "mkv", "avi", "mov", "webm", "flv",
    "mp3", "m4a", "wav", "flac", "ogg", "opus",
    "pdf", "epub", "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "exe", "msi", "apk", "dmg", "deb", "rpm",
    "jpg", "jpeg", "png", "gif", "webp", "svg", "bmp",
    "txt", "csv", "json", "torrent", "metalink",
}

# Streaming manifests should be handled by yt-dlp + FFmpeg rather than saved
# as tiny raw playlist text files.
_STREAM_MANIFEST_EXTS = {"m3u8", "mpd"}

_PLAYLIST_HINTS = ("playlist?list=", "/playlist", "&list=")
_YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "www.youtu.be", "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}

# Domains whose pages are universally media/video/audio targets for yt-dlp.
_UNIVERSAL_MEDIA_HOSTS = {
    "fb.watch", "www.fb.watch",
    "vm.tiktok.com", "vt.tiktok.com",
    "v.redd.it",
    "vimeo.com", "www.vimeo.com", "player.vimeo.com",
    "twitch.tv", "www.twitch.tv", "m.twitch.tv", "clips.twitch.tv",
    "dailymotion.com", "www.dailymotion.com", "dai.ly",
    "soundcloud.com", "www.soundcloud.com", "m.soundcloud.com", "on.soundcloud.com",
    "rumble.com", "www.rumble.com",
    "kick.com", "www.kick.com",
    "loom.com", "www.loom.com",
    "streamable.com", "www.streamable.com",
    "bilibili.com", "www.bilibili.com", "b23.tv",
    "mixcloud.com", "www.mixcloud.com",
    "pin.it",
    "vkvideo.ru", "www.vkvideo.ru",
}

# Cloud storage & file-host domains handled directly by LinkResolver / SITE_HANDLERS
# rather than static HTML webpage discovery.
_FILE_HOST_DOMAINS = (
    "drive.google.com", "drive.usercontent.google.com",
    "dropbox.com", "dl.dropboxusercontent.com",
    "onedrive.live.com", "1drv.ms",
    "mediafire.com", "pixeldrain.com", "gofile.io",
    "sendspace.com", "fileditch.com", "krakenfiles.com",
    "mega.nz", "datanodes.to", "1fichier.com", "uploadhaven.com",
    "workupload.com", "qiwi.gg", "buzzheavier.com",
)


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _is_youtube_video_url(url: str) -> bool:
    """Recognize YouTube video URLs so they use the yt-dlp resolver."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        if host not in _YOUTUBE_HOSTS:
            return False
        path = parsed.path.rstrip("/")
        if host.endswith("youtu.be"):
            return bool(path.lstrip("/"))
        if path == "/watch":
            return bool(parse_qs(parsed.query).get("v", [""])[0])
        return any(
            path.startswith(f"/{prefix}/") and bool(path[len(prefix) + 2:])
            for prefix in ("shorts", "live", "embed", "v")
        )
    except (TypeError, ValueError):
        return False


def _is_sharepoint_video_url(url: str) -> bool:
    """Recognize SharePoint / Microsoft Stream video URLs (stream.aspx, /:v:/, videomanifest)."""
    try:
        from engine.sharepoint import is_sharepoint_video_url
        return is_sharepoint_video_url(url)
    except Exception:
        return False


def _is_media_url(url: str) -> bool:
    """Recognize major social/video/audio URLs for yt-dlp resolution."""
    if _is_youtube_video_url(url) or _is_sharepoint_video_url(url):
        return True
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        path = (parsed.path or "").lower()
        query = (parsed.query or "").lower()
    except (TypeError, ValueError):
        return False

    if not host:
        return False
    if host in _UNIVERSAL_MEDIA_HOSTS:
        return True
    if host.endswith(".bandcamp.com") and ("/track/" in path or "/album/" in path):
        return True
    # Facebook videos, reels, watch, stories, shares
    if _host_matches(host, "facebook.com") or _host_matches(host, "fb.com"):
        return any(
            marker in path for marker in (
                "/watch", "/reel/", "/reels/", "/videos/", "/video/",
                "/share/v/", "/share/r/", "/stories/", "/posts/",
                "/video.php", "/story.php", "/permalink.php",
            )
        ) or ("v=" in query and "/watch" in path)
    # Instagram reels, posts, TV, stories
    if _host_matches(host, "instagram.com") or _host_matches(host, "instagr.am"):
        return any(
            marker in path for marker in ("/reel/", "/reels/", "/p/", "/tv/", "/stories/")
        )
    # TikTok videos / photos
    if _host_matches(host, "tiktok.com"):
        return any(marker in path for marker in ("/video/", "/photo/", "/t/"))
    # X / Twitter posts, broadcasts, spaces (keep generic x.com paths as webpage)
    if _host_matches(host, "twitter.com") or _host_matches(host, "x.com") or host in ("vxtwitter.com", "fxtwitter.com"):
        return any(marker in path for marker in ("/status/", "/statuses/", "/i/broadcasts/", "/i/spaces/"))
    # Reddit posts / shared videos
    if _host_matches(host, "reddit.com") or host == "redd.it":
        return "/comments/" in path or "/s/" in path or host == "redd.it"
    # Pinterest pins
    if _host_matches(host, "pinterest.com"):
        return "/pin/" in path
    # Threads / Bluesky / LinkedIn / TED / Spotify / Snapchat / VK / OK
    if _host_matches(host, "threads.net") or _host_matches(host, "threads.com"):
        return "/post/" in path
    if _host_matches(host, "bsky.app"):
        return "/post/" in path
    if _host_matches(host, "linkedin.com"):
        return "/posts/" in path or "/feed/update/" in path
    if _host_matches(host, "ted.com"):
        return "/talks/" in path
    if _host_matches(host, "spotify.com"):
        return "/track/" in path
    if _host_matches(host, "snapchat.com"):
        return "/spotlight/" in path or "/t/" in path
    if _host_matches(host, "vk.com"):
        return "/video" in path or "/clip" in path
    if _host_matches(host, "ok.ru"):
        return "/video/" in path or "/videoembed/" in path
    return False


def _is_cloud_or_file_host_url(url: str) -> bool:
    """Recognize cloud storage & file-hosting links handled by LinkResolver."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        path = (parsed.path or "").lower()
    except (TypeError, ValueError):
        return False

    if not host:
        return False
    if any(_host_matches(host, d) for d in _FILE_HOST_DOMAINS):
        return True
    if host == "docs.google.com" and any(
        path.startswith(prefix) for prefix in ("/document/d/", "/spreadsheets/d/", "/presentation/d/")
    ):
        return True
    if host == "github.com" and ("/blob/" in path or "/releases/download/" in path):
        return True
    if _host_matches(host, "huggingface.co") and ("/blob/" in path or "/resolve/" in path):
        return True
    return False


def detect_input_kind(url: str) -> str:
    """Best-effort labeling shown to the user. The resolver/discovery engine
    makes the final call at processing time."""
    if url.lower().startswith("magnet:"):
        return InputKind.MAGNET
    low = url.lower()
    if low.startswith("file:///"):
        path = url[8:]
        if path.lower().endswith(".torrent"):
            return InputKind.TORRENT_FILE
        if path.lower().endswith(".metalink") or path.lower().endswith(".meta4"):
            return InputKind.METALINK_FILE
        return InputKind.LOCAL_FILE
    if not low.startswith(("http://", "https://")):
        return InputKind.LOCAL_FILE
    if low.endswith(".torrent"):
        return InputKind.TORRENT_FILE
    if low.endswith(".metalink") or low.endswith(".meta4"):
        return InputKind.METALINK_FILE
    if any(h in low for h in _PLAYLIST_HINTS):
        return InputKind.PLAYLIST_URL
    path = urlsplit(url).path
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if ext in _STREAM_MANIFEST_EXTS:
        return InputKind.MEDIA_URL
    if "/transform/videomanifest" in path.lower():
        return InputKind.MEDIA_URL
    if ext in _DIRECT_EXTS:
        return InputKind.DIRECT_URL
    if _is_cloud_or_file_host_url(url):
        return InputKind.DIRECT_URL
    if _is_media_url(url):
        return InputKind.MEDIA_URL
    if not ext:
        return InputKind.WEBPAGE_URL
    # some extension but not a known download type -> probably a page
    return InputKind.WEBPAGE_URL


def extract_urls(text: str) -> List[str]:
    """Pull every http(s) URL, file:/// URI and magnet out of arbitrary text."""
    found = []
    for m in _MAGNET_RE.finditer(text or ""):
        found.append(m.group(0).rstrip(".,;"))
    for m in _URL_RE.finditer(text or ""):
        found.append(m.group(0).rstrip(".,;"))
    for m in _FILE_URL_RE.finditer(text or ""):
        found.append(m.group(0).rstrip())
    # dedupe preserving order
    seen = set()
    out = []
    for u in found:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _read_local_path(url: str) -> Optional[bytes]:
    """file:/// URI or plain path -> file bytes (bounded)."""
    from urllib.parse import unquote
    if url.lower().startswith("file:///"):
        path = unquote(url[8:])
        if os.sep == "\\":
            path = path.replace("/", os.sep)
    else:
        path = url
    try:
        if not os.path.isfile(path):
            return None
        if os.path.getsize(path) > 5 * 1024 * 1024:
            logger.warning("[INPUT] metalink file too large: %s", path)
            return None
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        logger.warning("[INPUT] cannot read %s: %s", path, e)
        return None


def _parse_metalink(data: bytes) -> List[InputEntry]:
    """Parse a Metalink XML document into per-file entries with checksums."""
    entries: List[InputEntry] = []
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        logger.warning("[INPUT] invalid metalink XML: %s", e)
        return entries
    # handle both namespaced and bare documents
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}", 1)[0] + "}"
    for file_el in root.iter(f"{ns}file"):
        name = file_el.get("name") or "download"
        size = 0
        size_el = file_el.find(f"{ns}size")
        if size_el is not None and (size_el.text or "").strip().isdigit():
            size = int(size_el.text.strip())
        checksum, algo = "", "sha256"
        for hash_el in file_el.iter(f"{ns}hash"):
            algo = (hash_el.get("type") or "sha256").lower().replace("-", "")
            if algo in ("sha256", "sha-256"):
                algo = "sha256"
            elif algo in ("sha1", "sha-1"):
                algo = "sha1"
            elif algo == "md5":
                algo = "md5"
            else:
                continue
            checksum = (hash_el.text or "").strip().lower()
            break
        https_urls, other_urls = [], []  # https mirrors preferred, order preserved
        for url_el in file_el.iter(f"{ns}url"):
            u = (url_el.text or "").strip()
            if u.lower().startswith("https://"):
                https_urls.append(u)
            elif u.lower().startswith(("http://", "ftp://")):
                other_urls.append(u)
        urls = https_urls + other_urls
        if not urls:
            continue
        entries.append(InputEntry(
            kind=InputKind.DIRECT_URL, url=urls[0], label=f"metalink: {name}",
            filename=name, size=size,
            expected_checksum=checksum, checksum_algo=algo if checksum else "sha256",
            mirrors=urls,
        ))
    return entries


def normalize_input(text: str, fetch_metalink=None) -> List[InputEntry]:
    """Normalize raw user input (pasted text, dropped text, file contents).

    fetch_metalink: optional callable(url:str)->bytes for http(s) metalinks
    (tests inject a stub; production uses the resolver session).
    """
    entries: List[InputEntry] = []
    for url in extract_urls(text or ""):
        kind = detect_input_kind(url)
        if kind == InputKind.METALINK_FILE:
            if url.lower().startswith("file:///") or not url.lower().startswith(("http://", "https://")):
                data = _read_local_path(url)
            else:
                data = fetch_metalink(url) if fetch_metalink else None
            if data:
                expanded = _parse_metalink(data)
                if expanded:
                    entries.extend(expanded)
                    continue
            # fall through as unknown URL rather than dropping it
            kind = InputKind.WEBPAGE_URL
        entries.append(InputEntry(kind=kind, url=url, label=url))
    return entries
