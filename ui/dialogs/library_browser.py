"""Local-first Resource Library Browser dialog (Evolution Phase G)."""
from __future__ import annotations

import json
from typing import Optional

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from engine.database import DatabaseManager
from engine.library import ResourceLibrary


class LibraryBrowserDialog(QDialog):
    """Search, tag-filter, inspect duplicates, and export the local ResourceLibrary."""

    def __init__(self, db=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Local Resource Library — ANIMUSVAULT")
        self.resize(780, 480)
        self._library = ResourceLibrary(db or DatabaseManager())
        if parent is not None:
            self.setLayoutDirection(parent.layoutDirection())

        layout = QVBoxLayout(self)
        title = QLabel("Local-first Resource Library (search, tags, SHA-256 duplicates)")
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(title)

        filter_row = QHBoxLayout()
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText("Search filename, path, or origin URL...")
        self.category_combo = QComboBox()
        self.category_combo.addItems(["all", "video", "audio", "image", "document", "archive", "executable", "dataset", "other"])
        self.tag_edit = QLineEdit()
        self.tag_edit.setPlaceholderText("Tag filter")
        self.search_btn = QPushButton("Search")
        self.search_btn.clicked.connect(self.refresh)
        self.dup_btn = QPushButton("Find Duplicates")
        self.dup_btn.clicked.connect(self._show_duplicates)
        filter_row.addWidget(self.query_edit, 2)
        filter_row.addWidget(self.category_combo)
        filter_row.addWidget(self.tag_edit, 1)
        filter_row.addWidget(self.search_btn)
        filter_row.addWidget(self.dup_btn)
        layout.addLayout(filter_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Filename", "Category", "Size (B)", "Tags", "SHA-256"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        self.status_label = QLabel("")
        self.export_btn = QPushButton("Export JSON")
        self.export_btn.clicked.connect(self._export_json)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.status_label, 1)
        btn_row.addWidget(self.export_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    def refresh(self) -> None:
        cat = self.category_combo.currentText()
        items = self._library.search(
            query=self.query_edit.text().strip(),
            category="" if cat == "all" else cat,
            tag=self.tag_edit.text().strip(),
            limit=200,
        )
        self._populate(items)
        self.status_label.setText(f"{len(items)} item(s)")

    def _populate(self, items: list) -> None:
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            self.table.setItem(row, 0, QTableWidgetItem(str(item.get("filename") or "")))
            self.table.setItem(row, 1, QTableWidgetItem(str(item.get("category") or "")))
            self.table.setItem(row, 2, QTableWidgetItem(str(item.get("size_bytes") or 0)))
            self.table.setItem(row, 3, QTableWidgetItem(", ".join(item.get("tags") or [])))
            sha = str(item.get("sha256") or "")
            self.table.setItem(row, 4, QTableWidgetItem(sha[:12] + "…" if len(sha) > 12 else sha))

    def _show_duplicates(self) -> None:
        groups = self._library.find_duplicates()
        flat = [it for g in groups for it in g.get("items", [])]
        self._populate(flat)
        self.status_label.setText(f"{len(groups)} duplicate SHA-256 group(s), {len(flat)} file(s)")

    def _export_json(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Library Metadata", "animusvault_library.json", "JSON (*.json)")
        if not path:
            return
        payload = self._library.export_metadata()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        QMessageBox.information(self, "Export Complete", f"Exported {payload['count']} library records.")


__all__ = ["LibraryBrowserDialog"]
