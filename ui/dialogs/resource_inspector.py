"""Universal Resource Inspector dialog (Phase 11).

Queries ``IntelligentAcquisitionRouter`` to display verified vs estimated
resource fields, selected engine rationale, fallback engines, warnings, and
one-click queueing while honoring active Arabic RTL / LTR layout direction.
"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from engine.router import IntelligentAcquisitionRouter


class ResourceInspectorDialog(QDialog):
    """Inspect a resource URL before queueing it."""

    def __init__(self, initial_url: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Universal Resource Inspector — ANIMUSVAULT")
        self.resize(620, 440)
        self.selected_url: Optional[str] = None
        self.selected_engine: Optional[str] = None
        self._router = IntelligentAcquisitionRouter()

        if parent is not None:
            self.setLayoutDirection(parent.layoutDirection())

        layout = QVBoxLayout(self)
        title = QLabel("Inspect a resource URL before downloading")
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(title)

        row = QHBoxLayout()
        self.url_edit = QLineEdit(initial_url)
        self.url_edit.setPlaceholderText("https://example.com/file.zip or magnet:?xt=urn:btih:...")
        self.probe_cb = QCheckBox("HEAD probe")
        self.probe_cb.setChecked(True)
        self.inspect_btn = QPushButton("Inspect")
        self.inspect_btn.clicked.connect(self._run_inspect)
        row.addWidget(self.url_edit, 1)
        row.addWidget(self.probe_cb)
        row.addWidget(self.inspect_btn)
        layout.addLayout(row)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Inspection plan, verified vs estimated fields, and engine rationale will appear here.")
        layout.addWidget(self.output, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.queue_btn = QPushButton("Queue Download")
        self.queue_btn.setEnabled(False)
        self.queue_btn.clicked.connect(self._accept_queue)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.queue_btn)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        if initial_url.strip():
            self._run_inspect()

    def _run_inspect(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self.output.setPlainText("Enter a URL to inspect.")
            self.queue_btn.setEnabled(False)
            return
        plan = self._router.plan(url, probe=self.probe_cb.isChecked())
        lines = [
            f"Allowed: {plan.allowed}",
            f"Provider: {plan.provider}",
            f"Resource Kind: {plan.resource_kind}",
            f"Selected Engine: {plan.selected_engine or '—'}",
            f"Fallback Engines: {', '.join(plan.fallback_engines) or 'none'}",
            f"Filename: {plan.filename or 'unknown'}",
            f"MIME Type: {plan.mime_type or 'unknown'}",
            f"Size (bytes): {plan.estimated_size if plan.estimated_size > 0 else 'unknown'}",
            f"Range Resume: {plan.supports_range}",
            f"Recommended Segments: {plan.recommended_segments}",
            f"Auth Required: {plan.auth_required}",
            "",
            f"Verified Fields: {', '.join(sorted(set(plan.verified_fields))) or 'none'}",
            f"Estimated Fields: {', '.join(sorted(set(plan.estimated_fields))) or 'none'}",
        ]
        if plan.error:
            lines += ["", f"Error: {plan.error}"]
        if plan.reasons:
            lines += ["", "Reasons:"] + [f"  - {r}" for r in plan.reasons]
        if plan.warnings:
            lines += ["", "Warnings:"] + [f"  - {w}" for w in plan.warnings]
        self.output.setPlainText("\n".join(lines))
        self.selected_url = url if plan.allowed else None
        self.selected_engine = plan.selected_engine if plan.allowed else None
        self.queue_btn.setEnabled(bool(plan.allowed))

    def _accept_queue(self) -> None:
        if self.selected_url:
            self.accept()


__all__ = ["ResourceInspectorDialog"]
