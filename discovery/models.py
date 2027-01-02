"""Data models for the content discovery engine (section 5/7)."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List, Tuple


class ResourceKind(str, Enum):
    VIDEO = "video"
    AUDIO = "audio"
    IMAGE = "image"
    DOCUMENT = "document"
    ARCHIVE = "archive"
    EXECUTABLE = "executable"
    TEXT = "text"
    DATASET = "dataset"
    INSTALLER = "installer"
    WEBPAGE = "webpage"
    MEDIA_MANIFEST = "media_manifest"
    UNKNOWN = "unknown"

    @property
    def selectable(self) -> bool:
        """Webpages are navigation, not downloadable content."""
        return self is not ResourceKind.WEBPAGE


class Confidence(str, Enum):
    """How trustworthy the classification is (section 7: never blindly
    trust extensions)."""
    HIGH = "high"          # explicit MIME type from server/metadata
    MEDIUM = "medium"      # structured metadata (OpenGraph, JSON-LD, <source type>)
    LOW = "low"            # file extension only
    NONE = "none"

    @property
    def rank(self) -> int:
        return _CONFIDENCE_RANK[self]


_CONFIDENCE_RANK = {
    Confidence.NONE: 0,
    Confidence.LOW: 1,
    Confidence.MEDIUM: 2,
    Confidence.HIGH: 3,
}


@dataclass
class DiscoveredResource:
    name: str
    url: str
    kind: ResourceKind = ResourceKind.UNKNOWN
    size: int = 0                      # bytes; 0 = unknown
    source_domain: str = ""
    directly_downloadable: bool = False
    auth_required: Optional[bool] = None   # None = unknown
    confidence: Confidence = Confidence.NONE
    discovery_method: str = ""         # 'link', 'video-tag', 'opengraph', 'json-ld', ...
    formats: List[Tuple[str, str]] = field(default_factory=list)  # (label, url) alternates
    mime_type: str = ""
    detail: str = ""                   # why it was classified this way (user-facing)

    def merge_from(self, other: "DiscoveredResource") -> None:
        """Merge a duplicate sighting: keep strongest signals."""
        if not self.size and other.size:
            self.size = other.size
        if not self.mime_type and other.mime_type:
            self.mime_type = other.mime_type
            if other.confidence.rank >= self.confidence.rank:
                self.kind = other.kind
                self.confidence = other.confidence
        if self.confidence.rank < other.confidence.rank:
            self.kind = other.kind
            self.confidence = other.confidence
        if other.discovery_method and other.discovery_method not in self.discovery_method:
            self.discovery_method = f"{self.discovery_method}+{other.discovery_method}"
        if other.url != self.url and other.kind == self.kind:
            label = other.name or other.discovery_method
            if (label, other.url) not in self.formats:
                self.formats.append((label, other.url))


@dataclass
class DiscoveryResult:
    page_url: str = ""
    page_title: str = ""
    resources: List[DiscoveredResource] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def downloadable(self) -> List[DiscoveredResource]:
        return [r for r in self.resources if r.kind.selectable]

    def by_kind(self, kind: ResourceKind) -> List[DiscoveredResource]:
        return [r for r in self.resources if r.kind is kind]
