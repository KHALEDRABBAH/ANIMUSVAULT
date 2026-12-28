"""Tests for next-gen ANIMUSVAULT modules (patterns, LinkGrabber, Debrid, Whisper,
RSS feeds, N_m3u8DL-RE, gallery-dl, plugins, protocols, REST API, MCP server, UI widgets).
"""
from __future__ import annotations

import json
import pytest
from fastapi.testclient import TestClient

from engine.batch_patterns import (
    expand_batch_pattern,
    extract_links_from_text,
    group_links_by_package,
    has_batch_pattern,
)
from engine.debrid import DebridClient
from engine.feeds import FeedStore, parse_feed_entries
from engine.gallery import build_gallery_dl_command, is_likely_gallery_url
from engine.n_m3u8dl import build_n_m3u8dl_command, is_stream_manifest
from engine.plugins import load_plugins_from_dir, match_plugin
from engine.protocols import classify_transfer_protocol, find_duplicate_by_hash
from engine.updater import build_ytdlp_upgrade_command
from engine.whisper_subs import TranscriptSegment, format_srt_timestamp, segments_to_srt
from bridge.mcp_server import handle_rpc_request
from bridge.rest_api import create_remote_api_app


# --- Batch patterns & LinkGrabber ---

def test_batch_pattern_numeric_zero_padded_and_step():
    assert has_batch_pattern("https://example.org/p_[001-003].jpg")
    assert expand_batch_pattern("https://example.org/p_[001-003].jpg") == [
        "https://example.org/p_001.jpg",
        "https://example.org/p_002.jpg",
        "https://example.org/p_003.jpg",
    ]
    assert expand_batch_pattern("https://example.org/x_[0-6:2].zip") == [
        "https://example.org/x_0.zip",
        "https://example.org/x_2.zip",
        "https://example.org/x_4.zip",
        "https://example.org/x_6.zip",
    ]


def test_batch_pattern_alpha_and_cap():
    assert expand_batch_pattern("https://example.org/part_[a-c].rar") == [
        "https://example.org/part_a.rar",
        "https://example.org/part_b.rar",
        "https://example.org/part_c.rar",
    ]
    with pytest.raises(ValueError):
        expand_batch_pattern("https://example.org/f_[1-999].bin", max_items=10)


def test_link_grabber_extracts_groups_and_filters():
    raw = (
        "Check https://cdn.example.org/movie.mp4, "
        "also https://cdn.example.org/movie.mp4 (dup), "
        "archive https://files.example.org/part_[01-02].zip and "
        "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
    )
    items = extract_links_from_text(raw)
    assert len(items) == 4
    grouped = group_links_by_package(items)
    assert any("Videos" in k for k in grouped)
    assert any("Compressed" in k for k in grouped)
    assert any("Torrents" in k for k in grouped)

    only_zip = extract_links_from_text(raw, regex_filter=r"\.zip$")
    assert [x.filename for x in only_zip] == ["part_01.zip", "part_02.zip"]


# --- Whisper SRT formatting ---

def test_whisper_srt_timestamp_and_serialization():
    assert format_srt_timestamp(0) == "00:00:00,000"
    assert format_srt_timestamp(3723.456) == "01:02:03,456"
    srt = segments_to_srt([
        TranscriptSegment(0.5, 2.25, "Hello world"),
        TranscriptSegment(3.0, 3.0, "  "),
        TranscriptSegment(4.0, 6.5, "أهلاً بكم"),
    ])
    assert "1\n00:00:00,500 --> 00:00:02,250\nHello world" in srt
    assert "2\n00:00:04,000 --> 00:00:06,500\nأهلاً بكم" in srt


# --- RSS / Atom Feeds ---

def test_rss_and_atom_feed_parsing_and_dedupe():
    rss = b"""<rss><channel>
      <item><title>Episode 1 - 1080p</title><guid>ep1</guid><link>https://example.org/ep1.mp4</link></item>
      <item><title>Trailer</title><guid>tr1</guid><link>https://example.org/tr.mp4</link></item>
    </channel></rss>"""
    items = parse_feed_entries(rss, title_regex=r"Episode")
    assert len(items) == 1
    assert items[0].item_id == "ep1"

    from engine.database import DatabaseManager
    db = DatabaseManager()
    store = FeedStore(db)
    subs = store.load()
    assert subs == []
    from engine.feeds import FeedSubscription
    sub = FeedSubscription(url="https://example.org/feed.xml", title_regex="Episode")
    assert len(store.filter_new_items(sub, items)) == 1
    assert len(store.filter_new_items(sub, items)) == 0
    store.save([sub])
    reloaded = store.load()
    assert len(reloaded) == 1 and "ep1" in reloaded[0].seen_ids


# --- Debrid client validation & redaction ---

def test_debrid_client_validation_and_repr_redacts_token():
    client = DebridClient("real_debrid", "SUPER_SECRET_TOKEN_XYZ")
    assert "SUPER_SECRET_TOKEN_XYZ" not in repr(client)
    with pytest.raises(ValueError):
        DebridClient("unknown_provider", "tok")
    with pytest.raises(ValueError):
        DebridClient("torbox", "")


# --- Sidecar command builders ---

def test_n_m3u8dl_and_gallery_dl_helpers(tmp_path):
    assert is_stream_manifest("https://cdn.example.org/live/master.m3u8")
    assert is_stream_manifest("https://cdn.example.org/dash/video.mpd")
    assert not is_stream_manifest("https://cdn.example.org/file.zip")
    cmd = build_n_m3u8dl_command(
        "N_m3u8DL-RE.exe", "https://cdn.example.org/master.m3u8", str(tmp_path), "demo",
        headers={"Referer": "https://example.org/", "X-Ignore": "nope"},
        threads=99,
    )
    assert "--thread-count" in cmd and "32" in cmd
    assert any("Referer:" in c for c in cmd)
    assert not any("X-Ignore" in c for c in cmd)

    assert is_likely_gallery_url("https://www.pinterest.com/pin/123/")
    assert not is_likely_gallery_url("https://example.org/video.mp4")
    gcmd = build_gallery_dl_command("https://imgur.com/a/demo", str(tmp_path))
    assert "https://imgur.com/a/demo" in gcmd


# --- Updater extras ---

def test_updater_command_with_extras():
    cmd = build_ytdlp_upgrade_command("python", include_extras=True)
    assert "yt-dlp" in cmd and "gallery-dl" in cmd and "curl-cffi" in cmd


# --- Plugin loader ---

def test_plugin_loader_loads_and_matches(tmp_path):
    plugin_file = tmp_path / "custom_host.py"
    plugin_file.write_text(
        'PLUGIN_NAME = "demo"\n'
        'def match(url): return "demo.test" in url\n'
        'def resolve(url, headers=None): return {"direct_url": url}\n',
        encoding="utf-8",
    )
    plugins = load_plugins_from_dir(str(tmp_path))
    assert len(plugins) == 1
    assert match_plugin("https://demo.test/file.bin", plugins) is not None
    assert match_plugin("https://other.example/file.bin", plugins) is None


# --- Protocols & content hash dedup ---

def test_protocol_classifier_and_content_hash_dedup(tmp_path):
    assert classify_transfer_protocol("sftp://host/file.tar") == "sftp"
    assert classify_transfer_protocol("magnet:?xt=urn:btih:abc") == "magnet"
    f1 = tmp_path / "a.bin"
    f2 = tmp_path / "b.bin"
    f3 = tmp_path / "c.bin"
    f1.write_bytes(b"identical-content-123")
    f2.write_bytes(b"identical-content-123")
    f3.write_bytes(b"different-content-999")
    assert find_duplicate_by_hash(str(f1), str(tmp_path)) == str(f2)
    assert find_duplicate_by_hash(str(f3), str(tmp_path)) is None


# --- Remote REST API & Mobile Web UI ---

def test_remote_rest_api_auth_and_ssrf_guard(monkeypatch):
    from engine.download_manager import DownloadManager
    mgr = DownloadManager()
    app = create_remote_api_app(mgr, auth_token="test-secret-token-123")
    client = TestClient(app)

    # Mobile UI loads without leaking token
    r_home = client.get("/")
    assert r_home.status_code == 200 and "ANIMUS" in r_home.text

    # Auth required
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/status", headers={"Authorization": "Bearer wrong"}).status_code == 401

    hdr = {"Authorization": "Bearer test-secret-token-123"}
    r_stat = client.get("/api/status", headers=hdr)
    assert r_stat.status_code == 200 and r_stat.json()["app"] == "ANIMUSVAULT"

    # SSRF guard blocks private loopback when disabled
    monkeypatch.setattr("engine.downloader._ALLOW_PRIVATE_HOSTS", False)
    r_bad = client.post("/api/tasks", headers=hdr, json={"url": "http://127.0.0.1/secret"})
    assert r_bad.status_code == 400


# --- MCP stdio JSON-RPC server ---

def test_mcp_server_tools_and_pattern_expansion():
    init = handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init["result"]["serverInfo"]["name"] == "ANIMUSVAULT"

    listed = handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in listed["result"]["tools"]}
    assert {"add_download", "expand_batch_pattern", "grab_links"} <= names

    called = handle_rpc_request({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "expand_batch_pattern", "arguments": {"pattern": "https://ex.org/[1-3].bin"}},
    })
    payload = json.loads(called["result"]["content"][0]["text"])
    assert payload["count"] == 3


# --- New UI widgets instantiate cleanly ---

def test_new_ui_dialogs_instantiate(qapp):
    from ui.components.drop_basket import DropBasketWindow
    from ui.dialogs.command_palette import CommandPaletteDialog
    from ui.dialogs.link_grabber import LinkGrabberDialog

    basket = DropBasketWindow()
    basket.close()

    ran = []
    pal = CommandPaletteDialog([("Test Action", "desc", lambda: ran.append(1))])
    pal._refilter("test")
    assert pal.list_widget.count() == 1
    pal._run_selected()
    assert pal.execute_selected() and ran == [1]

    lg = LinkGrabberDialog("https://example.org/a_[1-2].zip")
    assert lg.table.rowCount() == 2
    lg._accept_selected()
    assert len(lg.selected_urls) == 2
