"""RSS / Atom auto-download feed parser and SQLite-backed subscription store."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FeedItem:
    item_id: str
    title: str
    url: str


@dataclass
class FeedSubscription:
    url: str
    name: str = ""
    title_regex: str = ""
    enabled: bool = True
    seen_ids: List[str] = field(default_factory=list)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed_entries(xml_bytes: bytes, title_regex: str = "") -> List[FeedItem]:
    """Parse RSS 2.0 or Atom XML safely (no external entities via stdlib ET)."""
    if not xml_bytes:
        return []
    root = ET.fromstring(xml_bytes)
    pattern: Optional[re.Pattern] = re.compile(title_regex, re.IGNORECASE) if title_regex.strip() else None
    items: List[FeedItem] = []

    for elem in root.iter():
        tag = _strip_ns(elem.tag)
        if tag not in ("item", "entry"):
            continue
        title = ""
        link = ""
        item_id = ""
        for child in elem:
            ctag = _strip_ns(child.tag)
            if ctag == "title" and child.text:
                title = child.text.strip()
            elif ctag in ("guid", "id") and child.text:
                item_id = child.text.strip()
            elif ctag == "enclosure":
                enc_url = child.attrib.get("url", "").strip()
                if enc_url:
                    link = enc_url
            elif ctag == "link" and not link:
                href = child.attrib.get("href", "").strip()
                if href:
                    link = href
                elif child.text and child.text.strip():
                    link = child.text.strip()

        if not link:
            continue
        if not item_id:
            item_id = link
        if pattern is not None and not pattern.search(title):
            continue
        items.append(FeedItem(item_id=item_id, title=title or link, url=link))
    return items


class FeedStore:
    """Persist RSS/Atom subscriptions inside the app SQLite settings table."""

    SETTING_KEY = "rss_feeds"
    MAX_SEEN = 500

    def __init__(self, db) -> None:
        self.db = db

    def load(self) -> List[FeedSubscription]:
        raw = self.db.get_setting(self.SETTING_KEY, []) or []
        out: List[FeedSubscription] = []
        for entry in raw:
            if isinstance(entry, dict) and entry.get("url"):
                out.append(FeedSubscription(
                    url=str(entry["url"]),
                    name=str(entry.get("name") or ""),
                    title_regex=str(entry.get("title_regex") or ""),
                    enabled=bool(entry.get("enabled", True)),
                    seen_ids=[str(x) for x in (entry.get("seen_ids") or [])][-self.MAX_SEEN:],
                ))
        return out

    def save(self, subs: List[FeedSubscription]) -> None:
        self.db.set_setting(self.SETTING_KEY, [
            {
                "url": s.url,
                "name": s.name,
                "title_regex": s.title_regex,
                "enabled": s.enabled,
                "seen_ids": s.seen_ids[-self.MAX_SEEN:],
            }
            for s in subs
        ])

    def filter_new_items(self, sub: FeedSubscription, items: List[FeedItem]) -> List[FeedItem]:
        seen = set(sub.seen_ids)
        fresh = [it for it in items if it.item_id not in seen]
        for it in fresh:
            sub.seen_ids.append(it.item_id)
        sub.seen_ids = sub.seen_ids[-self.MAX_SEEN:]
        return fresh


__all__ = ["FeedItem", "FeedSubscription", "parse_feed_entries", "FeedStore"]
