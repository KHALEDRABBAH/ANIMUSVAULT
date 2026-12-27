"""SharePoint / Microsoft Stream URL helpers and view-only DASH manifest extraction.

Supports both:
  1. Direct REST download (`/_api/web/GetFileByServerRelativeUrl(...)/$value`)
     when the user's session has download permission.
  2. View-only DASH manifest extraction (`window.g_fileInfo['.transformUrl']`
     -> `/transform/videomanifest?part=index&format=dash`) for recordings where
     direct download is disabled.

All requests strictly require the user's own authenticated session cookies.
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit

logger = logging.getLogger(__name__)

_SP_HOST_SUFFIXES = (
    ".sharepoint.com",
    ".sharepoint.us",
    ".sharepoint.de",
    ".sharepoint.cn",
)
_MS_VIDEO_SUFFIXES = _SP_HOST_SUFFIXES + (
    ".svc.ms",
    ".microsoftstream.com",
)


@dataclass(frozen=True)
class SharePointFile:
    source_url: str
    download_url: str
    filename: str
    server_relative_path: str
    tenant_host: str


def _is_sharepoint_host(host: str) -> bool:
    h = (host or "").lower().rstrip(".")
    return any(h.endswith(s) and h != s.lstrip(".") for s in _SP_HOST_SUFFIXES)


def _is_ms_video_host(host: str) -> bool:
    h = (host or "").lower().rstrip(".")
    return any(h.endswith(s) and h != s.lstrip(".") for s in _MS_VIDEO_SUFFIXES)


def is_sharepoint_video_url(url: str) -> bool:
    """Return True for SharePoint/Stream viewer, share (`/:v:/`), or manifest URLs."""
    try:
        parsed = urlsplit(str(url or ""))
        if parsed.scheme.lower() != "https":
            return False
        host = (parsed.hostname or "").lower().rstrip(".")
        path = (parsed.path or "").lower()
        if "/transform/videomanifest" in path and _is_ms_video_host(host):
            return True
        if host.endswith(".microsoftstream.com"):
            return True
        if _is_sharepoint_host(host):
            if path.endswith("/_layouts/15/stream.aspx"):
                return True
            if "/:v:/" in path:
                return True
        return False
    except (TypeError, ValueError, UnicodeError):
        return False


def parse_stream_url(url: str) -> SharePointFile | None:
    """Convert a SharePoint ``stream.aspx?id=/.../file.mp4`` viewer URL."""
    try:
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme.lower() != "https"
            or not _is_sharepoint_host(host)
            or parsed.port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or not parsed.path.lower().endswith("/_layouts/15/stream.aspx")
        ):
            return None

        item_values = parse_qs(parsed.query, keep_blank_values=True).get("id", [])
        if len(item_values) != 1:
            return None
        # parse_qs has already URL-decoded the query value exactly once.
        server_path = item_values[0].replace("\\", "/")
        if (
            not server_path.startswith("/")
            or server_path.startswith("//")
            or any(ord(char) < 32 for char in server_path)
            or any(part in (".", "..") for part in server_path.split("/"))
        ):
            return None

        filename = posixpath.basename(server_path)
        if not filename or filename in (".", ".."):
            return None

        marker = "/_layouts/15/stream.aspx"
        site_path = parsed.path[: -len(marker)].rstrip("/")
        escaped_path = quote(server_path.replace("'", "''"), safe="/")
        endpoint_path = f"{site_path}/_api/web/GetFileByServerRelativeUrl('{escaped_path}')/$value"
        download_url = f"https://{parsed.netloc}{endpoint_path}"
        return SharePointFile(
            source_url=str(url),
            download_url=download_url,
            filename=filename,
            server_relative_path=server_path,
            tenant_host=host,
        )
    except (TypeError, ValueError, UnicodeError):
        return None


def is_videomanifest_url(url: str) -> bool:
    """Return True if `url` is a Microsoft SharePoint/Stream DASH videomanifest URL."""
    try:
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme.lower() != "https"
            or parsed.port not in (None, 443)
            or parsed.username is not None
            or parsed.password is not None
            or not _is_ms_video_host(host)
        ):
            return False
        return "/transform/videomanifest" in (parsed.path or "").lower()
    except (TypeError, ValueError, UnicodeError):
        return False


def clean_videomanifest_url(url: str) -> str:
    """Trim extraneous query parameters after `format=dash` for yt-dlp compatibility."""
    text = str(url or "").strip()
    anchor = "format=dash"
    if anchor in text:
        idx = text.find(anchor)
        return text[: idx + len(anchor)]
    return text


def transform_url_to_videomanifest(transform_url: str) -> Optional[str]:
    """Convert a SharePoint `g_fileInfo['.transformUrl']` into a DASH manifest URL."""
    try:
        raw = str(transform_url or "").strip()
        if not raw.startswith("https://"):
            return None
        parsed = urlsplit(raw)
        if not _is_ms_video_host(parsed.hostname or ""):
            return None
        new_path = re.sub(r"/transform/.*$", "/transform/videomanifest", parsed.path)
        if "/transform/videomanifest" not in new_path:
            return None
        qs = parse_qs(parsed.query, keep_blank_values=True)
        flat = {k: v[-1] for k, v in qs.items()}
        flat["part"] = "index"
        flat["format"] = "dash"
        return clean_videomanifest_url(
            urlunsplit((parsed.scheme, parsed.netloc, new_path, urlencode(flat), ""))
        )
    except (TypeError, ValueError):
        return None


_TRANSFORM_URL_RE = re.compile(
    r'["\']\.(?:transformUrl|providerCdnTransformUrl)["\']\s*:\s*["\'](https?:(?:\\/|/)[^"\']+)["\']'
)


def extract_manifest_from_html(html: str) -> Optional[str]:
    """Fast-path: extract a DASH videomanifest URL from SharePoint page HTML."""
    if not html:
        return None
    match = _TRANSFORM_URL_RE.search(html)
    if not match:
        return None
    raw = match.group(1)
    # Handle JSON-escaped slashes or unicode escapes (\u0026 -> &)
    try:
        unescaped = json.loads(f'"{raw}"')
    except (ValueError, TypeError):
        unescaped = raw.replace("\\/", "/").replace("\\u0026", "&")
    return transform_url_to_videomanifest(unescaped)


def _unique_sharepoint_filename(url: str, raw_name: str = "") -> str:
    """Build a collision-free Windows-safe filename for a SharePoint video link."""
    import hashlib
    from utils import sanitize_filename
    name = str(raw_name or "").strip()
    for suffix in (" - SharePoint", " - OneDrive", " - Microsoft Stream"):
        if name.endswith(suffix):
            name = name[: -len(suffix)].strip()
    if name:
        safe = sanitize_filename(name)
        stem, ext = posixpath.splitext(safe)
        if ext.lower() not in (".mp4", ".mkv", ".webm", ".mov"):
            return f"{stem}.mp4" if stem else f"{safe}.mp4"
        return safe
    digest = hashlib.blake2s(url.encode("utf-8", "ignore"), digest_size=4).hexdigest()
    return f"SharePoint Video {digest}.mp4"


def extract_manifest_and_name_via_browser(
    url: str,
    cookie_header: str = "",
    user_agent: str = "",
    timeout_ms: int = 35_000,
) -> tuple[Optional[str], str]:
    """Load a SharePoint video page in Playwright using user cookies and return (manifest_url, filename)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None, _unique_sharepoint_filename(url)

    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return None, _unique_sharepoint_filename(url)

    cookies = []
    for part in (cookie_header or "").split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, val = part.split("=", 1)
        name, val = name.strip(), val.strip()
        if name:
            cookies.append({
                "name": name, "value": val,
                "domain": host, "path": "/", "secure": True,
            })

    browser = None
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx_kwargs = {}
            if user_agent:
                ctx_kwargs["user_agent"] = user_agent
            context = browser.new_context(**ctx_kwargs)
            if cookies:
                context.add_cookies(cookies)
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_function(
                    "() => window.g_fileInfo && (window.g_fileInfo['.transformUrl'] || window.g_fileInfo['.providerCdnTransformUrl'])",
                    timeout=12_000,
                )
            except Exception:
                pass
            info = page.evaluate(
                """() => ({
                    transformUrl: (window.g_fileInfo && (window.g_fileInfo['.transformUrl'] || window.g_fileInfo['.providerCdnTransformUrl'])) || '',
                    fileName: (window.g_fileInfo && window.g_fileInfo.FileLeafRef) || document.title || ''
                })"""
            ) or {}
            browser.close()
            browser = None
            manifest = transform_url_to_videomanifest(info.get("transformUrl", ""))
            return manifest, _unique_sharepoint_filename(url, info.get("fileName", ""))
    except Exception as exc:
        logger.warning("[SHAREPOINT] Browser g_fileInfo extraction failed: %s", exc)
        return None, _unique_sharepoint_filename(url)
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass


def extract_manifest_via_browser(url: str, cookie_header: str = "", user_agent: str = "",
                                 timeout_ms: int = 35_000) -> Optional[str]:
    """Fallback: load the SharePoint page in Playwright using user cookies and read g_fileInfo."""
    manifest, _name = extract_manifest_and_name_via_browser(
        url, cookie_header=cookie_header, user_agent=user_agent, timeout_ms=timeout_ms
    )
    return manifest
