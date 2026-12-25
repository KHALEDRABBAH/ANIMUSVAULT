from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtCore import Qt, QRectF
from ui.theme import ThemeTokens

class SegmentStrip(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(8)
        self._segments = [] # List of tuples: (state_str)
        
    def update_segments(self, segments):
        self._segments = segments
        self.update()

    def paintEvent(self, event):
        if not self._segments:
            return
            
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        num = len(self._segments)
        if num == 0:
            return
            
        w = self.width()
        h = self.height()
        
        spacing = 2 if num < 50 else 0
        seg_w = (w - (spacing * (num - 1))) / num
        
        x = 0
        for state in self._segments:
            color = QColor(ThemeTokens.COLOR_BG)
            if state == 'active':
                color = QColor(ThemeTokens.COLOR_ACCENT)
            elif state == 'complete':
                color = QColor(ThemeTokens.COLOR_SUCCESS)
            elif state == 'failed':
                color = QColor(ThemeTokens.COLOR_DANGER)
            elif state == 'waiting':
                color = QColor(ThemeTokens.COLOR_BORDER)
            
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(x, 0, seg_w, h), 2, 2)
            
            x += seg_w + spacing
