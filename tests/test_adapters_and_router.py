"""Tests for Transfer Engine Adapters and IntelligentAcquisitionRouter."""
from __future__ import annotations

import engine.downloader as dl_mod
from engine.adapters.registry import default_adapter_registry
from engine.router import IntelligentAcquisitionRouter


def test_router_selects_expected_engines_and_blocks_ssrf(monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    router = IntelligentAcquisitionRouter(default_adapter_registry())

    ssrf = router.plan("http://127.0.0.1:9000/internal", probe=False)
    assert ssrf.allowed is False
    assert "SSRF" in ssrf.error

    mag = router.plan("magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567", probe=False)
    assert mag.allowed is True
    assert mag.selected_engine == "aria2"
    assert mag.resource_kind == "torrent"

    yt = router.plan("https://www.youtube.com/watch?v=dQw4w9WgXcQ", probe=False)
    assert yt.allowed is True
    assert yt.selected_engine == "yt-dlp"
    assert yt.provider == "youtube"
    assert "provider" in yt.verified_fields

    zip_plan = router.plan("https://example.com/releases/app-1.0.zip", probe=False)
    assert zip_plan.allowed is True
    assert zip_plan.selected_engine == "requests"
    assert zip_plan.resource_kind == "archive"
    assert "filename" in zip_plan.estimated_fields

    sp = router.plan("https://contoso.sharepoint.com/sites/team/video.mp4", probe=False)
    assert sp.provider == "sharepoint"
    assert sp.auth_required is True

    hls = router.plan("https://example.com/live/master.m3u8", probe=False)
    assert hls.resource_kind == "media_manifest"
    assert hls.selected_engine in ("stream", "yt-dlp")

    caps = default_adapter_registry().list_capabilities()
    names = {c["name"] for c in caps}
    assert {"requests", "yt-dlp", "aria2", "stream", "gallery-dl"}.issubset(names)
