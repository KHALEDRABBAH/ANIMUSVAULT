"""Tests for video start/end trimming (clip selection) end-to-end."""
from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

import pytest
from PySide6.QtWidgets import QDialog

from engine.downloader import DownloadManager, TaskState
from engine.link_resolver import ResolvedLink
from ui.ui_components import VideoFormatDialog
from engine.video_formats import (
    format_timecode,
    format_timecode_filename,
    parse_timecode,
    validate_clip_range,
)


def test_parse_and_format_timecode():
    assert parse_timecode("") is None
    assert parse_timecode("45") == 45.0
    assert parse_timecode("01:30") == 90.0
    assert parse_timecode("1:02:03") == 3723.0
    assert parse_timecode("00:12.5") == 12.5
    assert format_timecode(90) == "01:30"
    assert format_timecode(3723) == "01:02:03"
    assert format_timecode_filename(3723) == "01-02-03"

    for bad in ("-5", "01:60", "1:60:00", "1:2:3:4", "abc"):
        with pytest.raises(ValueError):
            parse_timecode(bad)


def test_validate_clip_range():
    assert validate_clip_range("00:10", "01:30", duration=120) == (10.0, 90.0, "")
    assert validate_clip_range("00:30", "", duration=120) == (30.0, None, "")
    assert validate_clip_range("", "01:00", duration=120) == (None, 60.0, "")

    assert validate_clip_range("", "", duration=120)[2] != ""
    assert validate_clip_range("01:30", "00:30", duration=120)[2] != ""
    assert validate_clip_range("02:30", "03:00", duration=120)[2] != ""
    assert validate_clip_range("00:10", "02:30", duration=120)[2] != ""


def test_ytdlp_receives_download_ranges_and_exact_cut(tmp_path, monkeypatch):
    ffmpeg_path = tmp_path / "ffmpeg.exe"
    ffmpeg_path.write_bytes(b"ffmpeg")
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(ffmpeg_path))
    captured: dict = {}

    class FakeYoutubeDL:
        def __init__(self, opts):
            captured.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, _url, download=True):
            out = tmp_path / "Clip.mp4"
            out.write_bytes(b"trimmed video")
            return {"filepath": str(out)}

        def prepare_filename(self, _info):
            return str(tmp_path / "Clip.mp4")

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = FakeYoutubeDL
    fake_utils = ModuleType("yt_dlp.utils")
    fake_utils.download_range_func = lambda _chapters, ranges: ("RANGE_FUNC", list(ranges))
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)
    monkeypatch.setitem(sys.modules, "yt_dlp.utils", fake_utils)

    mgr = DownloadManager(save_dir=str(tmp_path))
    tid = mgr.add_task(
        "https://www.youtube.com/watch?v=clip123",
        filename="Clip.mp4",
        engine="yt-dlp",
        ytdlp_clip_start=75.0,
        ytdlp_clip_end=150.0,
        ytdlp_exact_cut=True,
    )
    task = mgr.tasks[tid]
    task._run_ytdlp()

    assert task.state is TaskState.COMPLETE
    assert captured["download_ranges"] == ("RANGE_FUNC", [(75.0, 150.0)])
    assert captured["force_keyframes_at_cuts"] is True

    # Reload from DB and verify clip metadata persisted cleanly
    DownloadManager._instance = None
    reloaded = DownloadManager(save_dir=str(tmp_path))
    assert reloaded.tasks[tid].ytdlp_clip_start == 75.0
    assert reloaded.tasks[tid].ytdlp_clip_end == 150.0
    assert reloaded.tasks[tid].ytdlp_exact_cut is True


def test_clip_range_requires_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: None)

    class UnexpectedYoutubeDL:
        def __init__(self, _opts):
            raise AssertionError("yt-dlp must not run without FFmpeg when trimming")

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = UnexpectedYoutubeDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)

    mgr = DownloadManager(save_dir=str(tmp_path))
    tid = mgr.add_task(
        "https://www.youtube.com/watch?v=clip123",
        filename="Clip.mp4",
        engine="yt-dlp",
        ytdlp_clip_start=10.0,
        ytdlp_clip_end=30.0,
    )
    task = mgr.tasks[tid]
    task._run_ytdlp()

    assert task.state is TaskState.ERROR
    assert "FFmpeg is required" in task.error_message


def test_video_format_dialog_trim_selection(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(tmp_path / "ffmpeg.exe"))
    result = ResolvedLink(
        original_url="https://video.example/watch/trim",
        direct_url="https://video.example/watch/trim",
        filename="Lecture.mp4",
        engine="yt-dlp",
        metadata={
            "title": "Lecture",
            "duration": 600,
            "formats": [
                {"format_id": "22", "ext": "mp4", "height": 720,
                 "vcodec": "avc1", "acodec": "mp4a", "filesize": 50_000_000},
            ],
        },
    )
    dlg = VideoFormatDialog(result, default_quality="best", save_dir=str(tmp_path))
    dlg.trim_enabled_cb.setChecked(True)
    dlg.clip_start_edit.setText("01:00")
    dlg.clip_end_edit.setText("03:30")
    dlg.exact_cut_cb.setChecked(False)
    dlg._accept_selection()

    assert dlg.result() == QDialog.DialogCode.Accepted
    assert dlg.selection["clip_start"] == 60.0
    assert dlg.selection["clip_end"] == 210.0
    assert dlg.selection["exact_cut"] is False
    assert dlg.selection["size"] == 0
    assert "[01-00_to_03-30]" in dlg.selection["filename"]
    assert "[01-00_to_03-30]" in dlg.selection["output_template"]
