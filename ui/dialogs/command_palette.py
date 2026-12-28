"""VS Code-style Ctrl+K Command Palette for quick actions and navigation."""
from __future__ import annotations

from typing import Callable, List, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)


class CommandPaletteDialog(QDialog):
    """Filterable modal launcher for app commands."""

    def __init__(self, commands: List[Tuple[str, str, Callable[[], None]]], parent=None):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint)
        self.setModal(True)
        self.setMinimumSize(540, 360)
        self.resize(580, 390)
        self._commands = list(commands)
        self._selected_callback = None

        self.setStyleSheet("""
            QDialog { background: #13161E; border: 1px solid #353B4D; border-radius: 10px; }
            QLineEdit {
                background: #0B0C10; color: #F5F6F8; border: 1px solid #C82337;
                border-radius: 7px; padding: 10px 12px; font-size: 13px;
            }
            QListWidget { background: transparent; border: none; color: #E2E5EC; outline: none; }
            QListWidget::item { padding: 9px 10px; border-radius: 6px; }
            QListWidget::item:selected { background: #2A161C; color: #FFFFFF; }
            QLabel { color: #8B92A3; font-size: 11px; }
        """)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(8)

        hint = QLabel("COMMAND PALETTE  ·  ESC to close  ·  Enter to run")
        lay.addWidget(hint)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Type a command (e.g. LinkGrabber, Drop Basket, Settings, Update)...")
        self.search.textChanged.connect(self._refilter)
        self.search.returnPressed.connect(self._run_selected)
        lay.addWidget(self.search)

        self.list_widget = QListWidget()
        self.list_widget.itemActivated.connect(lambda *_: self._run_selected())
        lay.addWidget(self.list_widget, 1)

        self._refilter("")
        self.search.setFocus()

    def _refilter(self, query: str) -> None:
        needle = (query or "").strip().lower()
        self.list_widget.clear()
        for title, subtitle, cb in self._commands:
            hay = f"{title} {subtitle}".lower()
            if needle and needle not in hay:
                continue
            label = f"{title}    —    {subtitle}" if subtitle else title
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, cb)
            self.list_widget.addItem(item)
        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def _run_selected(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        self._selected_callback = item.data(Qt.UserRole)
        self.accept()

    def execute_selected(self) -> bool:
        if callable(self._selected_callback):
            self._selected_callback()
            return True
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Down and self.list_widget.count():
            self.list_widget.setCurrentRow(min(self.list_widget.currentRow() + 1, self.list_widget.count() - 1))
            return
        if event.key() == Qt.Key_Up and self.list_widget.count():
            self.list_widget.setCurrentRow(max(self.list_widget.currentRow() - 1, 0))
            return
        super().keyPressEvent(event)


__all__ = ["CommandPaletteDialog"]
