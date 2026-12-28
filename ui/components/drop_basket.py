"""Always-on-top Floating Drop Basket widget for drag-and-drop URL queuing."""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget


class DropBasketWindow(QWidget):
    """Compact translucent floating target that accepts dropped URLs or text."""

    urls_dropped = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.setFixedSize(212, 54)
        self._drag_offset = QPoint()

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)

        self._pill = QWidget(self)
        self._pill.setObjectName("DropBasketPill")
        self._pill.setStyleSheet("""
            #DropBasketPill {
                background: rgba(19, 22, 30, 232);
                border: 1.5px solid #C82337;
                border-radius: 24px;
            }
            QLabel { color: #F5F6F8; font-weight: 600; font-size: 12px; background: transparent; }
            QPushButton {
                background: transparent; color: #8B92A3; border: none;
                font-size: 14px; font-weight: 700; padding: 0 4px;
            }
            QPushButton:hover { color: #FFFFFF; }
        """)
        pill_lay = QHBoxLayout(self._pill)
        pill_lay.setContentsMargins(16, 8, 10, 8)
        pill_lay.setSpacing(8)

        self._dot = QLabel("↓")
        self._dot.setStyleSheet("color: #F05668; font-size: 16px; font-weight: 800;")
        pill_lay.addWidget(self._dot)

        self._label = QLabel("Drop links to Vault")
        pill_lay.addWidget(self._label, 1)

        close_btn = QPushButton("×")
        close_btn.setToolTip("Hide drop basket")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.hide)
        pill_lay.addWidget(close_btn)

        row.addWidget(self._pill)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            self._label.setText("Release to extract!")
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self._label.setText("Drop links to Vault")
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        parts = []
        mime = event.mimeData()
        if mime.hasUrls():
            for u in mime.urls():
                parts.append(u.toString())
        elif mime.hasText():
            parts.append(mime.text())
        payload = "\n".join(p for p in parts if p).strip()
        self._label.setText("Queued!" if payload else "Drop links to Vault")
        if payload:
            self.urls_dropped.emit(payload)
            event.acceptProposedAction()
        else:
            event.ignore()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and not self._drag_offset.isNull():
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()


__all__ = ["DropBasketWindow"]
