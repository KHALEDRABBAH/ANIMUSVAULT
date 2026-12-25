"""Discovery strategies (sections 5-6).

Each strategy is an independent analysis pass over one page, behind a single
interface. The engine orchestrates cheap strategies first and only escalates
to expensive ones (browser) when they are insufficient.

  Layer 1  StaticHTMLStrategy   — <a href> links
  Layer 2  MediaDOMStrategy     — <video>/<audio>/<source>/<img>/<iframe>
  Layer 3  MetadataStrategy     — OpenGraph + JSON-LD
  Layer 4/5 BrowserDiscoveryStrategy — Playwright render + network observation
  Layer 6  site handlers        — consumed by LinkResolver before discovery

Strategies never fetch, never crawl, never validate security policy — those
responsibilities stay with the engine (single source of truth).
"""
from __future__ import annotations

import json
import logging
from typing import List, Optional
from urllib.parse import urljoin

from discovery.models import (
    DiscoveredResource, DiscoveryResult, ResourceKind, Confidence,
)

logger = logging.getLogger(__name__)

_SKIP_SCHEMES = ("javascript:", "mailto:", "tel:", "data:", "about:", "#")


class PageContext:
    """Everything a strategy needs about the page under analysis."""

    def __init__(self, page_url: str, soup, result: DiscoveryResult,
                 is_allowed, is_same_site, add_resource,
                 image_budget: List[int]):
        self.page_url = page_url        # final URL after redirects
        self.soup = soup
        self.result = result
        self.is_allowed = is_allowed    # callable(url) -> bool (SSRF policy)
        self.is_same_site = is_same_site
        self.add_resource = add_resource  # engine dedupe+classify sink
        self.image_budget = image_budget  # mutable [remaining] images cap

    def spend_image(self) -> bool:
        if self.image_budget[0] <= 0:
            return False
        self.image_budget[0] -= 1
        return True


def _looks_like_filename(text: str) -> bool:
    t = (text or "").strip()
    if not t or len(t) > 120 or "\n" in t:
        return False
    return "." in t and " " not in t.strip()


class BaseStrategy:
    """Interface: run(ctx) populates ctx.result. Failures are logged and
    never propagate — one bad strategy must not kill the analysis."""

    name = "base"

    def run(self, ctx: PageContext) -> None:
        raise NotImplementedError

    def _try_run(self, ctx: PageContext) -> None:
        try:
            self.run(ctx)
        except Exception as e:  # noqa: BLE001 — strategy isolation boundary
            logging.getLogger(__name__).warning(
                "[DISCOVERY] strategy %s failed: %s", self.name, e)


class StaticHTMLStrategy(BaseStrategy):
    """Layer 1: plain anchor links. External links require an explicit
    download attribute; internal navigation links become WEBPAGE entries."""

    name = "static-html"

    def run(self, ctx: PageContext) -> None:
        for a in ctx.soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or any(href.lower().startswith(s) for s in _SKIP_SCHEMES):
                continue
            absolute = urljoin(ctx.page_url, href)
            if not ctx.is_allowed(absolute):
                continue
            text = a.get_text(" ", strip=True)
            from urllib.parse import unquote, urlsplit
            name = text if _looks_like_filename(text) else \
                unquote(urlsplit(absolute).path.rsplit("/", 1)[-1])
            has_download_attr = a.has_attr("download")
            if not ctx.is_same_site(absolute, ctx.page_url) and not has_download_attr:
                continue  # external link without explicit download intent
            if "/image" in (a.get("type") or "").lower():
                if not ctx.spend_image():
                    continue
            ctx.add_resource(absolute, name=name,
                             method="download-link" if has_download_attr else "link",
                             mime=a.get("type", ""))


class MediaDOMStrategy(BaseStrategy):
    """Layer 2: media elements and structural DOM inspection."""

    name = "media-dom"

    def run(self, ctx: PageContext) -> None:
        from urllib.parse import unquote, urlsplit

        def _basename(u):
            return unquote(urlsplit(u).path.rsplit("/", 1)[-1])

        for tag_name in ("video", "audio"):
            for tag in ctx.soup.find_all(tag_name):
                src = tag.get("src") or tag.get("data-src")
                if src:
                    ctx.add_resource(urljoin(ctx.page_url, src),
                                     name=_basename(src),
                                     method=f"{tag_name}-tag", mime=tag.get("type", ""))
                for source in tag.find_all("source", src=True):
                    ctx.add_resource(urljoin(ctx.page_url, source["src"]),
                                     name=_basename(source["src"]),
                                     method=f"{tag_name}-source",
                                     mime=source.get("type", ""))
                poster = tag.get("poster")
                if poster and ctx.spend_image():
                    ctx.add_resource(urljoin(ctx.page_url, poster),
                                     name=_basename(poster),
                                     method="poster", mime="")

        for img in ctx.soup.find_all("img"):
            src = img.get("src") or img.get("data-src")
            if not src or not ctx.spend_image():
                continue
            ctx.add_resource(urljoin(ctx.page_url, src),
                             name=_basename(src) or (img.get("alt") or ""),
                             method="img-tag", mime="")

        for frame in ctx.soup.find_all("iframe", src=True):
            src = frame["src"].strip()
            if not src or src.startswith(_SKIP_SCHEMES):
                continue
            absolute = urljoin(ctx.page_url, src)
            if not ctx.is_allowed(absolute):
                continue
            # Embedded pages: reported, but never auto-selectable
            ctx.add_resource(absolute,
                             name=_basename(absolute) or "embedded page",
                             method="iframe", mime="text/html")


class MetadataStrategy(BaseStrategy):
    """Layer 3: OpenGraph and JSON-LD structured metadata."""

    name = "metadata"

    def run(self, ctx: PageContext) -> None:
        self._collect_opengraph(ctx)
        self._collect_jsonld(ctx)

    def _collect_opengraph(self, ctx: PageContext) -> None:
        og = {}
        for meta in ctx.soup.find_all("meta"):
            key = (meta.get("property") or meta.get("name") or "").lower()
            if key.startswith("og:") and meta.get("content"):
                og[key] = meta.get("content").strip()
        if not og:
            return
        from urllib.parse import unquote, urlsplit
        title = og.get("og:title", "")
        og_media = [
            ("og:video:secure_url", "opengraph", "video"),
            ("og:video:url", "opengraph", "video"),
            ("og:video", "opengraph", "video"),
            ("og:audio:secure_url", "opengraph", "audio"),
            ("og:audio", "opengraph", "audio"),
            ("og:image:secure_url", "opengraph", "image"),
            ("og:image", "opengraph", "image"),
        ]
        for prop, method, kind_name in og_media:
            value = og.get(prop)
            if not value:
                continue
            absolute = urljoin(ctx.page_url, value)
            if not ctx.is_allowed(absolute):
                continue
            mime = og.get("og:video:type") if kind_name == "video" else \
                og.get("og:audio:type") if kind_name == "audio" else \
                og.get("og:image:type", "")
            ctx.add_resource(absolute,
                             name=unquote(urlsplit(absolute).path.rsplit("/", 1)[-1])
                                   or title or kind_name,
                             method=method, mime=mime)

    def _collect_jsonld(self, ctx: PageContext) -> None:
        from discovery.engine import _parse_size_text
        from urllib.parse import unquote, urlsplit
        for script in ctx.soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            items = data if isinstance(data, list) else [data]
            for item in items:
                if not isinstance(item, dict):
                    continue
                types = item.get("@type") or ""
                if isinstance(types, list):
                    types = " ".join(types)
                t = str(types).lower()
                media_types = ("videoobject", "audioobject", "imageobject",
                               "mediaobject", "dataset")
                if not any(m in t for m in media_types):
                    continue
                for key in ("contentUrl", "url"):
                    value = item.get(key)
                    if not value or not isinstance(value, str):
                        continue
                    absolute = urljoin(ctx.page_url, value)
                    if not ctx.is_allowed(absolute):
                        continue
                    mime = item.get("encodingFormat") or ""
                    name = item.get("name") or \
                        unquote(urlsplit(absolute).path.rsplit("/", 1)[-1])
                    size = _parse_size_text(str(item.get("contentSize")
                                                or item.get("fileSize") or ""))
                    ctx.add_resource(absolute, name=name, method="json-ld", mime=mime)
                    if size:
                        for r in ctx.result.resources:
                            if r.url == absolute:
                                r.size = size
