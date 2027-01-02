"""Local-first Resource Library backed by SQLite schema v2 (Phase 12).

Never moves or deletes user files on disk. Provides metadata indexing, search,
tagging, SHA-256 duplicate reporting, and non-destructive JSON export/import.
"""
from __future__ import annotations

import hashlib
import mimetypes
import os
import uuid
from typing import Any, Dict, List, Optional

from engine.integrity import redact_url

_EXT_CATEGORIES = {
    "video": (".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".wmv"),
    "audio": (".mp3", ".flac", ".wav", ".m4a", ".ogg", ".opus", ".aac"),
    "image": (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"),
    "document": (".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".epub", ".txt", ".md"),
    "archive": (".zip", ".rar", ".7z", ".tar", ".gz", ".xz", ".bz2"),
    "executable": (".exe", ".msi", ".dmg", ".apk", ".deb", ".rpm"),
    "dataset": (".csv", ".json", ".parquet", ".sqlite", ".db", ".arrow"),
}


def infer_category(filename: str) -> str:
    lower = (filename or "").lower()
    for category, exts in _EXT_CATEGORIES.items():
        if lower.endswith(exts):
            return category
    return "other"


def _compute_sha256(filepath: str) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class ResourceLibrary:
    def __init__(self, db) -> None:
        self.db = db

    def index_file(
        self,
        filepath: str,
        *,
        source_url: str = "",
        task_id: Optional[str] = None,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        compute_hash: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        resolved = os.path.abspath(filepath)
        filename = os.path.basename(resolved)
        size_bytes = os.path.getsize(resolved) if os.path.isfile(resolved) else 0
        sha256 = ""
        if compute_hash and os.path.isfile(resolved) and size_bytes > 0:
            sha256 = _compute_sha256(resolved)
        mime_type = mimetypes.guess_type(filename)[0] or ""
        cat = (category or infer_category(filename)).strip().lower()
        item_id = "lib_" + hashlib.sha256(os.path.normcase(resolved).encode("utf-8", errors="ignore")).hexdigest()[:16]

        item = {
            "id": item_id,
            "task_id": task_id,
            "filename": filename,
            "filepath": resolved,
            "source_url": redact_url(source_url) if source_url else "",
            "category": cat,
            "mime_type": mime_type,
            "size_bytes": size_bytes,
            "sha256": sha256,
            "metadata": dict(metadata or {}),
        }
        self.db.upsert_library_item(item)
        for tag in tags or []:
            self.db.add_library_tag(item_id, tag)
        return self.db.get_library_item(item_id) or item

    def search(
        self, query: str = "", category: str = "", tag: str = "", limit: int = 50, offset: int = 0
    ) -> List[Dict[str, Any]]:
        return self.db.search_library_items(query=query, category=category, tag=tag, limit=limit, offset=offset)

    def get_item(self, item_id: str) -> Optional[Dict[str, Any]]:
        return self.db.get_library_item(item_id)

    def add_tags(self, item_id: str, tags: List[str]) -> Optional[Dict[str, Any]]:
        if not self.db.get_library_item(item_id):
            return None
        for t in tags:
            self.db.add_library_tag(item_id, t)
        return self.db.get_library_item(item_id)

    def remove_tag(self, item_id: str, tag: str) -> Optional[Dict[str, Any]]:
        if not self.db.get_library_item(item_id):
            return None
        self.db.remove_library_tag(item_id, tag)
        return self.db.get_library_item(item_id)

    def find_duplicates(self) -> List[Dict[str, Any]]:
        return self.db.find_library_duplicates()

    def export_metadata(self) -> Dict[str, Any]:
        items = self.db.search_library_items(limit=10000, offset=0)
        return {"schema": "animusvault.library.v1", "count": len(items), "items": items}

    def import_metadata(self, payload: Dict[str, Any]) -> int:
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ValueError("Import payload must contain an 'items' list.")
        imported = 0
        for raw in items:
            if not isinstance(raw, dict) or not raw.get("filename") or not raw.get("filepath"):
                continue
            item_id = str(raw.get("id") or f"lib_{uuid.uuid4().hex[:16]}")
            self.db.upsert_library_item({
                "id": item_id,
                "task_id": raw.get("task_id"),
                "filename": str(raw["filename"]),
                "filepath": str(raw["filepath"]),
                "source_url": str(raw.get("source_url") or ""),
                "category": str(raw.get("category") or infer_category(str(raw["filename"]))),
                "mime_type": str(raw.get("mime_type") or ""),
                "size_bytes": int(raw.get("size_bytes") or 0),
                "sha256": str(raw.get("sha256") or ""),
                "metadata": raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {},
            })
            for tag in raw.get("tags") or []:
                self.db.add_library_tag(item_id, str(tag))
            imported += 1
        return imported


__all__ = ["infer_category", "ResourceLibrary"]
