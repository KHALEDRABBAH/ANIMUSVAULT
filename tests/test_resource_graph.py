"""Tests for ResourceGraph, Confidence ranking fix, and DiscoveryStrategyRegistry."""
from __future__ import annotations

import engine.downloader as dl_mod
from discovery.models import Confidence, DiscoveredResource, DiscoveryResult, ResourceKind
from discovery.resource_graph import (
    DiscoveryStrategyRegistry,
    RelationKind,
    build_resource_graph,
)


def test_confidence_merge_prefers_higher_rank():
    # Regression: previously string comparison made "low" > "high"!
    low = DiscoveredResource(name="clip", url="https://example.com/a.mp4", kind=ResourceKind.UNKNOWN, confidence=Confidence.LOW)
    high = DiscoveredResource(name="clip", url="https://example.com/a.mp4", kind=ResourceKind.VIDEO, confidence=Confidence.HIGH, mime_type="video/mp4")
    low.merge_from(high)
    assert low.confidence is Confidence.HIGH
    assert low.kind is ResourceKind.VIDEO

    high2 = DiscoveredResource(name="clip", url="https://example.com/a.mp4", kind=ResourceKind.VIDEO, confidence=Confidence.HIGH, mime_type="video/mp4")
    low2 = DiscoveredResource(name="clip", url="https://example.com/a.mp4", kind=ResourceKind.UNKNOWN, confidence=Confidence.LOW)
    high2.merge_from(low2)
    assert high2.confidence is Confidence.HIGH
    assert high2.kind is ResourceKind.VIDEO


def test_build_resource_graph_links_video_subtitles_and_filters_ssrf(monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    result = DiscoveryResult(
        page_url="https://example.com/watch",
        page_title="Lecture 1",
        resources=[
            DiscoveredResource(
                name="lecture.mp4",
                url="https://example.com/lecture.mp4",
                kind=ResourceKind.VIDEO,
                confidence=Confidence.HIGH,
                mime_type="video/mp4",
                size=1024,
                discovery_method="video-tag",
                formats=[("720p", "https://example.com/lecture_720.mp4")],
            ),
            DiscoveredResource(
                name="lecture.vtt",
                url="https://example.com/lecture.vtt",
                kind=ResourceKind.TEXT,
                confidence=Confidence.MEDIUM,
                discovery_method="track-tag",
            ),
            DiscoveredResource(
                name="thumb.jpg",
                url="https://example.com/thumb.jpg",
                kind=ResourceKind.IMAGE,
                confidence=Confidence.MEDIUM,
                discovery_method="opengraph",
            ),
            DiscoveredResource(
                name="ssrf.bin",
                url="http://127.0.0.1:8080/secret",
                kind=ResourceKind.UNKNOWN,
                confidence=Confidence.LOW,
            ),
        ],
    )
    graph = build_resource_graph(result, require_safe_url=True)
    urls = {n.url for n in graph.nodes}
    assert "http://127.0.0.1:8080/secret" not in urls
    assert "https://example.com/lecture.mp4" in urls
    assert "https://example.com/lecture_720.mp4" in urls

    vid_node = next(n for n in graph.nodes if n.url == "https://example.com/lecture.mp4")
    assert "size" in vid_node.verified_fields
    subs = graph.get_related(vid_node.id, RelationKind.SUBTITLE)
    assert len(subs) == 1 and subs[0].name == "lecture.vtt"
    thumbs = graph.get_related(vid_node.id, RelationKind.THUMBNAIL)
    assert len(thumbs) == 1
    alts = graph.get_related(vid_node.id, RelationKind.ALTERNATE_FORMAT)
    assert len(alts) == 1
    data = graph.to_dict()
    assert data["node_count"] == len(graph.nodes)


def test_discovery_strategy_registry_isolates_errors_and_orders_priority():
    reg = DiscoveryStrategyRegistry()

    def failing(_url):
        raise RuntimeError("boom")

    def first(_url):
        return [DiscoveredResource(name="a.pdf", url="https://example.com/a.pdf", kind=ResourceKind.DOCUMENT)]

    def second(_url):
        return [DiscoveredResource(name="b.pdf", url="https://example.com/b.pdf", kind=ResourceKind.DOCUMENT)]

    reg.register("second", second, priority=20)
    reg.register("failing", failing, priority=5)
    reg.register("first", first, priority=10)
    assert reg.list_strategies() == ["failing", "first", "second"]
    out = reg.run_all("https://example.com/page")
    assert [r.name for r in out] == ["a.pdf", "b.pdf"]
