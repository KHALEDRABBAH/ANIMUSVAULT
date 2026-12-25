"""Resource classifier (section 7).

Priority order (highest first) — extensions are the LEAST trustworthy signal:
  1. explicit MIME type (server header or structured metadata)
  2. known extension mapped to a category
  3. URL heuristics
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit, unquote

from discovery.models import ResourceKind, Confidence

# --- MIME -> kind -----------------------------------------------------------
MIME_KINDS = {
    "video": ResourceKind.VIDEO,
    "audio": ResourceKind.AUDIO,
    "image": ResourceKind.IMAGE,
}
MIME_EXACT = {
    "application/pdf": ResourceKind.DOCUMENT,
    "application/epub+zip": ResourceKind.DOCUMENT,
    "application/msword": ResourceKind.DOCUMENT,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ResourceKind.DOCUMENT,
    "application/vnd.ms-excel": ResourceKind.DOCUMENT,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ResourceKind.DOCUMENT,
    "application/vnd.ms-powerpoint": ResourceKind.DOCUMENT,
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ResourceKind.DOCUMENT,
    "text/rtf": ResourceKind.DOCUMENT,
    "application/zip": ResourceKind.ARCHIVE,
    "application/x-zip-compressed": ResourceKind.ARCHIVE,
    "application/x-7z-compressed": ResourceKind.ARCHIVE,
    "application/x-rar-compressed": ResourceKind.ARCHIVE,
    "application/vnd.rar": ResourceKind.ARCHIVE,
    "application/x-tar": ResourceKind.ARCHIVE,
    "application/gzip": ResourceKind.ARCHIVE,
    "application/x-bzip2": ResourceKind.ARCHIVE,
    "application/x-iso9660-image": ResourceKind.ARCHIVE,
    "application/x-msdownload": ResourceKind.EXECUTABLE,
    "application/x-executable": ResourceKind.EXECUTABLE,
    "application/vnd.microsoft.portable-executable": ResourceKind.EXECUTABLE,
    "application/x-dosexec": ResourceKind.EXECUTABLE,
    "application/x-msi": ResourceKind.INSTALLER,
    "application/vnd.android.package-archive": ResourceKind.INSTALLER,
    "application/x-apple-diskimage": ResourceKind.INSTALLER,
    "text/plain": ResourceKind.TEXT,
    "text/markdown": ResourceKind.TEXT,
    "text/html": ResourceKind.WEBPAGE,
    "application/xhtml+xml": ResourceKind.WEBPAGE,
    "text/csv": ResourceKind.DATASET,
    "application/json": ResourceKind.DATASET,
    "application/parquet": ResourceKind.DATASET,
    "application/x-hdf5": ResourceKind.DATASET,
    "application/vnd.apple.mpegurl": ResourceKind.MEDIA_MANIFEST,
    "application/x-mpegurl": ResourceKind.MEDIA_MANIFEST,
    "application/dash+xml": ResourceKind.MEDIA_MANIFEST,
}

# --- extension -> kind (fallback, LOW confidence) ---------------------------
EXT_KINDS = {
    ResourceKind.VIDEO: ("mp4", "mkv", "avi", "mov", "webm", "flv", "wmv", "m4v", "mpg", "mpeg", "ts", "3gp"),
    ResourceKind.AUDIO: ("mp3", "m4a", "wav", "flac", "ogg", "opus", "aac", "wma", "aiff"),
    ResourceKind.IMAGE: ("jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "tiff", "ico", "heic", "avif"),
    ResourceKind.DOCUMENT: ("pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "epub", "rtf", "djvu"),
    ResourceKind.ARCHIVE: ("zip", "rar", "7z", "tar", "gz", "bz2", "xz", "iso", "cab", "tgz"),
    ResourceKind.EXECUTABLE: ("exe", "bin", "dll", "so", "dylib", "app", "com", "scr"),
    ResourceKind.INSTALLER: ("msi", "apk", "dmg", "deb", "rpm", "appimage", "flatpak"),
    ResourceKind.TEXT: ("txt", "md", "log", "nfo", "srt", "vtt", "ass"),
    ResourceKind.DATASET: ("csv", "tsv", "json", "parquet", "h5", "hdf5", "sqlite", "db"),
    ResourceKind.MEDIA_MANIFEST: ("m3u8", "mpd", "pls"),
}


def _normalize_mime(mime: str) -> str:
    return (mime or "").split(";")[0].strip().lower()


def _ext_from_url(url: str) -> str:
    path = unquote(urlsplit(url).path)
    if "." not in path:
        return ""
    return path.rsplit(".", 1)[-1].lower()


def classify_resource(
    url: str,
    mime_type: str = "",
    name: str = "",
) -> tuple:
    """Classify a resource. Returns (ResourceKind, Confidence, detail).

    MIME wins over extensions: a file named video.mp4 served as
    application/zip is an archive, not a video.
    """
    mime = _normalize_mime(mime_type)

    if mime:
        if mime in MIME_EXACT:
            return MIME_EXACT[mime], Confidence.HIGH, f"MIME type {mime}"
        major = mime.split("/", 1)[0]
        if major in MIME_KINDS:
            return MIME_KINDS[major], Confidence.HIGH, f"MIME type {mime}"

    ext = _ext_from_url(name or url)
    if ext:
        for kind, exts in EXT_KINDS.items():
            if ext in exts:
                return kind, Confidence.LOW, f".{ext} extension"

    # No extension at all and no MIME → likely a dynamic page
    if not ext:
        return ResourceKind.WEBPAGE, Confidence.NONE, "no extension / no MIME info"

    return ResourceKind.UNKNOWN, Confidence.LOW, f"unknown .{ext} extension"
