"""Safe FFmpeg/FFprobe Media Processor (Phase 4 & Evolution Phase D).

Always uses argument arrays with ``shell=False``, validates input/output files
against symlinks and in-place overwrites, supports cooperative cancellation,
and never interpolates untrusted values into shell commands.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_SAFE_CODEC_RE = re.compile(r"^[a-zA-Z0-9_.\-]+$")
_SAFE_BITRATE_RE = re.compile(r"^\d+[kKmM]?$")


def find_ffmpeg() -> Optional[str]:
    """Locate ffmpeg executable using existing helper or PATH."""
    try:
        from engine.video_formats import find_ffmpeg as _vf_find
        found = _vf_find()
        if found:
            return found
    except Exception:
        pass
    return shutil.which("ffmpeg")


def find_ffprobe() -> Optional[str]:
    """Locate ffprobe executable on PATH or alongside ffmpeg."""
    found = shutil.which("ffprobe")
    if found:
        return found
    ff = find_ffmpeg()
    if ff:
        base_dir = os.path.dirname(ff)
        for name in ("ffprobe.exe", "ffprobe"):
            cand = os.path.join(base_dir, name)
            if os.path.isfile(cand):
                return cand
    return None


def _run_tool(
    argv: List[str],
    timeout: float = 120.0,
    cancel_event: Optional[threading.Event] = None,
) -> subprocess.CompletedProcess:
    if cancel_event is None:
        return subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    proc = subprocess.Popen(
        argv,
        shell=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    deadline = time.monotonic() + float(timeout)
    while proc.poll() is None:
        if cancel_event.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise RuntimeError("Media operation cancelled.")
        if time.monotonic() > deadline:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise subprocess.TimeoutExpired(argv, timeout)
        time.sleep(0.05)
    stdout, stderr = proc.communicate()
    return subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)


def _check_input(input_path: str) -> str:
    resolved = os.path.abspath(str(input_path or ""))
    if not resolved or not os.path.isfile(resolved):
        raise FileNotFoundError(f"Media input file not found: {input_path}")
    return resolved


def _check_output(output_path: str, input_path: Optional[str] = None) -> str:
    resolved = os.path.abspath(str(output_path or ""))
    if not resolved:
        raise ValueError("Output path is empty")
    if os.path.islink(resolved):
        raise ValueError(f"Refusing to write through symlink output path: {output_path}")
    if input_path:
        src = os.path.abspath(input_path)
        if os.path.normcase(src) == os.path.normcase(resolved):
            raise ValueError("Refusing in-place overwrite of input media file.")
        try:
            if os.path.exists(src) and os.path.exists(resolved) and os.path.samefile(src, resolved):
                raise ValueError("Refusing in-place overwrite of input media file.")
        except OSError:
            pass
    parent = os.path.dirname(resolved)
    if parent:
        os.makedirs(parent, exist_ok=True)
    return resolved


def _parse_ffmpeg_probe_stderr(text: str, file_path: str) -> Dict[str, Any]:
    """Fallback metadata parser when ffprobe is not installed alongside ffmpeg."""
    duration_sec = 0.0
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m_dur:
        duration_sec = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
    bitrate = 0
    m_br = re.search(r"bitrate:\s*(\d+)\s*kb/s", text)
    if m_br:
        bitrate = int(m_br.group(1)) * 1000
    streams: List[Dict[str, Any]] = []
    for line in text.splitlines():
        m_st = re.search(r"Stream\s+#\d+:\d+.*?:\s*(Video|Audio|Subtitle):\s*([^,\s]+)(.*)", line)
        if m_st:
            entry: Dict[str, Any] = {
                "codec_type": m_st.group(1).lower(),
                "codec_name": m_st.group(2).strip(),
            }
            if entry["codec_type"] == "video":
                m_res = re.search(r"(\d{2,5})x(\d{2,5})", m_st.group(3))
                if m_res:
                    entry["width"] = int(m_res.group(1))
                    entry["height"] = int(m_res.group(2))
            streams.append(entry)
    return {
        "file": file_path,
        "format": os.path.splitext(file_path)[1].lstrip(".").lower(),
        "duration_seconds": round(duration_sec, 3),
        "bitrate_bps": bitrate,
        "size_bytes": os.path.getsize(file_path) if os.path.isfile(file_path) else 0,
        "streams": streams,
        "chapters": [],
        "source": "ffmpeg-stderr",
    }


def probe_media(
    file_path: str,
    timeout: float = 30.0,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Inspect streams, codecs, duration, resolution, and chapters of a local media file."""
    src = _check_input(file_path)
    ffprobe = find_ffprobe()
    if ffprobe:
        argv = [
            ffprobe, "-v", "error", "-print_format", "json",
            "-show_format", "-show_streams", "-show_chapters", src,
        ]
        res = _run_tool(argv, timeout=timeout, cancel_event=cancel_event)
        if res.returncode != 0:
            raise RuntimeError(f"ffprobe failed: {res.stderr.strip()[:400]}")
        data = json.loads(res.stdout or "{}")
        fmt = data.get("format") or {}
        streams = []
        for s in data.get("streams") or []:
            streams.append({
                "index": s.get("index"),
                "codec_type": s.get("codec_type", ""),
                "codec_name": s.get("codec_name", ""),
                "width": s.get("width"),
                "height": s.get("height"),
                "sample_rate": s.get("sample_rate"),
                "channels": s.get("channels"),
                "language": (s.get("tags") or {}).get("language", ""),
            })
        return {
            "file": src,
            "format": fmt.get("format_name", ""),
            "duration_seconds": round(float(fmt.get("duration") or 0.0), 3),
            "bitrate_bps": int(float(fmt.get("bit_rate") or 0)),
            "size_bytes": int(fmt.get("size") or os.path.getsize(src)),
            "tags": fmt.get("tags") or {},
            "streams": streams,
            "chapters": data.get("chapters") or [],
            "source": "ffprobe-json",
        }

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("Neither ffprobe nor ffmpeg is installed.")
    res = _run_tool([ffmpeg, "-hide_banner", "-i", src], timeout=timeout, cancel_event=cancel_event)
    return _parse_ffmpeg_probe_stderr(res.stderr or "", src)


def validate_media(file_path: str, timeout: float = 30.0) -> Dict[str, Any]:
    """Check whether a local media file is readable and contains at least one stream."""
    try:
        info = probe_media(file_path, timeout=timeout)
        has_streams = len(info.get("streams") or []) > 0
        return {
            "valid": has_streams,
            "file": info["file"],
            "stream_count": len(info.get("streams") or []),
            "duration_seconds": info.get("duration_seconds", 0.0),
            "reason": "" if has_streams else "No playable media streams detected.",
        }
    except Exception as exc:
        return {"valid": False, "file": str(file_path), "stream_count": 0, "duration_seconds": 0.0, "reason": str(exc)}


def extract_audio(
    input_path: str,
    output_path: str,
    *,
    codec: str = "mp3",
    bitrate: str = "192k",
    timeout: float = 300.0,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed.")
    src = _check_input(input_path)
    dst = _check_output(output_path, input_path=src)
    if not _SAFE_CODEC_RE.match(codec or ""):
        raise ValueError(f"Invalid audio codec: {codec!r}")
    if not _SAFE_BITRATE_RE.match(bitrate or ""):
        raise ValueError(f"Invalid bitrate: {bitrate!r}")
    acodec = "libmp3lame" if codec.lower() == "mp3" else codec
    argv = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-vn", "-c:a", acodec, "-b:a", bitrate, dst]
    res = _run_tool(argv, timeout=timeout, cancel_event=cancel_event)
    if res.returncode != 0:
        raise RuntimeError(f"Audio extraction failed: {res.stderr.strip()[:400]}")
    return {"ok": True, "input": src, "output": dst, "size_bytes": os.path.getsize(dst)}


def trim_media(
    input_path: str,
    output_path: str,
    start_sec: float,
    end_sec: float,
    *,
    reencode: bool = False,
    timeout: float = 300.0,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed.")
    src = _check_input(input_path)
    dst = _check_output(output_path, input_path=src)
    start = max(0.0, float(start_sec))
    end = float(end_sec)
    if end <= start:
        raise ValueError("end_sec must be greater than start_sec")
    argv = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", src, "-t", f"{end - start:.3f}"]
    if not reencode:
        argv += ["-c", "copy"]
    argv.append(dst)
    res = _run_tool(argv, timeout=timeout, cancel_event=cancel_event)
    if res.returncode != 0:
        raise RuntimeError(f"Media trim failed: {res.stderr.strip()[:400]}")
    return {"ok": True, "input": src, "output": dst, "start_sec": start, "end_sec": end, "size_bytes": os.path.getsize(dst)}


def convert_media(
    input_path: str,
    output_path: str,
    *,
    video_codec: Optional[str] = None,
    audio_codec: Optional[str] = None,
    timeout: float = 600.0,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed.")
    src = _check_input(input_path)
    dst = _check_output(output_path, input_path=src)
    argv = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src]
    if video_codec:
        if not _SAFE_CODEC_RE.match(video_codec):
            raise ValueError(f"Invalid video codec: {video_codec!r}")
        argv += ["-c:v", video_codec]
    if audio_codec:
        if not _SAFE_CODEC_RE.match(audio_codec):
            raise ValueError(f"Invalid audio codec: {audio_codec!r}")
        argv += ["-c:a", audio_codec]
    argv.append(dst)
    res = _run_tool(argv, timeout=timeout, cancel_event=cancel_event)
    if res.returncode != 0:
        raise RuntimeError(f"Media conversion failed: {res.stderr.strip()[:400]}")
    return {"ok": True, "input": src, "output": dst, "size_bytes": os.path.getsize(dst)}


def embed_metadata(
    input_path: str,
    output_path: str,
    metadata: Dict[str, str],
    *,
    timeout: float = 120.0,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg is not installed.")
    src = _check_input(input_path)
    dst = _check_output(output_path, input_path=src)
    argv = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src, "-c", "copy"]
    for key, value in (metadata or {}).items():
        clean_key = re.sub(r"[^a-zA-Z0-9_\-]", "", str(key))
        if not clean_key:
            continue
        argv += ["-metadata", f"{clean_key}={value}"]
    argv.append(dst)
    res = _run_tool(argv, timeout=timeout, cancel_event=cancel_event)
    if res.returncode != 0:
        raise RuntimeError(f"Metadata embedding failed: {res.stderr.strip()[:400]}")
    return {"ok": True, "input": src, "output": dst, "size_bytes": os.path.getsize(dst)}


__all__ = [
    "find_ffmpeg",
    "find_ffprobe",
    "probe_media",
    "validate_media",
    "extract_audio",
    "trim_media",
    "convert_media",
    "embed_metadata",
]
