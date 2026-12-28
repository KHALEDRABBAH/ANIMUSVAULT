"""JDownloader-style Smart LinkGrabber & Batch Pattern expander dialog."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
)

from engine.batch_patterns import extract_links_from_text
from pyside6_fluent_ui.style import set_fluent_property
from ui._shared import _tr


class LinkGrabberDialog(QDialog):
    """Extract, expand batch patterns, filter by regex, and queue selected links."""

    def __init__(self, initial_text: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Smart LinkGrabber · ANIMUSVAULT"))
        self.setMinimumSize(780, 560)
        self.selected_urls: list[str] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)

        lay.addWidget(QLabel(_tr("Paste messy text, webpages, or batch patterns like https://host/part_[001-020].zip:")))

        self.raw_input = QTextEdit()
        self.raw_input.setMaximumHeight(110)
        self.raw_input.setPlaceholderText("Paste links or text containing URLs...")
        if initial_text:
            self.raw_input.setPlainText(initial_text)
        lay.addWidget(self.raw_input)

        filter_row = QHBoxLayout()
        self.regex_edit = QLineEdit()
        self.regex_edit.setPlaceholderText(_tr("Optional regex filter (e.g. \\.(mp4|zip)$)"))
        filter_row.addWidget(self.regex_edit, 1)

        self.expand_cb = QCheckBox(_tr("Expand [start-end] patterns"))
        self.expand_cb.setChecked(True)
        filter_row.addWidget(self.expand_cb)

        scan_btn = QPushButton(_tr("Scan Text"))
        scan_btn.clicked.connect(self.rescan)
        filter_row.addWidget(scan_btn)
        lay.addLayout(filter_row)

        self.summary_label = QLabel(_tr("0 links detected"))
        lay.addWidget(self.summary_label)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([_tr("Use"), _tr("Package"), _tr("File"), _tr("URL")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)

        footer = QHBoxLayout()
        sel_all = QPushButton(_tr("Select All"))
        sel_all.clicked.connect(lambda: self._set_all(Qt.Checked))
        sel_none = QPushButton(_tr("Clear Selection"))
        sel_none.clicked.connect(lambda: self._set_all(Qt.Unchecked))
        footer.addWidget(sel_all)
        footer.addWidget(sel_none)
        footer.addStretch()

        cancel = QPushButton(_tr("Cancel"))
        cancel.clicked.connect(self.reject)
        queue_btn = QPushButton(_tr("Queue Selected"))
        set_fluent_property(queue_btn, "fluentAppearance", "primary")
        queue_btn.clicked.connect(self._accept_selected)
        footer.addWidget(cancel)
        footer.addWidget(queue_btn)
        lay.addLayout(footer)

        if initial_text:
            self.rescan()

    def rescan(self) -> None:
        raw = self.raw_input.toPlainText()
        regex_text = self.regex_edit.text().strip()
        try:
            items = extract_links_from_text(
                raw,
                regex_filter=regex_text,
                expand_patterns=self.expand_cb.isChecked(),
            )
        except Exception as exc:
            self.summary_label.setText(f"Invalid regex: {exc}")
            return

        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            chk.setCheckState(Qt.Checked)
            chk.setData(Qt.UserRole, item.url)
            self.table.setItem(row, 0, chk)
            self.table.setItem(row, 1, QTableWidgetItem(item.package))
            self.table.setItem(row, 2, QTableWidgetItem(item.filename))
            self.table.setItem(row, 3, QTableWidgetItem(item.url))
        self.summary_label.setText(f"{len(items)} link(s) ready")

    def _set_all(self, state) -> None:
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None:
                cell.setCheckState(state)

    def _accept_selected(self) -> None:
        urls: list[str] = []
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None and cell.checkState() == Qt.Checked:
                u = cell.data(Qt.UserRole)
                if u:
                    urls.append(str(u))
        self.selected_urls = urls
        self.accept()


__all__ = ["LinkGrabberDialog"]
