"""Controlled checks for exact yt-dlp format routing and merge prerequisites."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType

from engine.downloader import DownloadManager, TaskState


def test_selected_source_format_and_ffmpeg_path_reach_ytdlp(tmp_path, monkeypatch):
    ffmpeg_path = tmp_path / "ffmpeg.exe"
    ffmpeg_path.write_bytes(b"test binary placeholder")
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(ffmpeg_path))
    captured: dict = {}

    class FakeYoutubeDL:
        def __init__(self, options):
            captured.update(options)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def extract_info(self, _url, download):
            assert download is True
            output_path = Path(captured["outtmpl"])
            output_path.write_bytes(b"merged video data")
            for hook in captured["postprocessor_hooks"]:
                hook({"status": "started"})
                hook({"status": "finished", "info_dict": {"filepath": str(output_path)}})
            return {"filepath": str(output_path)}

        def prepare_filename(self, _info):
            return captured["outtmpl"]

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = FakeYoutubeDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)

    manager = DownloadManager(save_dir=str(tmp_path))
    task_id = manager.add_task(
        "https://video.example/watch/123",
        filename="fallback.mp4",
        engine="yt-dlp",
        ytdlp_format_selector="137+bestaudio",
        ytdlp_output_template="chosen.mp4",
    )
    task = manager.tasks[task_id]
    task._run_ytdlp()

    assert captured["format"] == "137+bestaudio"
    assert captured["ffmpeg_location"] == str(ffmpeg_path)
    assert task.state is TaskState.COMPLETE
    assert (tmp_path / "chosen.mp4").read_bytes() == b"merged video data"


def test_missing_ffmpeg_fails_selected_merge_with_actionable_message(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: None)

    class UnexpectedYoutubeDL:
        def __init__(self, _options):
            raise AssertionError("yt-dlp should not start without FFmpeg for a merge")

    fake_ytdlp = ModuleType("yt_dlp")
    fake_ytdlp.YoutubeDL = UnexpectedYoutubeDL
    monkeypatch.setitem(sys.modules, "yt_dlp", fake_ytdlp)

    manager = DownloadManager(save_dir=str(tmp_path))
    task_id = manager.add_task(
        "https://video.example/watch/123",
        filename="fallback.mp4",
        engine="yt-dlp",
        ytdlp_format_selector="137+bestaudio",
    )
    task = manager.tasks[task_id]
    task._run_ytdlp()

    assert task.state is TaskState.ERROR
    assert "FFmpeg is required" in task.error_message
