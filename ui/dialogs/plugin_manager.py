"""Manifest-driven Plugin Manager dialog (Evolution Phase F & G)."""
from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from engine.plugins import PluginRegistry, validate_plugin_dir


class PluginManagerDialog(QDialog):
    """Inspect, enable/disable, validate, and verify integrity of isolated plugins."""

    def __init__(self, registry: PluginRegistry | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Plugin Manager — ANIMUSVAULT")
        self.resize(760, 440)
        self._registry = registry or PluginRegistry()
        if parent is not None:
            self.setLayoutDirection(parent.layoutDirection())

        layout = QVBoxLayout(self)
        title = QLabel("Manifest-Driven Plugins")
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(title)

        banner = QLabel(
            "Security note: plugins run via isolated python -I subprocesses with scrubbed env and timeouts "
            "(process isolation — NOT an OS kernel sandbox). Only install plugins from trusted authors."
        )
        banner.setWordWrap(True)
        banner.setStyleSheet("color: #d9a441; font-size: 12px;")
        layout.addWidget(banner)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["ID", "Version", "Type", "Permissions", "Enabled", "SHA-256"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        enable_btn = QPushButton("Enable")
        enable_btn.clicked.connect(lambda: self._toggle(True))
        disable_btn = QPushButton("Disable")
        disable_btn.clicked.connect(lambda: self._toggle(False))
        verify_btn = QPushButton("Verify Integrity")
        verify_btn.clicked.connect(self._verify_all)
        validate_btn = QPushButton("Validate Folder…")
        validate_btn.clicked.connect(self._validate_folder)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(enable_btn)
        btn_row.addWidget(disable_btn)
        btn_row.addWidget(verify_btn)
        btn_row.addWidget(validate_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    def refresh(self) -> None:
        items = self._registry.list_plugins()
        self.table.setRowCount(len(items))
        for row, p in enumerate(items):
            self.table.setItem(row, 0, QTableWidgetItem(str(p.get("id") or "")))
            self.table.setItem(row, 1, QTableWidgetItem(str(p.get("version") or "")))
            self.table.setItem(row, 2, QTableWidgetItem(str(p.get("plugin_type") or "")))
            self.table.setItem(row, 3, QTableWidgetItem(", ".join(p.get("permissions") or [])))
            self.table.setItem(row, 4, QTableWidgetItem("Yes" if p.get("enabled") else "No"))
            sha = str(p.get("sha256") or "")
            self.table.setItem(row, 5, QTableWidgetItem(sha[:12] + "…" if sha else "(unsigned)"))

    def _selected_id(self) -> str:
        row = self.table.currentRow()
        if row < 0:
            return ""
        item = self.table.item(row, 0)
        return item.text() if item else ""

    def _toggle(self, enabled: bool) -> None:
        pid = self._selected_id()
        if not pid:
            return
        if enabled:
            self._registry.enable_plugin(pid)
        else:
            self._registry.disable_plugin(pid)
        self.refresh()

    def _verify_all(self) -> None:
        res = self._registry.verify_all()
        QMessageBox.information(self, "Integrity Check", json.dumps(res, indent=2))

    def _validate_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Plugin Directory")
        if not folder:
            return
        ok, errors, manifest = validate_plugin_dir(folder)
        summary = {"valid": ok, "errors": errors, "id": manifest.id if manifest else None}
        QMessageBox.information(self, "Plugin Validation", json.dumps(summary, indent=2))


__all__ = ["PluginManagerDialog"]
