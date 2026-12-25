"""
Site specific handlers for extracting direct links from known hosts.
"""

from __future__ import annotations

import logging
import re
from typing import Optional, List
import requests
from bs4 import BeautifulSoup
from integrity import redact_text_urls

logger = logging.getLogger(__name__)

SESSION_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

class BaseSiteHandler:
    domains: List[str] = []

    @classmethod
    def matches(cls, url: str) -> bool:
        from urllib.parse import urlparse
        host = urlparse(url).hostname or ""
        return any(d in host for d in cls.domains)

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        raise NotImplementedError


class MediafireHandler(BaseSiteHandler):
    domains = ["mediafire.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        try:
            resp = session.get(url, headers=SESSION_HEADERS, timeout=15)
            soup = BeautifulSoup(resp.text, "html.parser")
            btn = soup.select_one("a#downloadButton, a.input.popsok")
            if btn and btn.get("href"):
                return btn["href"]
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
        match = re.search(r"/d/([a-zA-Z0-9]+)", url)
        if not match:
            return None
        content_id = match.group(1)
        try:
            token_resp = session.get("https://api.gofile.io/accounts", timeout=10)
            token = token_resp.json().get("data", {}).get("token", "")
            api = session.get(
                f"https://api.gofile.io/contents/{content_id}?wt=4fd6sg89d7s6",
                headers={"Authorization": f"Bearer {token}", **SESSION_HEADERS},
                timeout=15,
            )
            data = api.json().get("data", {})
            children = data.get("children", {})
            if children:
                first = list(children.values())[0]
                return first.get("link")
        except Exception as e:
            logger.warning("[GOFILE] %s", redact_text_urls(str(e)))
        return None

class SendspaceHandler(BaseSiteHandler):
    domains = ["sendspace.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        try:
            resp = session.get(url, headers=SESSION_HEADERS, timeout=15)
            soup = BeautifulSoup(resp.text, "html.parser")
            link = soup.select_one("a#download_button")
            if link and link.get("href"):
                return link["href"]
        except Exception as e:
            logger.warning("[SENDSPACE] %s", redact_text_urls(str(e)))
        return None

class FileDitchHandler(BaseSiteHandler):
    domains = ["fileditch.com"]

    def extract(self, url: str, session: requests.Session) -> Optional[str]:
        try:
            resp = session.get(url, headers=SESSION_HEADERS, timeout=15)
            soup = BeautifulSoup(resp.text, "html.parser")
            link = soup.select_one("a.btn-primary[href]")
            if link:
                return link["href"]
        except Exception as e:
            logger.warning("[FILEDITCH] %s", redact_text_urls(str(e)))
        return None

SITE_HANDLERS: List[BaseSiteHandler] = [
    MediafireHandler(),
    PixeldrainHandler(),
    GofileHandler(),
    SendspaceHandler(),
    FileDitchHandler(),
]

