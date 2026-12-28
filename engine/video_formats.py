"""Normalize yt-dlp format metadata into safe, user-selectable choices."""

from __future__ import annotations

import os
import re
import shutil
from typing import Any


_FORMAT_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def find_ffmpeg() -> str | None:
    """Return a usable FFmpeg executable path when one is installed/bundled."""
    executable = shutil.which("ffmpeg")
    if executable:
        return executable
    try:
        import imageio_ffmpeg
        executable = imageio_ffmpeg.get_ffmpeg_exe()
        return executable if executable and os.path.isfile(executable) else None
    except Exception:
        return None


def _safe_id(value: Any) -> str:
    candidate = str(value or "")
    return candidate if _FORMAT_ID.fullmatch(candidate) else ""


def _number(value: Any) -> float:
    try:
        number = float(value)
        return number if number >= 0 else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _size_label(size: int) -> str:
    if not size:
        return "Size unknown"
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(size)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"~{amount:.1f} {unit}"
        amount /= 1024
    return "Size unknown"


def build_video_format_choices(
    formats: list[dict[str, Any]], *, ffmpeg_available: bool
) -> list[dict[str, Any]]:
    """Return real source formats, plus an explicit automatic-best choice.

    Video-only formats are offered only when FFmpeg can merge their audio
    stream. Format identifiers are validated before being used in a yt-dlp
    selector, and each choice carries the metadata needed by the UI.
    """
    records = [item for item in formats if isinstance(item, dict)]
    audio_records = []
    video_records = []
    for item in records:
        format_id = _safe_id(item.get("format_id") or item.get("id"))
        if not format_id:
            continue
        vcodec = str(item.get("vcodec") or "none")
        acodec = str(item.get("acodec") or "none")
        height = int(_number(item.get("height")))
        if not height:
            match = re.search(r"\d{2,5}x(\d{2,5})", str(item.get("resolution") or ""))
            if match:
                height = int(match.group(1))
        if vcodec == "none" and acodec != "none":
            audio_records.append((item, format_id))
        elif vcodec != "none" and height > 0:
            video_records.append((item, format_id, height, acodec != "none"))

    audio_records.sort(
        key=lambda row: (
            _number(row[0].get("abr") or row[0].get("tbr")),
            _number(row[0].get("filesize") or row[0].get("filesize_approx")),
        ),
        reverse=True,
    )
    best_audio = audio_records[0] if audio_records else None
    best_audio_size = (
        int(_number(best_audio[0].get("filesize") or best_audio[0].get("filesize_approx")))
        if best_audio else 0
    )

    choices: list[dict[str, Any]] = [{
        "selector": "bestvideo+bestaudio/best" if ffmpeg_available else "best",
        "label": "Best available",
        "details": "Let yt-dlp choose the best compatible source format.",
        "height": 0,
        "fps": 0,
        "size": 0,
        "ext": "",
        "vcodec": "",
        "acodec": "",
        "audio_only": False,
        "requires_ffmpeg": False,
    }]

    video_choices = []
    seen_selectors = set()
    for item, format_id, height, has_audio in video_records:
        needs_merge = not has_audio
        if needs_merge and (not ffmpeg_available or not best_audio):
            continue
        selector = f"{format_id}+bestaudio" if needs_merge else format_id
        if selector in seen_selectors:
            continue
        seen_selectors.add(selector)
        size = int(_number(item.get("filesize") or item.get("filesize_approx")))
        if needs_merge and size and best_audio_size:
            size += best_audio_size
        ext = str(item.get("ext") or "unknown").upper()
        fps = _number(item.get("fps"))
        vcodec = str(item.get("vcodec") or "")
        acodec = str(item.get("acodec") or "")
        codec_label = vcodec.split(".", 1)[0] if vcodec else "video codec unknown"
        audio_label = "video + audio" if has_audio else "video + best audio (FFmpeg)"
        note = str(item.get("format_note") or "")
        hdr = str(item.get("dynamic_range") or "")
        details = " · ".join(part for part in (
            f"{height}p",
            f"{fps:g} fps" if fps else "",
            ext,
            codec_label,
            audio_label,
            hdr if hdr and hdr.upper() != "SDR" else note,
            _size_label(size),
        ) if part)
        video_choices.append({
            "selector": selector,
            "label": f"{height}p" + (f" · {fps:g} fps" if fps else "") + f" · {ext}",
            "details": details,
            "height": height,
            "fps": fps,
            "size": size,
            "ext": ext.lower(),
            "vcodec": vcodec,
            "acodec": acodec if has_audio else "bestaudio",
            "audio_only": False,
            "requires_ffmpeg": needs_merge,
        })

    video_choices.sort(key=lambda choice: (
        choice["height"], choice["fps"], choice["size"], choice["ext"]
    ), reverse=True)
    choices.extend(video_choices[:60])

    audio_choices = []
    for item, format_id in audio_records[:12]:
        size = int(_number(item.get("filesize") or item.get("filesize_approx")))
        ext = str(item.get("ext") or "unknown").upper()
        bitrate = _number(item.get("abr") or item.get("tbr"))
        acodec = str(item.get("acodec") or "")
        audio_choices.append({
            "selector": format_id,
            "label": f"Audio only · {ext}" + (f" · {bitrate:g} kbps" if bitrate else ""),
            "details": " · ".join(part for part in (
                "Audio only", ext, acodec, f"{bitrate:g} kbps" if bitrate else "",
                _size_label(size),
            ) if part),
            "height": 0,
            "fps": 0,
            "size": size,
            "ext": ext.lower(),
            "vcodec": "none",
            "acodec": acodec,
            "audio_only": True,
            "requires_ffmpeg": False,
        })
    choices.extend(audio_choices)
    return choices


def preferred_choice_index(choices: list[dict[str, Any]], preference: str) -> int:
    """Return a preselection index; -1 means the user must choose."""
    if not choices or preference == "ask":
        return -1
    if preference == "best":
        return 0
    if preference == "audio":
        return next((i for i, choice in enumerate(choices) if choice["audio_only"]), -1)
    if preference == "lowest":
        videos = [(i, choice) for i, choice in enumerate(choices) if choice["height"] > 0]
        return min(videos, key=lambda pair: pair[1]["height"])[0] if videos else -1
    match = re.fullmatch(r"up_to_(\d{2,5})", str(preference))
    if match:
        max_height = int(match.group(1))
        videos = [(i, choice) for i, choice in enumerate(choices)
                  if 0 < choice["height"] <= max_height]
        return max(videos, key=lambda pair: (pair[1]["height"], pair[1]["fps"], pair[1]["size"]))[0] if videos else -1
    return -1


def parse_timecode(text: str) -> float | None:
    """Parse ``SS``, ``MM:SS``, or ``HH:MM:SS`` (optional fractional seconds).

    Returns ``None`` for blank input. Raises ``ValueError`` for invalid syntax
    or negative/non-finite values.
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) > 3:
        raise ValueError("Use SS, MM:SS, or HH:MM:SS format.")
    try:
        nums = [float(p.strip()) for p in parts]
    except ValueError as exc:
        raise ValueError("Timecode must contain numbers separated by ':'.") from exc
    if any(n < 0 for n in nums):
        raise ValueError("Timecode cannot be negative.")
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        minutes, seconds = nums
        if seconds >= 60:
            raise ValueError("Seconds must be less than 60.")
        return minutes * 60.0 + seconds
    hours, minutes, seconds = nums
    if minutes >= 60 or seconds >= 60:
        raise ValueError("Minutes and seconds must be less than 60.")
    return hours * 3600.0 + minutes * 60.0 + seconds


def format_timecode(seconds: float) -> str:
    """Format non-negative seconds as ``MM:SS`` or ``HH:MM:SS``."""
    total = max(0, int(round(float(seconds))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_timecode_filename(seconds: float) -> str:
    """Windows-safe timecode label for clipped filenames (``-`` instead of ``:``)."""
    return format_timecode(seconds).replace(":", "-")


def validate_clip_range(
    start_text: str,
    end_text: str,
    duration: float | None = None,
) -> tuple[float | None, float | None, str]:
    """Validate optional start/end timecode strings for video trimming.

    Returns ``(start_seconds, end_seconds, error_message)``. When
    ``error_message`` is non-empty, callers must not queue the clip.
    """
    try:
        start = parse_timecode(start_text)
    except ValueError as exc:
        return None, None, f"Start time: {exc}"
    try:
        end = parse_timecode(end_text)
    except ValueError as exc:
        return None, None, f"End time: {exc}"

    if start is None and end is None:
        return None, None, "Enter a start time, an end time, or both."

    dur = float(duration) if duration and float(duration) > 0 else None
    if dur is not None:
        if start is not None and start >= dur:
            return None, None, f"Start time must be before video end ({format_timecode(dur)})."
        if end is not None and end > dur:
            return None, None, f"End time exceeds video duration ({format_timecode(dur)})."

    effective_start = start if start is not None else 0.0
    if end is not None and end <= effective_start:
        return None, None, "End time must be greater than start time."

    return start, end, ""
