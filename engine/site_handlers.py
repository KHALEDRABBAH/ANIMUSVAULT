"""
Site specific handlers for extracting direct links from known cloud storage
and file-hosting services (Google Drive, Dropbox, OneDrive, GitHub,
HuggingFace, MediaFire, Pixeldrain, Gofile, Sendspace, FileDitch).
"""

from __future__ import annotations

import base64
import logging
import re
from typing import Optional, List
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
from engine.integrity import redact_text_urls

logger = logging.getLogger(__name__)

SESSION_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


def _safe_session_request(session: requests.Session, method: str, url: str,
                          *, headers=None, timeout: int = 15, stream: bool = False,
                          max_redirects: int = 6):
    """Perform an SSRF-guarded HTTP request with manual redirect validation."""
    from engine.downloader import _validate_url
    current = url
    req_fn = session.post if method.upper() == "POST" else session.get
    for _ in range(max_redirects + 1):
        if not _validate_url(current):
            raise ValueError("Blocked unsafe URL or redirect in site handler.")
        resp = req_fn(
            current,
            headers=headers or SESSION_HEADERS,
            allow_redirects=False,
            stream=stream,
            timeout=timeout,
        )
        status = getattr(resp, "status_code", 200)
        if status in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location") or resp.headers.get("location")
            resp.close()
            if not location:
                return None
            current = urljoin(current, location)
            req_fn = session.get if status in (301, 302, 303) else req_fn
            continue
        return resp
    raise ValueError("Too many redirects in site handler.")


class BaseSiteHandler:
    domains: List[str] = []

    @classmethod
    def matches(cls, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower().rstrip(".")
        return any(host == d or host.endswith("." + d) for d in cls.domains)

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        raise NotImplementedError


class GoogleDriveHandler(BaseSiteHandler):
    """Extract direct download URLs from Google Drive and Google Docs/Sheets/Slides.

    Handles:
      - drive.google.com/file/d/<ID>/view
      - drive.google.com/open?id=<ID>
      - drive.google.com/uc?id=<ID>
      - drive.usercontent.google.com/download?id=<ID>
      - docs.google.com/{document,spreadsheets,presentation}/d/<ID>
      - Large-file virus-scan confirmation pages (parses #download-form inputs)
    """

    domains = ["drive.google.com", "drive.usercontent.google.com", "docs.google.com"]

    _FILE_ID_RE = re.compile(r"/file/d/([a-zA-Z0-9_-]{10,})")
    _DOCS_RE = re.compile(r"/(document|spreadsheets|presentation)/d/([a-zA-Z0-9_-]{10,})")
    _DOCS_EXPORT_FORMAT = {
        "document": "docx",
        "spreadsheets": "xlsx",
        "presentation": "pptx",
    }

    @classmethod
    def matches(cls, url: str) -> bool:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        if host in ("drive.google.com", "drive.usercontent.google.com"):
            return True
        if host == "docs.google.com":
            return bool(cls._DOCS_RE.search(parsed.path or ""))
        return False

    @classmethod
    def extract_file_id(cls, url: str) -> Optional[str]:
        parsed = urlsplit(url)
        match = cls._FILE_ID_RE.search(parsed.path or "")
        if match:
            return match.group(1)
        qs = parse_qs(parsed.query)
        file_id = (qs.get("id") or [""])[0].strip()
        if file_id and re.fullmatch(r"[a-zA-Z0-9_-]{10,}", file_id):
            return file_id
        return None

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")

        # Google Docs / Sheets / Slides -> official export endpoint
        if host == "docs.google.com":
            doc_match = self._DOCS_RE.search(parsed.path or "")
            if not doc_match:
                return None
            doc_type, doc_id = doc_match.group(1), doc_match.group(2)
            fmt = self._DOCS_EXPORT_FORMAT.get(doc_type, "pdf")
            return f"https://docs.google.com/{doc_type}/d/{doc_id}/export?format={fmt}"

        file_id = self.extract_file_id(url)
        if not file_id:
            return None

        # Primary direct endpoint (bypasses legacy redirect for most files)
        candidate = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
        try:
            resp = None
            current = candidate
            from engine.downloader import _validate_url
            for _ in range(6):
                if not _validate_url(current):
                    logger.warning("[GDRIVE] Blocked unsafe redirect target")
                    return None
                resp = session.get(
                    current, headers=SESSION_HEADERS, stream=True,
                    allow_redirects=False, timeout=20,
                )
                status = getattr(resp, "status_code", 200)
                if status in (301, 302, 303, 307, 308):
                    location = resp.headers.get("Location") or resp.headers.get("location")
                    resp.close()
                    if not location:
                        return None
                    current = urljoin(current, location)
                    continue
                break
            if resp is None:
                return candidate
            try:
                ct = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                cd = resp.headers.get("content-disposition", "")
                if "attachment" in cd or (ct and ct != "text/html"):
                    return str(resp.url)

                # Large files or unconfirmed downloads return an HTML confirmation form
                html = resp.text[:250_000]
                confirmed = self._parse_confirmation_form(html, str(resp.url))
                if confirmed:
                    return confirmed
            finally:
                resp.close()
        except Exception as e:
            logger.warning("[GDRIVE] %s", redact_text_urls(str(e)))
        return candidate

    @staticmethod
    def _parse_confirmation_form(html: str, base_url: str) -> Optional[str]:
        soup = BeautifulSoup(html, "html.parser")
        form = soup.select_one("form#download-form, form[action*='download']")
        if not form or not form.get("action"):
            return None
        action = urljoin(base_url, str(form["action"]))
        params = {}
        for inp in form.select("input[name]"):
            name = inp.get("name")
            if name:
                params[str(name)] = str(inp.get("value", ""))
        if not params:
            return None
        parts = urlsplit(action)
        existing_qs = parse_qs(parts.query, keep_blank_values=True)
        merged = {k: v[-1] for k, v in existing_qs.items()}
        merged.update(params)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(merged), ""))


class DropboxHandler(BaseSiteHandler):
    """Convert Dropbox share links (/s/..., /scl/fi/...) into direct downloads."""

    domains = ["dropbox.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        parts = urlsplit(url)
        qs = parse_qs(parts.query, keep_blank_values=True)
        flat = {k: v[-1] for k, v in qs.items() if k.lower() != "raw"}
        flat["dl"] = "1"
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(flat), ""))


class OneDriveHandler(BaseSiteHandler):
    """Convert OneDrive share links (1drv.ms / onedrive.live.com) to direct downloads."""

    domains = ["onedrive.live.com", "1drv.ms"]

    @staticmethod
    def _encode_share_url(share_url: str) -> str:
        encoded = base64.urlsafe_b64encode(share_url.encode("utf-8")).decode("ascii").rstrip("=")
        return f"https://api.onedrive.com/v1.0/shares/u!{encoded}/root/content"

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        if host == "onedrive.live.com" and "/download" in (parts.path or "").lower():
            return url
        return self._encode_share_url(url)


class GitHubHandler(BaseSiteHandler):
    """Convert GitHub /blob/ file pages into raw.githubusercontent.com direct URLs."""

    domains = ["github.com"]
    _BLOB_RE = re.compile(r"^/([^/]+)/([^/]+)/blob/(.+)$")

    @classmethod
    def matches(cls, url: str) -> bool:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        return host == "github.com" and bool(cls._BLOB_RE.match(parsed.path or ""))

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        parsed = urlsplit(url)
        match = self._BLOB_RE.match(parsed.path or "")
        if not match:
            return None
        owner, repo, rest = match.group(1), match.group(2), match.group(3)
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{rest}"


class HuggingFaceHandler(BaseSiteHandler):
    """Convert HuggingFace /blob/ pages into direct /resolve/ download URLs."""

    domains = ["huggingface.co"]

    @classmethod
    def matches(cls, url: str) -> bool:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().rstrip(".")
        return (host == "huggingface.co" or host.endswith(".huggingface.co")) and "/blob/" in (parsed.path or "")

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        parts = urlsplit(url)
        new_path = parts.path.replace("/blob/", "/resolve/", 1)
        qs = parse_qs(parts.query, keep_blank_values=True)
        flat = {k: v[-1] for k, v in qs.items()}
        flat.setdefault("download", "true")
        return urlunsplit((parts.scheme, parts.netloc, new_path, urlencode(flat), ""))


class MediafireHandler(BaseSiteHandler):
    domains = ["mediafire.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        from engine.downloader import _validate_url
        try:
            resp = _safe_session_request(session, "GET", url, timeout=15)
            if resp is None:
                return None
            try:
                soup = BeautifulSoup(resp.text, "html.parser")
                btn = soup.select_one("a#downloadButton, a.input.popsok")
                if btn and btn.get("href"):
                    target = urljoin(str(getattr(resp, "url", "") or url), str(btn["href"]))
                    return target if _validate_url(target) else None
            finally:
                resp.close()
        except Exception as e:
            logger.warning("[MEDIAFIRE] %s", redact_text_urls(str(e)))
        return None


class PixeldrainHandler(BaseSiteHandler):
    domains = ["pixeldrain.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        match = re.search(r"/u/([a-zA-Z0-9]+)", url)
        if match:
            return f"https://pixeldrain.com/api/file/{match.group(1)}?download"
        return None


class GofileHandler(BaseSiteHandler):
    domains = ["gofile.io"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        from engine.downloader import _validate_url
        match = re.search(r"/d/([a-zA-Z0-9]+)", url)
        if not match:
            return None
        content_id = match.group(1)
        try:
            # Gofile v2 API creates guest accounts via POST; fall back to GET if needed.
            token_resp = _safe_session_request(session, "POST", "https://api.gofile.io/accounts", timeout=10)
            token = ""
            if token_resp is not None:
                try:
                    token = (token_resp.json().get("data") or {}).get("token", "")
                finally:
                    token_resp.close()
            if not token:
                token_resp = _safe_session_request(session, "GET", "https://api.gofile.io/accounts", timeout=10)
                if token_resp is not None:
                    try:
                        token = (token_resp.json().get("data") or {}).get("token", "")
                    finally:
                        token_resp.close()
            api = _safe_session_request(
                session, "GET",
                f"https://api.gofile.io/contents/{content_id}?wt=4fd6sg89d7s6",
                headers={"Authorization": f"Bearer {token}", **SESSION_HEADERS},
                timeout=15,
            )
            if api is None:
                return None
            try:
                data = api.json().get("data", {})
            finally:
                api.close()
            children = data.get("children", {})
            if children:
                first = list(children.values())[0]
                link = first.get("link")
                return link if (link and _validate_url(link)) else None
        except Exception as e:
            logger.warning("[GOFILE] %s", redact_text_urls(str(e)))
        return None


class SendspaceHandler(BaseSiteHandler):
    domains = ["sendspace.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        from engine.downloader import _validate_url
        try:
            resp = _safe_session_request(session, "GET", url, timeout=15)
            if resp is None:
                return None
            try:
                soup = BeautifulSoup(resp.text, "html.parser")
                link = soup.select_one("a#download_button")
                if link and link.get("href"):
                    target = urljoin(str(getattr(resp, "url", "") or url), str(link["href"]))
                    return target if _validate_url(target) else None
            finally:
                resp.close()
        except Exception as e:
            logger.warning("[SENDSPACE] %s", redact_text_urls(str(e)))
        return None


class FileDitchHandler(BaseSiteHandler):
    domains = ["fileditch.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        from engine.downloader import _validate_url
        try:
            resp = _safe_session_request(session, "GET", url, timeout=15)
            if resp is None:
                return None
            try:
                soup = BeautifulSoup(resp.text, "html.parser")
                link = soup.select_one("a.btn-primary[href]")
                if link:
                    target = urljoin(str(getattr(resp, "url", "") or url), str(link["href"]))
                    return target if _validate_url(target) else None
            finally:
                resp.close()
        except Exception as e:
            logger.warning("[FILEDITCH] %s", redact_text_urls(str(e)))
        return None


SITE_HANDLERS: List[BaseSiteHandler] = [
    GoogleDriveHandler(),
    DropboxHandler(),
    OneDriveHandler(),
    GitHubHandler(),
    HuggingFaceHandler(),
    MediafireHandler(),
    PixeldrainHandler(),
    GofileHandler(),
    SendspaceHandler(),
    FileDitchHandler(),
]
