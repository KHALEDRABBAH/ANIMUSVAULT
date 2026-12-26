"""Safe conversion of SharePoint Stream viewer URLs to file endpoints.

The returned endpoint still requires a valid SharePoint session. This module
only recognizes the viewer's server-relative file path; it does not bypass
access controls or fetch the recording.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlsplit


@dataclass(frozen=True)
class SharePointFile:
    source_url: str
    download_url: str
    filename: str
    server_relative_path: str
    tenant_host: str


def parse_stream_url(url: str) -> SharePointFile | None:
    """Convert a SharePoint ``stream.aspx?id=/.../file.mp4`` viewer URL."""
    try:
        parsed = urlsplit(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme.lower() != "https"
            or not host.endswith(".sharepoint.com")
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
        # Preserve the SharePoint web's path, including /sites/... or /teams/...
        # while making the OData file path a single safely encoded argument.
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


_MS_VIDEO_SUFFIXES = (
    ".sharepoint.com",
    ".svc.ms",
    ".microsoftstream.com",
    ".sharepoint.us",
    ".sharepoint.de",
    ".sharepoint.cn",
)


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
            or not any(host.endswith(suffix) and host != suffix.lstrip(".") for suffix in _MS_VIDEO_SUFFIXES)
        ):
            return False
        path = (parsed.path or "").lower()
        return "/transform/videomanifest" in path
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
