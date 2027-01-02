"""Real FFmpeg smoke tests for engine/media_processor.py (shell=False)."""
from __future__ import annotations

import subprocess

import pytest

from engine.media_processor import (
    embed_metadata,
    extract_audio,
    find_ffmpeg,
    probe_media,
    trim_media,
    validate_media,
)


def _make_synthetic_video(out_path: str, ffmpeg: str) -> None:
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black:s=160x120:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            out_path,
        ],
        check=True,
        shell=False,
        timeout=30,
    )


def test_media_processor_rejects_unsafe_codec():
    with pytest.raises((ValueError, FileNotFoundError)):
        extract_audio("nonexistent.mp4", "out.mp3", codec="mp3;whoami")


def test_media_processor_probe_trim_extract_and_validate(tmp_path):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        pytest.skip("ffmpeg not installed in this environment")
    src = str(tmp_path / "sample.mp4")
    _make_synthetic_video(src, ffmpeg)

    info = probe_media(src)
    assert info["size_bytes"] > 0
    assert info["duration_seconds"] >= 1.0
    assert len(info["streams"]) >= 1

    val = validate_media(src)
    assert val["valid"] is True

    audio_out = str(tmp_path / "audio.mp3")
    res_a = extract_audio(src, audio_out, codec="mp3", bitrate="128k")
    assert res_a["ok"] is True and res_a["size_bytes"] > 0

    trim_out = str(tmp_path / "trimmed.mp4")
    res_t = trim_media(src, trim_out, 0.0, 1.0, reencode=False)
    assert res_t["ok"] is True and res_t["size_bytes"] > 0

    meta_out = str(tmp_path / "meta.mp4")
    res_m = embed_metadata(src, meta_out, {"title": "AnimusTest"})
    assert res_m["ok"] is True and res_m["size_bytes"] > 0
