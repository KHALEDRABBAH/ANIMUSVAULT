"""Tests for ANIMUSVAULT power features:
  - archive_extractor (ZIP, Zip-Slip protection, multi-part awareness, delete_after)
  - updater (version comparison, PyPI check, safe pip command)
  - post_actions (Defender scan command, power action commands)
  - native_messaging (length-prefixed framing + manifest generation)
  - yt-dlp audio conversion (MP3/FLAC) + subtitles + embed metadata
  - dynamic segment splitting integrity (end-to-end local mock HTTP server)
"""
from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from types import ModuleType

import pytest

import engine.downloader as downloader_mod
from engine.archive_extractor import (
    extract_archive,
    find_first_part,
    has_incomplete_sibling_parts,
    is_multipart_archive,
    is_supported_archive,
)
from conftest import make_task, wait_until
from engine.downloader import DownloadManager, TaskState
from bridge.native_messaging import (
    NATIVE_HOST_NAME,
    build_native_host_manifest,
    decode_native_message,
    encode_native_message,
)
from engine.post_actions import build_defender_scan_command, build_power_action_command
from engine.updater import build_ytdlp_upgrade_command, check_ytdlp_update, is_newer_version


def test_archive_extracts_zip_and_optionally_deletes(tmp_path):
    zpath = tmp_path / "bundle.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("hello.txt", "hello world")
        zf.writestr("sub/data.bin", b"\x01\x02\x03")

    assert is_supported_archive(str(zpath))
    outcome = extract_archive(str(zpath), delete_after=True)
    assert outcome.ok, outcome.message
    assert (tmp_path / "bundle" / "hello.txt").read_text() == "hello world"
    assert (tmp_path / "bundle" / "sub" / "data.bin").read_bytes() == b"\x01\x02\x03"
    assert not zpath.exists()
    assert str(zpath) in outcome.deleted_archives


def test_archive_blocks_zip_slip_traversal(tmp_path):
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("../../escaped.txt", "pwned")

    outcome = extract_archive(str(zpath))
    assert not outcome.ok
    assert "unsafe" in outcome.message.lower()
    assert not (tmp_path.parent / "escaped.txt").exists()


def test_multipart_detection_and_incomplete_guard(tmp_path):
    p1 = tmp_path / "game.part01.rar"
    p2 = tmp_path / "game.part02.rar"
    p3_part = tmp_path / "game.part03.rar.part"
    p1.write_bytes(b"1")
    p2.write_bytes(b"2")
    p3_part.write_bytes(b"partial")

    assert is_multipart_archive(str(p2))
    assert find_first_part(str(p2)) == str(p1)
    assert has_incomplete_sibling_parts(str(p2)) is True
    outcome = extract_archive(str(p2))
    assert not outcome.ok
    assert "remaining" in outcome.message.lower()


def test_updater_version_comparison_and_check():
    assert is_newer_version("2026.09.01", "2026.08.19") is True
    assert is_newer_version("2026.08.19", "2026.08.19") is False
    assert is_newer_version("2025.12.01", "2026.08.19") is False

    res = check_ytdlp_update(fetcher=lambda _u: json.dumps({"info": {"version": "2099.01.01"}}))
    assert res.latest == "2099.01.01"
    assert res.update_available is True
    cmd = build_ytdlp_upgrade_command("python.exe")
    assert cmd[:4] == ["python.exe", "-m", "pip", "install"]
    assert "yt-dlp" in cmd


def test_post_actions_commands():
    assert build_power_action_command("none") is None
    assert build_power_action_command("invalid") is None
    shutdown_cmd = build_power_action_command("shutdown", delay_seconds=30)
    assert shutdown_cmd is not None and "shutdown" in shutdown_cmd[0].lower()
    sleep_cmd = build_power_action_command("sleep")
    assert sleep_cmd is not None

    scan_cmd = build_defender_scan_command("C:/temp/file.exe", cli_path="C:/Defender/MpCmdRun.exe")
    assert scan_cmd is not None
    assert "-ScanType" in scan_cmd and "3" in scan_cmd


def test_native_messaging_framing_and_manifest(tmp_path):
    payload = {"type": "link", "url": "https://example.com/video.mp4"}
    framed = encode_native_message(payload)
    decoded = decode_native_message(io.BytesIO(framed))
    assert decoded == payload

    manifest = build_native_host_manifest(str(tmp_path / "host.bat"), ["abcdefghijklmnop"])
    assert manifest["name"] == NATIVE_HOST_NAME
    assert manifest["type"] == "stdio"
    assert manifest["allowed_origins"] == ["chrome-extension://abcdefghijklmnop/"]


def test_ytdlp_audio_convert_subtitles_and_metadata(tmp_path, monkeypatch):
    ffmpeg_path = tmp_path / "ffmpeg.exe"
    ffmpeg_path.write_bytes(b"ffmpeg")
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(ffmpeg_path))
    captured = {}

    class FakeYoutubeDL:
        def __init__(self, opts):
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, _url, download=True):
            out = tmp_path / "Track.mp3"
            out.write_bytes(b"mp3 data")
            return {"filepath": str(out)}

        def prepare_filename(self, _info):
            return str(tmp_path / "Track.mp3")

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = FakeYoutubeDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)

    mgr = DownloadManager(save_dir=str(tmp_path))
    tid = mgr.add_task(
        "https://www.youtube.com/watch?v=abc123",
        filename="Track.mp3",
        engine="yt-dlp",
        ytdlp_audio_format="mp3",
        ytdlp_subtitles="ar,en",
        ytdlp_embed_metadata=True,
    )
    task = mgr.tasks[tid]
    task._run_ytdlp()

    assert task.state is TaskState.COMPLETE
    assert captured["format"] == "bestaudio/best"
    assert captured["writesubtitles"] is True
    assert captured["subtitleslangs"] == ["ar", "en"]
    assert captured["writethumbnail"] is True
    pp_keys = [pp["key"] for pp in captured["postprocessors"]]
    assert "FFmpegExtractAudio" in pp_keys
    assert "FFmpegMetadata" in pp_keys
    assert "EmbedThumbnail" in pp_keys


def test_dynamic_segment_splitting_merges_byte_for_byte(tmp_path, make_server, monkeypatch):
    """Verify dynamic work-stealing splits an active segment and still assembles exact bytes."""
    monkeypatch.setattr(downloader_mod, "MIN_DYNAMIC_SPLIT_REMAINING", 16 * 1024)
    data = os.urandom(256 * 1024)
    # Slow down only the first segment so the second segment finishes early and steals half of it
    srv = make_server(data, response_delay=0.05)
    task = make_task(tmp_path, srv.url, num_segments=2, dynamic_splitting=True)

    task.start()
    assert wait_until(lambda: task.state == TaskState.COMPLETE), task.error_message
    assert (tmp_path / "file.bin").read_bytes() == data
