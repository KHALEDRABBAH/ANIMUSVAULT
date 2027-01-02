"""Declarative Automation Studio dialog wired to WorkflowEngine (Evolution Phase E & G)."""
from __future__ import annotations

import json

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from engine.database import DatabaseManager
from engine.library import ResourceLibrary
from engine.workflows import WorkflowDefinition, WorkflowEngine

_TEMPLATE_JSON = {
    "id": "custom_resolve_note",
    "name": "Resolve & Log Note",
    "description": "Validate URL and select engine without starting a download.",
    "trigger": "manual",
    "enabled": True,
    "steps": [
        {"id": "resolve", "action": "resolve_url", "params": {"probe": False}},
        {"id": "note", "action": "log_note", "when": "allowed", "params": {"message": "Ready"}},
    ],
}


class AutomationStudioDialog(QDialog):
    """Author, validate, run, and inspect declarative acquisition workflows."""

    def __init__(self, manager=None, db=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Automation Studio — ANIMUSVAULT")
        self.resize(820, 520)
        database = db or DatabaseManager()
        self._engine = WorkflowEngine(database, manager=manager, library=ResourceLibrary(database))
        if parent is not None:
            self.setLayoutDirection(parent.layoutDirection())

        layout = QVBoxLayout(self)
        title = QLabel(
            "Declarative Workflow Automation (allowlisted actions, no eval/shell)"
        )
        title.setStyleSheet("font-size: 14px; font-weight: 600;")
        layout.addWidget(title)

        splitter = QSplitter()
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(QLabel("Saved Workflows"))
        self.wf_list = QListWidget()
        self.wf_list.currentTextChanged.connect(self._on_select_wf)
        left_lay.addWidget(self.wf_list, 1)
        new_btn = QPushButton("Load Template")
        new_btn.clicked.connect(lambda: self.editor.setPlainText(json.dumps(_TEMPLATE_JSON, indent=2)))
        left_lay.addWidget(new_btn)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.addWidget(QLabel("Workflow Definition JSON"))
        self.editor = QTextEdit()
        self.editor.setPlainText(json.dumps(_TEMPLATE_JSON, indent=2))
        right_lay.addWidget(self.editor, 2)

        ctx_row = QHBoxLayout()
        ctx_row.addWidget(QLabel("Run Context JSON:"))
        self.ctx_edit = QLineEdit('{"url": "https://example.com/archive.zip"}')
        ctx_row.addWidget(self.ctx_edit, 1)
        right_lay.addLayout(ctx_row)

        btn_row = QHBoxLayout()
        save_btn = QPushButton("Validate & Save")
        save_btn.clicked.connect(self._save_workflow)
        run_btn = QPushButton("Run Selected")
        run_btn.clicked.connect(self._run_selected)
        del_btn = QPushButton("Delete")
        del_btn.clicked.connect(self._delete_selected)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(save_btn)
        btn_row.addWidget(run_btn)
        btn_row.addWidget(del_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        right_lay.addLayout(btn_row)

        right_lay.addWidget(QLabel("Execution Output / Persisted Logs"))
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        right_lay.addWidget(self.log_view, 1)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([220, 600])
        layout.addWidget(splitter, 1)

        self.refresh_list()

    def refresh_list(self) -> None:
        self.wf_list.clear()
        for wf in self._engine.list_workflows():
            self.wf_list.addItem(wf["id"])

    def _on_select_wf(self, wf_id: str) -> None:
        if not wf_id:
            return
        rec = self._engine.get_workflow(wf_id)
        if rec:
            self.editor.setPlainText(json.dumps(rec["definition"], indent=2))
            runs = self._engine.list_runs(workflow_id=wf_id, limit=5)
            self.log_view.setPlainText(json.dumps(runs, indent=2))

    def _save_workflow(self) -> None:
        try:
            raw = json.loads(self.editor.toPlainText())
            defn = WorkflowDefinition.from_dict(raw)
            self._engine.save_workflow(defn)
            self.refresh_list()
            self.log_view.setPlainText(f"Saved workflow '{defn.id}'.")
        except Exception as exc:
            QMessageBox.warning(self, "Invalid Workflow", str(exc))

    def _run_selected(self) -> None:
        item = self.wf_list.currentItem()
        if item is None:
            return
        try:
            ctx = json.loads(self.ctx_edit.text() or "{}")
            res = self._engine.run_workflow(item.text(), context=ctx)
            self.log_view.setPlainText(json.dumps(res, indent=2))
        except Exception as exc:
            QMessageBox.warning(self, "Workflow Failed", str(exc))

    def _delete_selected(self) -> None:
        item = self.wf_list.currentItem()
        if item is None:
            return
        self._engine.delete_workflow(item.text())
        self.refresh_list()
        self.log_view.setPlainText(f"Deleted workflow '{item.text()}'.")


__all__ = ["AutomationStudioDialog"]
