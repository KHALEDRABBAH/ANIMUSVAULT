"""Web content discovery engine (sections 5-6).

The engine is the single orchestrator: it fetches (bounded), parses once,
runs cheap strategies, and only escalates to the browser strategy when they
are insufficient. All security validation, dedupe, classification sinking,
and caps live HERE — strategies stay pure analysis passes.

Scope rules (conservative):
  - only same-site links by default (external links need an explicit
    download attribute or structured-metadata endorsement)
  - no crawling of discovered pages — one page, one analysis
  - hard caps on results
"""
from __future__ import annotations

import logging
from typing import Callable, Optional, List, Set
from urllib.parse import urljoin, urlsplit, unquote

from bs4 import BeautifulSoup
from engine.integrity import redact_url, redact_text_urls

from discovery.models import (
    DiscoveredResource, DiscoveryResult, ResourceKind, Confidence,
)
from discovery.classifier import classify_resource, _normalize_mime
from discovery.strategies import (
    PageContext, StaticHTMLStrategy, MediaDOMStrategy, MetadataStrategy,
)

logger = logging.getLogger(__name__)

MAX_PAGE_BYTES = 2 * 1024 * 1024     # never parse more than 2 MB of HTML
MAX_RESOURCES = 300
MAX_IMAGES = 80
SIZE_PROBE_LIMIT = 12                # bounded HEAD probing
SIZE_PROBE_TIMEOUT = 5.0
# escalate to the browser only when cheap layers found (almost) nothing
BROWSER_ESCALATION_THRESHOLD = 0

_SKIP_SCHEMES = ("javascript:", "mailto:", "tel:", "data:", "about:", "#")

_SIZE_UNITS = {"b": 1, "kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4}


def _parse_size_text(raw: str) -> int:
    """'980 MB' / '1.2GB' / '102400' -> bytes (0 when unparseable)."""
    raw = (raw or "").strip().lower()
    import re as _re
    m = _re.match(r"^([\d.,]+)\s*([a-z]*)$", raw)
    if not m:
        return 0
    number = m.group(1).replace(",", "")
    try:
        value = float(number)
    except ValueError:
        return 0
    unit = m.group(2) or "b"
    multiplier = _SIZE_UNITS.get(unit.rstrip("s"), 1)
    return int(value * multiplier)


def _same_site(url_a: str, url_b: str) -> bool:
    """Conservative same-site heuristic (hostname suffix match)."""
    try:
        ha = (urlsplit(url_a).hostname or "").lower().rstrip(".")
        hb = (urlsplit(url_b).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not ha or not hb:
        return False
    if ha == hb:
        return True
    return ha.endswith("." + hb) or hb.endswith("." + ha)


def _url_basename(url: str) -> str:
    try:
        path = unquote(urlsplit(url).path)
    except ValueError:
        return ""
    return path.rsplit("/", 1)[-1]


class DiscoveryEngine:
    """Analyzes ONE page and returns candidate downloadable resources."""

    def __init__(self, session=None, url_validator: Optional[Callable[[str], bool]] = None,
                 cookies: Optional[dict] = None):
        # session: requests-like session (cloudscraper in production,
        # plain requests.Session in tests)
        self._session = session
        self._url_validator = url_validator
        self._cookies = cookies or {}
        self._strategies = [StaticHTMLStrategy(), MediaDOMStrategy(), MetadataStrategy()]

    # ------------------------------------------------------------------
    def analyze(
        self,
        page_url: str,
        probe_sizes: bool = True,
        observe_requests: Optional[Callable[[str], None]] = None,
        allow_browser: bool = False,
    ) -> DiscoveryResult:
        result = DiscoveryResult(page_url=page_url)

        html, final_url, page_mime = self._fetch(page_url, observe_requests)

        # A direct non-HTML resource: single-resource result
        if page_mime and "html" not in page_mime:
            kind, conf, detail = classify_resource(final_url, page_mime)
            result.resources.append(DiscoveredResource(
                name=_url_basename(final_url) or "download",
                url=final_url, kind=kind, mime_type=page_mime,
                source_domain=urlsplit(final_url).hostname or "",
                directly_downloadable=kind.selectable,
                confidence=conf, discovery_method="direct-fetch",
                detail=detail,
            ))
            return result

        if not html:
            result.notes.append("Could not fetch the page.")
            if allow_browser:
                self._run_browser_strategy(page_url, result)
                if result.downloadable:
                    result.notes.append("Found via browser-assisted analysis.")
            return result
        result.page_url = final_url

        soup = BeautifulSoup(html, "html.parser")
        result.page_title = (soup.title.get_text(strip=True) if soup.title else "") or final_url

        # Section 9: detect a login form on the page — resources may need auth
        if self._has_login_form(soup):
            result.notes.append(
                "This page contains a sign-in form; some resources may require authentication.")

        seen: Set[str] = set()

        # ---- cheap strategies (layers 1-3) -----------------------------
        ctx = PageContext(
            page_url=final_url, soup=soup, result=result,
            is_allowed=self._allowed, is_same_site=_same_site,
            add_resource=lambda *a, **k: self._add(result, seen, *a, **k),
            image_budget=[MAX_IMAGES],
        )
        for strategy in self._strategies:
            strategy._try_run(ctx)

        # ---- hard cap -------------------------------------------------
        if len(result.resources) > MAX_RESOURCES:
            result.notes.append(f"Page had more than {MAX_RESOURCES} resources; list was truncated.")
            result.resources = result.resources[:MAX_RESOURCES]

        # ---- escalation: browser strategy only when cheap found nothing
        if allow_browser and len(result.downloadable) <= BROWSER_ESCALATION_THRESHOLD:
            self._run_browser_strategy(final_url, result)

        if probe_sizes:
            self._probe_sizes(result)

        if not result.resources:
            result.notes.append("No downloadable resources were found on this page.")
        return result

    # ------------------------------------------------------------------
    def _run_browser_strategy(self, page_url: str, result: DiscoveryResult) -> None:
        from discovery.browser_strategy import BrowserDiscoveryStrategy
        strategy = BrowserDiscoveryStrategy(
            url_validator=self._url_validator,
            cookies=self._cookies or None,
        )
        if not strategy.available():
            result.notes.append("Browser-assisted analysis unavailable (Playwright not installed).")
            return
        try:
            resources, _html, ok = strategy.discover(page_url)
        except Exception as e:
            logger.warning("[DISCOVERY] browser strategy crashed: %s",
                           redact_text_urls(str(e)))
            result.notes.append("Browser-assisted analysis failed.")
            return
        if not ok:
            result.notes.append("Browser-assisted analysis failed.")
            return
        # merge under the same dedupe/classify rules as everything else
        existing = {r.url for r in result.resources}
        for res in resources:
            if res.url in existing:
                continue
            existing.add(res.url)
            result.resources.append(res)
            if len(result.resources) >= MAX_RESOURCES:
                break

    def _fetch(self, url: str, observe_requests=None):
        """Returns (html, final_url, mime). html='' + non-html mime means the
        URL itself is a direct file; html='' + no mime means fetch failure."""
        session = self._session
        if session is None:
            import cloudscraper
            session = cloudscraper.create_scraper()
        try:
            current = url
            resp = None
            for _hop in range(7):
                if not self._allowed(current):
                    logger.warning("[DISCOVERY] Blocked unsafe URL or redirect: %s", redact_url(current))
                    return "", url, ""
                resp = session.get(
                    current, timeout=(10, 20), stream=True,
                    allow_redirects=False, cookies=self._cookies or None,
                )
                status = getattr(resp, "status_code", 200)
                if status in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("Location") or resp.headers.get("location")
                    resp.close()
                    resp = None
                    if not loc:
                        return "", url, ""
                    current = urljoin(current, loc)
                    continue
                break
            if resp is None:
                return "", url, ""
            final_url = str(getattr(resp, "url", "") or current)
            if observe_requests:
                observe_requests(final_url)
            mime = _normalize_mime(resp.headers.get("content-type", ""))
            if mime and "html" not in mime:
                resp.close()
                return "", final_url, mime  # direct file, not a page
            content = b""
            for chunk in resp.iter_content(chunk_size=65536):
                content += chunk
                if len(content) > MAX_PAGE_BYTES:
                    break
            resp.close()
            return content.decode(resp.encoding or "utf-8", "ignore"), final_url, mime
        except Exception as e:
            logger.info("[DISCOVERY] fetch failed for %s: %s",
                        redact_url(url), redact_text_urls(str(e)))
            return "", url, ""

    def _allowed(self, url: str) -> bool:
        if not url.lower().startswith(("http://", "https://")):
            return False
        if self._url_validator is None:
            return True
        try:
            return bool(self._url_validator(url))
        except Exception:
            return False

    def _add(self, result: DiscoveryResult, seen: Set[str], url: str,
             name: str = "", method: str = "", mime: str = "") -> None:
        url = url.split("#", 1)[0]
        if not url or url in seen:
            return
        seen.add(url)
        kind, conf, detail = classify_resource(url, mime, name)
        res = DiscoveredResource(
            name=name or _url_basename(url) or url,
            url=url, kind=kind, mime_type=_normalize_mime(mime),
            source_domain=urlsplit(url).hostname or "",
            directly_downloadable=kind.selectable and kind is not ResourceKind.UNKNOWN,
            confidence=conf, discovery_method=method, detail=detail,
        )
        # merge duplicates seen under different methods
        for existing in result.resources:
            if existing.url == url:
                return
        result.resources.append(res)

    def _has_login_form(self, soup) -> bool:
        """Best-effort detection of an authentication form."""
        try:
            for form in soup.find_all("form"):
                if form.find("input", {"type": "password"}):
                    return True
        except Exception:
            return False
        return False

    def _probe_sizes(self, result: DiscoveryResult) -> None:
        """Bounded HEAD probing for unknown sizes (same-site first).
        401/403 answers also mark the auth requirement (section 9)."""
        candidates = [r for r in result.downloadable if r.size == 0]
        candidates.sort(key=lambda r: 0 if _same_site(r.url, result.page_url) else 1)
        session = self._session
        if session is None:
            import cloudscraper
            session = cloudscraper.create_scraper()
        for res in candidates[:SIZE_PROBE_LIMIT]:
            try:
                cur_url = res.url
                resp = None
                for _hop in range(6):
                    if self._url_validator and not self._url_validator(cur_url):
                        resp = None
                        break
                    resp = session.head(
                        cur_url, timeout=SIZE_PROBE_TIMEOUT,
                        allow_redirects=False, cookies=self._cookies or None,
                    )
                    if resp.status_code in (301, 302, 303, 307, 308):
                        loc = resp.headers.get("Location")
                        resp.close()
                        resp = None
                        if not loc:
                            break
                        cur_url = urljoin(cur_url, loc)
                        continue
                    break
                if resp is None:
                    continue
                if resp.status_code in (401, 403):
                    res.auth_required = True
                    continue
                cl = resp.headers.get("content-length")
                ct = _normalize_mime(resp.headers.get("content-type", ""))
                if cl and cl.isdigit():
                    res.size = int(cl)
                if ct and not res.mime_type and "html" not in ct:
                    res.mime_type = ct
                    kind, conf, detail = classify_resource(res.url, ct, res.name)
                    if conf == Confidence.HIGH:
                        res.kind, res.confidence, res.detail = kind, conf, detail
            except Exception:
                continue  # size stays unknown; never fatal
