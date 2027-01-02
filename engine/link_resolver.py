"""
Smart URL classifier and resolver. Tries multiple strategies to turn any URL
into a direct download link: yt-dlp → HEAD probe → site scrapers → redirect
chain → Playwright fallback.
"""

from __future__ import annotations

import logging
import re
import os
from dataclasses import dataclass, field
from typing import Optional, List
from urllib.parse import quote, urljoin, urlparse, unquote

import requests
from bs4 import BeautifulSoup
from engine.utils import sanitize_filename as _sanitize_filename  # breaks downloader <-> link_resolver cycle
from engine.integrity import redact_url, redact_text_urls

logger = logging.getLogger(__name__)

DIRECT_MIMES = frozenset([
    "application/octet-stream", "application/zip", "application/x-rar-compressed",
    "application/vnd.rar", "application/x-7z-compressed", "application/x-bzip2",
    "application/x-gzip", "application/x-tar", "application/x-iso9660-image",
    "application/pdf", "application/x-msdos-program",
    "video/mp4", "video/x-matroska", "video/webm", "video/x-msvideo",
    "audio/mpeg", "audio/ogg", "audio/flac", "audio/x-wav",
])

SESSION_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class ResolvedLink:
    original_url: str
    direct_url: str
    filename: str = "download"
    size: int = 0
    engine: str = "unknown"
    needs_browser: bool = False
    is_playlist: bool = False
    playlist_items: List["ResolvedLink"] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


import cloudscraper
from engine.site_handlers import SITE_HANDLERS, SESSION_HEADERS

BROWSER_REQUIRED_DOMAINS = [
    "datanodes.to", "1fichier.com", "uploadhaven.com",
    "mixdrop.ag", "mixdrop.co", "mixdrop.to",
    "streamtape.com", "doodstream.com", "dood.to",
    "mega.nz",
]

def is_curl_cffi_available() -> bool:
    """Return True when curl_cffi is installed for browser TLS/JA3 impersonation."""
    try:
        __import__("curl_cffi")
        return True
    except ImportError:
        return False


def create_impersonated_session(impersonate: str = "chrome"):
    """Return a curl_cffi session with browser TLS fingerprinting if available, else None."""
    try:
        from curl_cffi import requests as cffi_requests
        return cffi_requests.Session(impersonate=impersonate)
    except Exception:
        return None


def get_ytdlp_runtime_opts(db=None) -> dict:
    """Return optional yt-dlp anti-bot opts (JS runtime + bgutil PO token provider)."""
    opts: dict = {}
    from engine.protocols import find_js_runtime
    js_exe = find_js_runtime()
    if js_exe:
        name = "deno" if "deno" in os.path.basename(js_exe).lower() else "node"
        opts["js_runtimes"] = {name: {"path": js_exe}}
    if db is not None:
        pot_url = str(db.get_setting("ytdlp_pot_url", "") or "").strip()
        if pot_url.startswith(("http://127.0.0.1", "http://localhost")):
            opts["extractor_args"] = {
                "youtubepot-bgutilhttp": {"base_url": [pot_url]},
            }
    return opts


class LinkResolver:
    def __init__(self, headers: Optional[dict] = None) -> None:
        self._session = cloudscraper.create_scraper()
        self._session.headers.update(SESSION_HEADERS)
        self._media_headers = {
            key: value for key, value in (headers or {}).items()
            if isinstance(key, str) and isinstance(value, str)
            and key.lower() in {"user-agent", "referer", "cookie"}
        }
        if self._media_headers:
            self._session.headers.update(self._media_headers)

    def resolve(self, url: str) -> ResolvedLink:
        """Attempt to resolve the URL and determine the best download strategy."""
        original_url = url

        # 0) Classify protocol (magnets, torrents, FTP/SFTP/WebDAV)
        from engine.protocols import classify_transfer_protocol
        proto = classify_transfer_protocol(url)
        if proto == "magnet":
            logger.info("[RESOLVER] Magnet link detected: %s", redact_url(url))
            return ResolvedLink(url, url, filename="Magnet Download", engine="aria2")

        if url.lower().endswith(".torrent"):
            filename = os.path.basename(url[8:] if url.startswith("file:///") else url)
            logger.info("[RESOLVER] Torrent file detected: %s", filename)
            return ResolvedLink(url, url, filename=filename, engine="aria2")

        if proto in ("ftp", "ftps"):
            return ResolvedLink(url, url, filename=self._guess_filename(url), engine="aria2")

        # 0b) User-installed custom extractor plugins
        plugin_res = self._try_plugins(url)
        if plugin_res:
            return plugin_res

        # 1) Dedicated cloud storage & file-host handlers (Drive, Dropbox, OneDrive, etc.)
        result = self._try_site_handlers(url)
        if result:
            return result

        # 1b) Optional N_m3u8DL-RE fast path for raw HLS/DASH manifests
        from engine.n_m3u8dl import find_n_m3u8dl, is_stream_manifest
        if is_stream_manifest(url) and find_n_m3u8dl():
            return ResolvedLink(
                original_url=url, direct_url=url,
                filename=self._guess_filename(url) or "stream.mp4",
                engine="n_m3u8dl",
            )

        # 2) Check if yt-dlp supports it (YouTube, Facebook, Instagram, TikTok, X, HLS/DASH, 1800+ sites)
        yt_res = self._try_ytdlp(url)
        if yt_res:
            return yt_res

        # 2b) Optional gallery-dl adapter for image galleries & albums
        from engine.gallery import is_gallery_dl_available, is_likely_gallery_url
        if is_likely_gallery_url(url) and is_gallery_dl_available():
            return ResolvedLink(
                original_url=url, direct_url=url,
                filename=self._guess_filename(url) or "gallery",
                engine="gallery-dl",
            )

        # 2c) Optional user-configured Debrid unrestrictor for hosters
        debrid_res = self._try_debrid(url)
        if debrid_res:
            return debrid_res

        result = self._try_direct(url)
        if result:
            return result

        result = self._try_redirect_chain(url)
        if result:
            return result

        if self._needs_browser(url):
            return ResolvedLink(
                original_url=url, direct_url=url,
                filename=self._guess_filename(url),
                engine="playwright", needs_browser=True,
            )

        return ResolvedLink(
            original_url=url, direct_url=url,
            filename=self._guess_filename(url),
            engine="playwright-fallback", needs_browser=True,
        )

    def _try_plugins(self, url: str) -> Optional[ResolvedLink]:
        try:
            from engine.database import DatabaseManager
            from engine.downloader import _validate_url
            from engine.plugins import PluginRegistry, load_plugins_from_dir, match_plugin

            # 1. Preferred: enabled manifest-driven isolated resolver plugins
            iso_out = PluginRegistry().resolve_url(url)
            if isinstance(iso_out, dict) and iso_out.get("direct_url") and _validate_url(str(iso_out["direct_url"])):
                direct = str(iso_out["direct_url"])
                return ResolvedLink(
                    original_url=url,
                    direct_url=direct,
                    filename=str(iso_out.get("filename") or self._guess_filename(direct)),
                    size=int(iso_out.get("size") or 0),
                    engine=str(iso_out.get("engine") or "requests"),
                )

            # 2. Legacy in-process plugins are default-DENY unless explicitly opted in.
            allow_legacy = False
            try:
                allow_legacy = bool(DatabaseManager().get_setting("allow_legacy_inprocess_plugins", False))
            except Exception:
                allow_legacy = False
            if not allow_legacy:
                return None

            plugins = load_plugins_from_dir()
            plugin = match_plugin(url, plugins)
            if plugin is None:
                return None
            out = plugin.resolve(url, self._media_headers or None)
            if isinstance(out, dict) and out.get("direct_url") and _validate_url(str(out["direct_url"])):
                direct = str(out["direct_url"])
                return ResolvedLink(
                    original_url=url,
                    direct_url=direct,
                    filename=str(out.get("filename") or self._guess_filename(direct)),
                    size=int(out.get("size") or 0),
                    engine=str(out.get("engine") or "requests"),
                )
        except Exception as exc:
            logger.debug("[RESOLVER] Plugin failed for %s: %s", redact_url(url), redact_text_urls(str(exc)))
        return None

    def _try_debrid(self, url: str) -> Optional[ResolvedLink]:
        try:
            from engine.database import DatabaseManager
            from engine.debrid import DebridClient, load_debrid_token
            from engine.downloader import _validate_url
            provider = str(DatabaseManager().get_setting("debrid_provider", "") or "").strip()
            if not provider:
                return None
            token = load_debrid_token(provider)
            if not token:
                return None
            res = DebridClient(provider, token).unrestrict_link(url)
            if res and res.download_url and _validate_url(res.download_url):
                return ResolvedLink(
                    original_url=url,
                    direct_url=res.download_url,
                    filename=res.filename or self._guess_filename(res.download_url),
                    size=res.filesize,
                    engine="requests",
                )
        except Exception as exc:
            logger.debug("[RESOLVER] Debrid skipped for %s: %s", redact_url(url), redact_text_urls(str(exc)))
        return None

    def _try_ytdlp(self, url: str) -> Optional[ResolvedLink]:
        original_spotify_url = None
        if "spotify.com/track/" in url:
            try:
                logger.info("[RESOLVER] Intercepting Spotify track URL: %s", redact_url(url))
                resp = self._safe_request(
                    "GET", url,
                    headers={"User-Agent": "facebookexternalhit/1.1"},
                    timeout=10,
                )
                try:
                    soup = BeautifulSoup(resp.text, "html.parser")
                finally:
                    resp.close()
                title = soup.title.text if soup.title else ""
                if title:
                    clean_title = title.split("| Spotify")[0].strip()
                    original_spotify_url = url
                    url = f"ytsearch1:{clean_title} audio"
                    logger.info("[RESOLVER] Converted Spotify URL to a search query")
            except Exception as e:
                logger.warning("[RESOLVER] Failed to extract Spotify track metadata: %s",
                               redact_text_urls(str(e)))

        try:
            import yt_dlp
        except ImportError:
            return None

        ydl_opts = {
            "quiet": True, "no_warnings": True,
            "extract_flat": "in_playlist",
            "skip_download": True,
        }
        ydl_opts.update(get_ytdlp_runtime_opts())
        if self._media_headers:
            ydl_opts["http_headers"] = self._media_headers
        cookie_header = next(
            (v for k, v in self._media_headers.items() if k.lower() == "cookie"),
            "",
        )
        from authentication.browser_session import temp_netscape_cookiefile
        try:
            with temp_netscape_cookiefile(cookie_header, url) as cookie_path:
                if cookie_path:
                    ydl_opts["cookiefile"] = cookie_path
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                if not info:
                    return None

                if info.get("_type") == "playlist":
                    entries = list(info.get("entries") or [])
                    if not entries:
                        return None
                        
                    # Flatten single-item search results to avoid playlist prompt
                    if len(entries) == 1 and url.startswith("ytsearch"):
                        e = entries[0]
                        title = e.get("title", "audio")
                        return ResolvedLink(
                            original_url=original_spotify_url or url,
                            direct_url=e.get("url") or e.get("webpage_url") or url,
                            filename=self._sanitize(title) + ".mp4",
                            engine="yt-dlp",
                            metadata={
                                "title": title,
                                "duration": e.get("duration"),
                                "id": e.get("id"),
                            },
                        )

                    items = []
                    playlist_host = (urlparse(url).hostname or "").lower()
                    is_youtube_playlist = playlist_host in {
                        "youtube.com", "www.youtube.com", "m.youtube.com",
                        "music.youtube.com", "youtu.be", "www.youtu.be",
                    }
                    for fallback_index, e in enumerate(entries, start=1):
                        if e:
                            raw_index = e.get("playlist_index")
                            try:
                                playlist_index = int(raw_index) if raw_index is not None else fallback_index
                            except (TypeError, ValueError):
                                playlist_index = fallback_index
                            if playlist_index < 1:
                                playlist_index = fallback_index

                            entry_id = str(e.get("id") or "").strip()
                            candidate = e.get("webpage_url") or e.get("url") or ""
                            if isinstance(candidate, str) and candidate.startswith(("http://", "https://")):
                                entry_url = candidate
                            elif is_youtube_playlist:
                                video_id = entry_id or (str(candidate).strip() if candidate else "")
                                entry_url = (
                                    f"https://www.youtube.com/watch?v={quote(video_id, safe='')}"
                                    if video_id else url
                                )
                            elif candidate:
                                entry_url = urljoin(url, str(candidate))
                            else:
                                entry_url = url

                            title = e.get("title") or f"Video {playlist_index}"
                            items.append(ResolvedLink(
                                original_url=entry_url,
                                direct_url=entry_url,
                                filename=self._sanitize(title) + ".mp4",
                                engine="yt-dlp",
                                metadata={
                                    "title": title,
                                    "playlist_index": playlist_index,
                                    "duration": e.get("duration"),
                                    "id": entry_id,
                                    "webpage_url": entry_url,
                                },
                            ))
                    return ResolvedLink(
                        original_url=original_spotify_url or url, direct_url=url,
                        filename=info.get("title", "playlist"),
                        engine="yt-dlp", is_playlist=True,
                        playlist_items=items,
                        metadata={
                            "title": info.get("title"),
                            "count": len(items),
                            "id": info.get("id"),
                        },
                    )

                title = info.get("title", "video")
                ext = info.get("ext", "mp4")
                raw_formats = info.get("formats") or []
                normalized_formats = [
                    {
                        "format_id": f.get("format_id"),
                        "ext": f.get("ext"),
                        "width": f.get("width"),
                        "height": f.get("height"),
                        "resolution": f.get("resolution"),
                        "fps": f.get("fps"),
                        "filesize": f.get("filesize"),
                        "filesize_approx": f.get("filesize_approx"),
                        "format_note": f.get("format_note"),
                        "vcodec": f.get("vcodec"),
                        "acodec": f.get("acodec"),
                        "tbr": f.get("tbr"),
                        "abr": f.get("abr"),
                        "dynamic_range": f.get("dynamic_range"),
                    }
                    for f in raw_formats[:120]
                    if isinstance(f, dict)
                ]
                # Some extractors (e.g. single-file Instagram/Facebook/direct streams)
                # return a top-level URL without populating `formats`. Synthesize one
                # entry so the quality chooser can still display and queue it cleanly.
                if not normalized_formats and info.get("url"):
                    normalized_formats.append({
                        "format_id": info.get("format_id") or "best",
                        "ext": ext,
                        "width": info.get("width"),
                        "height": info.get("height") or 720,
                        "resolution": info.get("resolution"),
                        "fps": info.get("fps"),
                        "filesize": info.get("filesize"),
                        "filesize_approx": info.get("filesize_approx"),
                        "format_note": info.get("format_note") or "Source",
                        "vcodec": info.get("vcodec") or "h264",
                        "acodec": info.get("acodec") or "aac",
                        "tbr": info.get("tbr"),
                        "abr": info.get("abr"),
                        "dynamic_range": info.get("dynamic_range"),
                    })
                return ResolvedLink(
                    original_url=original_spotify_url or url,
                    direct_url=info.get("url") or url,
                    filename=self._sanitize(title) + f".{ext}",
                    size=info.get("filesize") or info.get("filesize_approx") or 0,
                    engine="yt-dlp",
                    metadata={
                        "title": title,
                        "duration": info.get("duration"),
                        "channel": info.get("channel") or info.get("uploader"),
                        "thumbnail": info.get("thumbnail"),
                        "formats": normalized_formats,
                    },
                )
        except Exception as e:
            logger.debug("[RESOLVER] yt-dlp failed for %s: %s",
                         redact_url(url), redact_text_urls(str(e)))
        return None

    def _safe_request(self, method: str, url: str, *, stream: bool = False,
                      timeout: int = 12, max_redirects: int = 6,
                      headers: Optional[dict] = None):
        """Follow redirects manually while validating every hop with _validate_url (SSRF guard).

        Falls back to curl_cffi browser TLS impersonation once on HTTP 403 when installed.
        """
        from engine.downloader import _validate_url
        current = url
        for _ in range(max_redirects + 1):
            if not _validate_url(current):
                raise ValueError(f"Blocked unsafe URL or redirect: {redact_url(current)}")
            resp = self._session.request(
                method, current, allow_redirects=False, stream=stream,
                timeout=timeout, headers=headers,
            )
            if resp.status_code == 403 and is_curl_cffi_available():
                cffi_sess = create_impersonated_session("chrome")
                if cffi_sess is not None:
                    try:
                        resp.close()
                        resp = cffi_sess.request(
                            method, current, allow_redirects=False,
                            timeout=timeout, headers=headers or self._media_headers or SESSION_HEADERS,
                        )
                    except Exception:
                        pass
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location")
                resp.close()
                if not location:
                    return resp
                current = urljoin(current, location)
                continue
            return resp
        raise ValueError("Too many redirects while resolving URL.")

    def _try_direct(self, url: str) -> Optional[ResolvedLink]:
        try:
            resp = self._safe_request("HEAD", url, timeout=10)
            ct = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            cd = resp.headers.get("content-disposition", "")
            cl = resp.headers.get("content-length")

            is_binary = any(ct.startswith(m) for m in DIRECT_MIMES)
            is_attach = "attachment" in cd

            if is_binary or is_attach:
                fname = self._parse_cd(cd) or self._guess_filename(str(resp.url))
                return ResolvedLink(
                    original_url=url, direct_url=str(resp.url),
                    filename=fname, size=int(cl) if cl and str(cl).isdigit() else 0,
                    engine="requests",
                )
        except Exception as e:
            logger.debug("[RESOLVER] HEAD probe failed for %s: %s",
                         redact_url(url), redact_text_urls(str(e)))
        return None

    def _try_site_handlers(self, url: str) -> Optional[ResolvedLink]:
        for handler in SITE_HANDLERS:
            if handler.matches(url):
                logger.info("[RESOLVER] Trying %s handler", handler.__class__.__name__)
                direct = handler.extract(url, self._session)
                if direct:
                    fname, size = self._probe_meta(direct)
                    return ResolvedLink(
                        original_url=url, direct_url=direct,
                        filename=fname or self._guess_filename(direct),
                        size=size, engine="requests",
                    )
                logger.info("[RESOLVER] %s handler failed, escalating", handler.__class__.__name__)
                return ResolvedLink(
                    original_url=url, direct_url=url,
                    filename=self._guess_filename(url),
                    engine="playwright", needs_browser=True,
                )
        return None

    def _try_redirect_chain(self, url: str) -> Optional[ResolvedLink]:
        try:
            resp = self._safe_request("GET", url, stream=True, timeout=15)
            final = str(resp.url)
            ct = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            cd = resp.headers.get("content-disposition", "")
            resp.close()

            is_binary = any(ct.startswith(m) for m in DIRECT_MIMES)
            if is_binary or "attachment" in cd:
                fname = self._parse_cd(cd) or self._guess_filename(final)
                cl = resp.headers.get("content-length")
                return ResolvedLink(
                    original_url=url, direct_url=final,
                    filename=fname, size=int(cl) if cl and str(cl).isdigit() else 0,
                    engine="redirect",
                )
        except Exception as e:
            logger.debug("[RESOLVER] Redirect chain failed for %s: %s",
                         redact_url(url), redact_text_urls(str(e)))
        return None

    def _needs_browser(self, url: str) -> bool:
        host = urlparse(url).hostname or ""
        return any(d in host for d in BROWSER_REQUIRED_DOMAINS)

    def _probe_meta(self, url: str) -> tuple[Optional[str], int]:
        """Probe Content-Disposition filename and Content-Length for a resolved direct URL."""
        try:
            resp = self._safe_request("HEAD", url, timeout=10)
            cd = resp.headers.get("content-disposition", "")
            fname = self._parse_cd(cd)
            cl = resp.headers.get("content-length")
            size = int(cl) if cl and str(cl).isdigit() else 0
            if fname or size > 0:
                return fname, size
        except Exception:
            pass
        # Some cloud hosts (e.g. Google Drive / OneDrive) reject HEAD or omit
        # Content-Disposition on HEAD; fall back to a 1-byte Range GET.
        try:
            resp = self._safe_request(
                "GET", url, headers={"Range": "bytes=0-0"}, stream=True, timeout=12,
            )
            cd = resp.headers.get("content-disposition", "")
            fname = self._parse_cd(cd)
            cr = resp.headers.get("content-range", "")
            cl = resp.headers.get("content-length")
            resp.close()
            size = 0
            m = re.search(r"/([0-9]+)$", cr)
            if m:
                size = int(m.group(1))
            elif cl and str(cl).isdigit():
                size = int(cl)
            return fname, size
        except Exception:
            return None, 0

    def _probe_size(self, url: str) -> int:
        _, size = self._probe_meta(url)
        return size

    @staticmethod
    def _guess_filename(url: str) -> str:
        path = urlparse(url).path
        name = unquote(path.rsplit("/", 1)[-1]) if "/" in path else ""
        return _sanitize_filename(name)  # C3: full sanitization

    @staticmethod
    def _sanitize(name: str) -> str:
        return _sanitize_filename(name)  # C3: full sanitization

    @staticmethod
    def _parse_cd(header: str) -> Optional[str]:
        if not header:
            return None
        raw_name = None
        for part in header.split(";"):
            part = part.strip()
            if part.lower().startswith("filename*="):
                raw = part.split("=", 1)[1]
                name = raw.split("''", 1)[1] if "''" in raw else raw
                raw_name = unquote(name.strip().strip('"'))
                break
            if part.lower().startswith("filename="):
                raw_name = unquote(part.split("=", 1)[1].strip().strip('"'))
                break
        if raw_name:
            return _sanitize_filename(raw_name)  # C3: full sanitization
        return None
