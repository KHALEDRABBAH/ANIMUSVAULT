"""Local offline AI transcription & SRT subtitle generation (Whisper).

Supports `faster-whisper` or `openai-whisper` when installed locally. Never
sends user audio to external cloud APIs.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Iterable, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TranscriptSegment:
    start: float
    end: float
    text: str


def find_whisper_backend() -> Optional[str]:
    """Return ``'faster-whisper'``, ``'whisper'``, or ``None`` if unavailable."""
    for mod, name in (("faster_whisper", "faster-whisper"), ("whisper", "whisper")):
        try:
            __import__(mod)
            return name
        except ImportError:
            continue
    return None


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp ``HH:MM:SS,mmm``."""
    total_ms = max(0, int(round(float(seconds) * 1000.0)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def segments_to_srt(segments: Iterable[TranscriptSegment]) -> str:
    """Serialize transcript segments into standard UTF-8 SRT content."""
    blocks = []
    idx = 1
    for seg in segments:
        text = str(seg.text or "").strip()
        if not text:
            continue
        start = format_srt_timestamp(seg.start)
        end = format_srt_timestamp(max(seg.end, seg.start + 0.1))
        blocks.append(f"{idx}\n{start} --> {end}\n{text}")
        idx += 1
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def transcribe_media_to_srt(
    media_path: str,
    *,
    output_srt_path: Optional[str] = None,
    model_size: str = "base",
    language: Optional[str] = None,
) -> tuple[bool, str]:
    """Transcribe a local audio/video file to ``.srt`` offline using Whisper.

    Returns ``(success, output_path_or_error_message)``.
    """
    if not media_path or not os.path.isfile(media_path):
        return False, "Media file does not exist."
    backend = find_whisper_backend()
    if backend is None:
        return (
            False,
            "No local Whisper backend installed. Run: pip install faster-whisper",
        )

    out_path = output_srt_path or (os.path.splitext(media_path)[0] + ".srt")
    lang = language.strip().lower() if language and language.strip().lower() != "auto" else None
    safe_model = model_size if model_size in {"tiny", "base", "small", "medium", "large-v3"} else "base"

    try:
        segs: list[TranscriptSegment] = []
        if backend == "faster-whisper":
            from faster_whisper import WhisperModel
            model = WhisperModel(safe_model, device="auto", compute_type="int8")
            raw_segs, _info = model.transcribe(media_path, language=lang, vad_filter=True)
            for s in raw_segs:
                segs.append(TranscriptSegment(float(s.start), float(s.end), str(s.text)))
        else:
            import whisper
            model = whisper.load_model(safe_model)
            result = model.transcribe(media_path, language=lang)
            for s in (result.get("segments") or []):
                segs.append(TranscriptSegment(float(s["start"]), float(s["end"]), str(s["text"])))

        srt_text = segments_to_srt(segs)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(srt_text)
        logger.info("[WHISPER] Wrote %d segments -> %s", len(segs), out_path)
        return True, out_path
    except Exception as exc:
        logger.warning("[WHISPER] Transcription failed: %s", exc)
        return False, str(exc)


__all__ = [
    "TranscriptSegment",
    "find_whisper_backend",
    "format_srt_timestamp",
    "segments_to_srt",
    "transcribe_media_to_srt",
]
