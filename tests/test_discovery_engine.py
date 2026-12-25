"""Sections 5-6: discovery engine tests against a local mock server.

The HTML page server and `base` fixture live in conftest.py (shared with
test_discovery_strategies.py — one source of truth).
"""
import pytest

from discovery.engine import DiscoveryEngine
from discovery.models import ResourceKind, Confidence


@pytest.fixture()
def engine():
    import requests
    return DiscoveryEngine(session=requests.Session(),
                           url_validator=lambda u: True)


def _find(result, fragment):
    for r in result.resources:
        if fragment in r.url:
            return r
    return None


def test_finds_documents_archives_and_json(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    slides = _find(result, "slides.pdf")
    assert slides is not None
    assert slides.kind is ResourceKind.DOCUMENT
    assets = _find(result, "assets.zip")
    assert assets is not None
    assert assets.kind is ResourceKind.ARCHIVE
    meta = _find(result, "metadata.json")
    assert meta is not None
    assert meta.kind is ResourceKind.DATASET


def test_video_from_og_metadata_high_confidence(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    og_video = _find(result, "lecture01.mp4")
    assert og_video is not None
    assert og_video.kind is ResourceKind.VIDEO
    # og:video:type provided the MIME
    assert og_video.confidence is Confidence.HIGH
    assert og_video.discovery_method == "opengraph"


def test_jsonld_video_with_size(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    lecture02 = _find(result, "lecture02.mp4")
    assert lecture02 is not None
    assert lecture02.kind is ResourceKind.VIDEO
    assert lecture02.discovery_method == "json-ld"
    assert lecture02.size == 980 * 1024 * 1024  # "980 MB" parsed with units


def test_video_tag_and_source_tag(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    assert _find(result, "lecture03.mp4") is not None
    webm = _find(result, "lecture04.webm")
    assert webm is not None
    assert webm.kind is ResourceKind.VIDEO


def test_images_capped_and_found(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    assert _find(result, "cover.jpg") is not None
    poster = _find(result, "poster.jpg")
    assert poster is not None
    assert poster.kind is ResourceKind.IMAGE


def test_external_link_requires_download_attribute(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    tool = _find(result, "tool.exe")
    assert tool is not None
    assert tool.discovery_method == "download-link"
    # the external link WITHOUT download attr must be absent
    assert _find(result, "ignored.exe") is None


def test_internal_nav_link_is_webpage_not_selectable(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    about = _find(result, "/about")
    assert about is not None
    assert about.kind is ResourceKind.WEBPAGE
    assert about.kind.selectable is False


def test_iframe_reported_as_embed(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    embed = _find(result, "embed.example.net")
    assert embed is not None
    assert embed.kind is ResourceKind.WEBPAGE


def test_dedupe_same_url(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    urls = [r.url for r in result.resources]
    assert len(urls) == len(set(urls))


def test_size_probe_fills_content_length(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=True)
    slides = _find(result, "slides.pdf")
    assert slides is not None
    assert slides.size == 12345


def test_page_title_extracted(engine, base):
    result = engine.analyze(f"{base}/page", probe_sizes=False)
    assert result.page_title == "Course Page"


def test_fetch_failure_returns_notes(engine):
    result = engine.analyze("http://127.0.0.1:1/nope", probe_sizes=False)
    assert result.resources == []
    assert result.notes


def test_direct_non_html_url_single_resource(base):
    import requests
    eng = DiscoveryEngine(session=requests.Session(), url_validator=lambda u: True)
    # /files/... answers octet-stream -> treated as a direct file, no parsing
    result = eng.analyze(f"{base}/files/slides.pdf", probe_sizes=False)
    assert len(result.resources) == 1
    assert result.resources[0].kind is ResourceKind.DOCUMENT
