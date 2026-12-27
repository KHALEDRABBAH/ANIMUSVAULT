"""Per-task download segment progress bar widget."""

from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


class SegmentMapWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(6)
        self.setMaximumHeight(6)
        self.segments = []
        self._colors = {
            'idle': QColor("#090A0C"),
            'active': QColor("#E23843"),
            'done': QColor("#3FB950"),
            'error': QColor("#F04A54")
        }

    def set_segments(self, states: list[str]):
        self.segments = states
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        
        w = self.width()
        h = self.height()
        
        if not self.segments:
            painter.fillRect(0, 0, w, h, QColor("#121316"))
            return

        n = len(self.segments)
        gap = 1
        usable_w = w - (gap * (n - 1))
        block_w = usable_w / n
        
        x = 0.0
        for state in self.segments:
            color = self._colors.get(state, self._colors['idle'])
            painter.fillRect(int(x), 0, int(block_w), h, color)
            x += block_w + gap


__all__ = ['SegmentMapWidget']
