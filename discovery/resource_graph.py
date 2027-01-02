"""Resource Graph and Discovery Strategy Registry (Phase 2).

Models relationships between a webpage root and its discovered assets
(primary video, alternate formats, audio tracks, subtitles, thumbnails,
chapters, and attachments), enforcing canonical SSRF validation on every URL.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from urllib.parse import urlsplit, urlunsplit

from discovery.models import Confidence, DiscoveredResource, DiscoveryResult, ResourceKind
from engine.downloader import _validate_url


def canonicalize_url(url: str) -> str:
    """Normalize scheme/host casing and strip fragments for graph deduplication."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, parts.query, ""))
    except Exception:
        return raw

logger = logging.getLogger(__name__)


class RelationKind(str, Enum):
    CONTAINER_OF = "container_of"
    AUDIO_TRACK = "audio_track"
    SUBTITLE = "subtitle"
    THUMBNAIL = "thumbnail"
    CHAPTER = "chapter"
    ATTACHMENT = "attachment"
    ALTERNATE_FORMAT = "alternate_format"
    PLAYLIST_ITEM = "playlist_item"


@dataclass
class ResourceNode:
    id: str
    url: str
    name: str
    kind: ResourceKind = ResourceKind.UNKNOWN
    mime_type: str = ""
    size: int = 0
    confidence: Confidence = Confidence.NONE
    auth_required: Optional[bool] = None
    discovery_method: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    verified_fields: Set[str] = field(default_factory=set)
    estimated_fields: Set[str] = field(default_factory=set)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "name": self.name,
            "kind": self.kind.value,
            "mime_type": self.mime_type,
            "size": self.size,
            "confidence": self.confidence.value,
            "auth_required": self.auth_required,
            "discovery_method": self.discovery_method,
            "metadata": dict(self.metadata),
            "verified_fields": sorted(self.verified_fields),
            "estimated_fields": sorted(self.estimated_fields),
        }


@dataclass(frozen=True)
class ResourceEdge:
    source_id: str
    target_id: str
    relation: RelationKind
    label: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation": self.relation.value,
            "label": self.label,
        }


def _node_id_for_url(url: str) -> str:
    return "res_" + hashlib.sha256(url.encode("utf-8", errors="ignore")).hexdigest()[:16]


class ResourceGraph:
    """Directed graph of discovered resources and their semantic relationships."""

    def __init__(self, root_url: str = "", title: str = "") -> None:
        self.root_url = root_url
        self.title = title
        self._nodes: Dict[str, ResourceNode] = {}
        self._edges: List[ResourceEdge] = []
        self._edge_keys: Set[Tuple[str, str, RelationKind]] = set()
        self._url_to_id: Dict[str, str] = {}

    @property
    def nodes(self) -> List[ResourceNode]:
        return list(self._nodes.values())

    @property
    def edges(self) -> List[ResourceEdge]:
        return list(self._edges)

    def add_node(self, node: ResourceNode, *, require_safe_url: bool = True) -> Optional[ResourceNode]:
        """Insert or deduplicate a node by canonical URL."""
        if require_safe_url and not _validate_url(node.url):
            logger.debug("[RESOURCE-GRAPH] Rejected unsafe URL: %s", node.url)
            return None
        canon = canonicalize_url(node.url) or node.url
        existing_id = self._url_to_id.get(canon)
        if existing_id and existing_id in self._nodes:
            existing = self._nodes[existing_id]
            if not existing.size and node.size:
                existing.size = node.size
                existing.verified_fields |= (node.verified_fields & {"size"})
            if not existing.mime_type and node.mime_type:
                existing.mime_type = node.mime_type
                existing.verified_fields |= (node.verified_fields & {"mime_type"})
            if node.confidence.rank > existing.confidence.rank:
                existing.kind = node.kind
                existing.confidence = node.confidence
            if node.metadata:
                existing.metadata.update(node.metadata)
            existing.verified_fields |= node.verified_fields
            existing.estimated_fields |= (node.estimated_fields - existing.verified_fields)
            return existing
        self._nodes[node.id] = node
        self._url_to_id[canon] = node.id
        return node

    def get_node(self, node_id: str) -> Optional[ResourceNode]:
        return self._nodes.get(node_id)

    def add_edge(self, source_id: str, target_id: str, relation: RelationKind, label: str = "") -> bool:
        if source_id not in self._nodes or target_id not in self._nodes:
            return False
        key = (source_id, target_id, relation)
        if key in self._edge_keys:
            return False
        self._edge_keys.add(key)
        self._edges.append(ResourceEdge(source_id=source_id, target_id=target_id, relation=relation, label=label))
        return True

    def get_related(self, node_id: str, relation: Optional[RelationKind] = None) -> List[ResourceNode]:
        out: List[ResourceNode] = []
        for edge in self._edges:
            if edge.source_id == node_id and (relation is None or edge.relation is relation):
                target = self._nodes.get(edge.target_id)
                if target is not None:
                    out.append(target)
        return out

    def selectable_nodes(self) -> List[ResourceNode]:
        return [n for n in self._nodes.values() if n.kind.selectable]

    def group_by_kind(self) -> Dict[str, List[ResourceNode]]:
        grouped: Dict[str, List[ResourceNode]] = {}
        for node in self._nodes.values():
            grouped.setdefault(node.kind.value, []).append(node)
        return grouped

    def to_dict(self) -> Dict[str, Any]:
        return {
            "root_url": self.root_url,
            "title": self.title,
            "node_count": len(self._nodes),
            "edge_count": len(self._edges),
            "nodes": [n.to_dict() for n in self._nodes.values()],
            "edges": [e.to_dict() for e in self._edges],
        }


def _infer_relation_to_video(resource: DiscoveredResource) -> RelationKind:
    lower_name = (resource.name or "").lower()
    lower_url = (resource.url or "").lower()
    if any(ext in lower_url or ext in lower_name for ext in (".vtt", ".srt", ".ass", ".sub")):
        return RelationKind.SUBTITLE
    if resource.kind is ResourceKind.AUDIO:
        return RelationKind.AUDIO_TRACK
    if resource.kind is ResourceKind.IMAGE:
        return RelationKind.THUMBNAIL
    if resource.kind in (ResourceKind.DOCUMENT, ResourceKind.ARCHIVE, ResourceKind.DATASET):
        return RelationKind.ATTACHMENT
    return RelationKind.ALTERNATE_FORMAT


def _resource_to_node(res: DiscoveredResource) -> ResourceNode:
    verified: Set[str] = {"url"}
    estimated: Set[str] = set()
    if res.mime_type and res.confidence is Confidence.HIGH:
        verified.add("mime_type")
        verified.add("kind")
    elif res.kind is not ResourceKind.UNKNOWN:
        estimated.add("kind")
    if res.size > 0:
        if res.confidence is Confidence.HIGH:
            verified.add("size")
        else:
            estimated.add("size")
    return ResourceNode(
        id=_node_id_for_url(res.url),
        url=res.url,
        name=res.name,
        kind=res.kind,
        mime_type=res.mime_type,
        size=res.size,
        confidence=res.confidence,
        auth_required=res.auth_required,
        discovery_method=res.discovery_method,
        metadata={"source_domain": res.source_domain, "detail": res.detail},
        verified_fields=verified,
        estimated_fields=estimated,
    )


def build_resource_graph(result: DiscoveryResult, *, require_safe_url: bool = True) -> ResourceGraph:
    """Convert a flat ``DiscoveryResult`` into a typed, SSRF-checked ``ResourceGraph``."""
    graph = ResourceGraph(root_url=result.page_url, title=result.page_title)
    root_node: Optional[ResourceNode] = None
    if result.page_url:
        root_node = graph.add_node(
            ResourceNode(
                id=_node_id_for_url(result.page_url),
                url=result.page_url,
                name=result.page_title or result.page_url,
                kind=ResourceKind.WEBPAGE,
                confidence=Confidence.HIGH,
                discovery_method="page-root",
                verified_fields={"url"},
            ),
            require_safe_url=require_safe_url,
        )

    primary_video: Optional[ResourceNode] = None
    added_nodes: List[Tuple[DiscoveredResource, ResourceNode]] = []
    for res in result.resources:
        node = graph.add_node(_resource_to_node(res), require_safe_url=require_safe_url)
        if node is None:
            continue
        added_nodes.append((res, node))
        if root_node is not None and node.id != root_node.id:
            graph.add_edge(root_node.id, node.id, RelationKind.CONTAINER_OF, label=res.discovery_method)
        if primary_video is None and node.kind in (ResourceKind.VIDEO, ResourceKind.MEDIA_MANIFEST):
            primary_video = node
        for label, alt_url in res.formats:
            alt_node = graph.add_node(
                ResourceNode(
                    id=_node_id_for_url(alt_url),
                    url=alt_url,
                    name=label or res.name,
                    kind=res.kind,
                    confidence=res.confidence,
                    discovery_method="alternate-format",
                    estimated_fields={"kind"},
                ),
                require_safe_url=require_safe_url,
            )
            if alt_node is not None and alt_node.id != node.id:
                graph.add_edge(node.id, alt_node.id, RelationKind.ALTERNATE_FORMAT, label=label)

    if primary_video is not None:
        for res, node in added_nodes:
            if node.id == primary_video.id:
                continue
            if node.kind in (ResourceKind.AUDIO, ResourceKind.IMAGE, ResourceKind.TEXT, ResourceKind.DOCUMENT, ResourceKind.ARCHIVE):
                graph.add_edge(primary_video.id, node.id, _infer_relation_to_video(res), label=res.discovery_method)

    return graph


@dataclass(frozen=True)
class RegisteredStrategy:
    name: str
    fn: Callable[[str], List[DiscoveredResource]]
    priority: int = 50


class DiscoveryStrategyRegistry:
    """Priority-ordered registry of page discovery strategies with error isolation."""

    def __init__(self) -> None:
        self._strategies: List[RegisteredStrategy] = []

    def register(self, name: str, fn: Callable[[str], List[DiscoveredResource]], priority: int = 50) -> None:
        self._strategies = [s for s in self._strategies if s.name != name]
        self._strategies.append(RegisteredStrategy(name=name, fn=fn, priority=priority))
        self._strategies.sort(key=lambda s: (s.priority, s.name))

    def list_strategies(self) -> List[str]:
        return [s.name for s in self._strategies]

    def run_all(self, url: str) -> List[DiscoveredResource]:
        if not _validate_url(url):
            raise ValueError("URL rejected by SSRF guard")
        collected: List[DiscoveredResource] = []
        for strategy in self._strategies:
            try:
                items = strategy.fn(url)
                if items:
                    collected.extend(items)
            except Exception as exc:
                logger.warning("[DISCOVERY] Strategy '%s' failed: %s", strategy.name, exc)
        return collected


__all__ = [
    "RelationKind",
    "ResourceNode",
    "ResourceEdge",
    "ResourceGraph",
    "build_resource_graph",
    "RegisteredStrategy",
    "DiscoveryStrategyRegistry",
]
