"""Browser-assisted discovery strategy (sections 5-6, layers 4+5).

Renders the page in headless Chromium, observes the network requests the
page itself makes (layer 4), and parses the rendered DOM (layer 5).

Lifecycle guarantees:
  - TargetClosedError / context or page closure / timeouts are contained
  - the browser is ALWAYS closed in a finally block
  - nothing returned depends on the browser staying alive (URLs + cookies
    are plain data by the time this returns)
  - cancellation via stop_event between waits

Scope guarantee: only requests initiated by the user-requested page are
observed; every candidate URL still passes the engine's SSRF validator.

Only invoked by the engine when cheap strategies found nothing significant
— never launched for normal pages.
"""
from __future__ import annotations

import logging
from typing import Callable, List, Optional, Set
from urllib.parse import urljoin, urlsplit, unquote

from bs4 import BeautifulSoup
from engine.integrity import redact_text_urls

from discovery.models import (
    DiscoveredResource, DiscoveryResult, ResourceKind, Confidence,
)
from discovery.classifier import classify_resource, _normalize_mime

logger = logging.getLogger(__name__)

MAX_OBSERVED = 200
_RENDER_TIMEOUT_MS = 30_000
_STABLE_CHECKS = 4

_STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
window.chrome = { runtime: {} };
"""


class _NetworkObservation:
    """Layer 4: records responses the page itself initiates."""

    def __init__(self):
        self.entries = []   # (url, mime, status, resource_type)

    def on_response(self, response):
        try:
            if len(self.entries) >= MAX_OBSERVED:
                return
            url = response.url
            mime = _normalize_mime(response.headers.get("content-type", ""))
            if not mime or "html" in mime or "text/css" in mime:
                return
            self.entries.append((url, mime, response.status,
                                 response.request.resource_type))
        except Exception:
            pass


class BrowserDiscoveryStrategy:
    """Renders a page and returns discovered resources. All browser state is
    discarded before returning."""

    name = "browser"

    def __init__(self, url_validator: Optional[Callable[[str], bool]] = None,
                 stop_event=None, cookies: Optional[dict] = None):
        self._url_validator = url_validator
        self._stop_event = stop_event
        self._cookies = cookies or {}

    def available(self) -> bool:
        try:
            import playwright  # noqa: F401
            return True
        except ImportError:
            return False

    def discover(self, page_url: str) -> tuple:
        """Returns (resources: List[DiscoveredResource], html: str, ok: bool)."""
        if not self._allowed(page_url):
            logger.warning("[BROWSER-DISCOVERY] Blocked unsafe target URL.")
            return [], "", False
        resources: List[DiscoveredResource] = []
        html = ""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return [], "", False

        observation = _NetworkObservation()
        browser = None
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(
                    user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                "AppleWebKit/537.36 (KHTML, like Gecko) "
                                "Chrome/120.0.0.0 Safari/537.36"),
                )
                if self._cookies:
                    parsed_host = (urlsplit(page_url).hostname or "").lower().rstrip(".")
                    if parsed_host:
                        pw_cookies = [
                            {"name": str(k), "value": str(v), "domain": parsed_host, "path": "/"}
                            for k, v in self._cookies.items() if k
                        ]
                        if pw_cookies:
                            try:
                                context.add_cookies(pw_cookies)
                            except Exception:
                                pass
                context.add_init_script(_STEALTH_JS)
                page = context.new_page()
                page.on("response", observation.on_response)
                context.on("page", self._close_popup)

                try:
                    page.goto(page_url, wait_until="domcontentloaded",
                              timeout=_RENDER_TIMEOUT_MS)
                except Exception as e:
                    logger.info("[BROWSER-DISCOVERY] goto issue: %s", redact_text_urls(str(e)))

                # wait until network is quiet (or timeout / cancel)
                self._wait_stable(page)

                try:
                    html = page.content()
                except Exception as e:
                    logger.info("[BROWSER-DISCOVERY] content issue: %s", redact_text_urls(str(e)))

                try:
                    browser.close()
                except Exception:
                    pass
                browser = None
        except Exception as e:
            logger.warning("[BROWSER-DISCOVERY] failed: %s", redact_text_urls(str(e)))
            return [], "", False
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass

        # ---- Layer 4 results: network-observed media -------------------
        seen: Set[str] = set()
        for url, mime, status, rtype in observation.entries:
            if status >= 400 or not self._allowed(url):
                continue
            if url in seen or url == page_url:
                continue
            seen.add(url)
            kind, conf, detail = classify_resource(url, mime)
            if kind is ResourceKind.WEBPAGE:
                continue
            resources.append(DiscoveredResource(
                name=unquote(urlsplit(url).path.rsplit("/", 1)[-1]) or url,
                url=url, kind=kind, mime_type=mime,
                source_domain=urlsplit(url).hostname or "",
                directly_downloadable=kind.selectable,
                confidence=conf, discovery_method="network",
                detail=detail,
            ))

        # ---- Layer 5 results: rendered DOM ------------------------------
        if html:
            soup = BeautifulSoup(html, "html.parser")
            dom_seen: Set[str] = set()
            for tag_name in ("video", "audio"):
                for tag in soup.find_all(tag_name):
                    src = tag.get("src") or tag.get("data-src")
                    if not src:
                        continue
                    absolute = urljoin(page_url, src)
                    if absolute in dom_seen or not self._allowed(absolute):
                        continue
                    dom_seen.add(absolute)
                    kind, conf, detail = classify_resource(
                        absolute, tag.get("type", ""))
                    if kind is ResourceKind.WEBPAGE:
                        continue
                    if self._dedupe_into(resources, absolute, kind, conf,
                                         detail, f"{tag_name}-tag(rendered)"):
                        continue
                    resources.append(DiscoveredResource(
                        name=unquote(urlsplit(absolute).path.rsplit("/", 1)[-1])
                              or absolute,
                        url=absolute, kind=kind,
                        source_domain=urlsplit(absolute).hostname or "",
                        directly_downloadable=kind.selectable,
                        confidence=conf,
                        discovery_method=f"{tag_name}-tag(rendered)",
                        detail=detail,
                    ))
            # merge anything the static parse would have found too
            for a in soup.find_all("a", href=True):
                href = (a["href"] or "").strip()
                if not href or href.startswith("#"):
                    continue
                absolute = urljoin(page_url, href)
                if absolute in dom_seen or not self._allowed(absolute):
                    continue
                dom_seen.add(absolute)
                kind, conf, detail = classify_resource(absolute)
                if kind in (ResourceKind.WEBPAGE, ResourceKind.UNKNOWN):
                    continue
                if self._dedupe_into(resources, absolute, kind, conf,
                                     detail, "link(rendered)"):
                    continue
                resources.append(DiscoveredResource(
                    name=unquote(urlsplit(absolute).path.rsplit("/", 1)[-1])
                          or absolute,
                    url=absolute, kind=kind,
                    source_domain=urlsplit(absolute).hostname or "",
                    directly_downloadable=True,
                    confidence=conf, discovery_method="link(rendered)",
                    detail=detail,
                ))

        return resources[:MAX_OBSERVED], html, True

    # ------------------------------------------------------------------
    def _allowed(self, url: str) -> bool:
        if not url.lower().startswith(("http://", "https://")):
            return False
        if self._url_validator is None:
            return True
        try:
            return bool(self._url_validator(url))
        except Exception:
            return False

    def _dedupe_into(self, resources, url, kind, conf, detail, method) -> bool:
        for existing in resources:
            if existing.url == url:
                return True
        return False

    def _close_popup(self, popup_page) -> None:
        try:
            popup_page.close()
        except Exception:
            pass

    def _wait_stable(self, page) -> None:
        """Wait until the page stops issuing requests (or cancel/timeout)."""
        from playwright.sync_api import TimeoutError as PWTimeout
        try:
            for _ in range(_STABLE_CHECKS):
                if self._stop_event is not None and self._stop_event.is_set():
                    return
                try:
                    page.wait_for_load_state("networkidle",
                                             timeout=5_000)
                    return
                except PWTimeout:
                    continue
                except Exception:
                    return
        except Exception:
            return
