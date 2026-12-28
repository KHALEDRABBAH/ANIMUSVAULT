"""Recent aggregate transfer throughput with a restorable session trace."""

from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer, QRectF
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from engine.utils import fmt_speed


class SpeedGraph(QWidget):
    SAMPLE_COUNT = 60

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SpeedGraph")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(90)
        self._history = [0.0] * self.SAMPLE_COUNT
        self._current = 0.0
        self._peak = 0.0
        self._avg = 0.0
        self._has_history = False
        self._live = False
        self._paint_requested = False
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.timeout.connect(self._do_update)

    @property
    def current_speed_kb(self) -> float:
        return self._current

    @property
    def peak_speed_kb(self) -> float:
        return self._peak

    @property
    def average_speed_kb(self) -> float:
        return self._avg

    def export_history(self) -> list[float]:
        """Return the bounded, JSON-safe sample window for app settings."""
        return list(self._history)

    def set_history(self, samples) -> None:
        """Restore a previously recorded trace, ignoring malformed values."""
        clean = []
        if isinstance(samples, (list, tuple)):
            for sample in samples[-self.SAMPLE_COUNT:]:
                try:
                    value = float(sample)
                except (TypeError, ValueError, OverflowError):
                    continue
                if math.isfinite(value):
                    clean.append(max(0.0, value))
        self._history = ([0.0] * (self.SAMPLE_COUNT - len(clean))) + clean
        self._current = 0.0
        self._live = False
        self._recompute_stats()
        self._request_repaint()

    def add_point(self, speed_kb: float) -> None:
        """Record one real aggregate sample while a transfer is active."""
        try:
            speed = float(speed_kb or 0.0)
        except (TypeError, ValueError, OverflowError):
            speed = 0.0
        if not math.isfinite(speed):
            speed = 0.0
        self._current = max(0.0, speed)
        self._live = True
        self._history.pop(0)
        self._history.append(self._current)
        self._recompute_stats()
        self._request_repaint()

    def set_idle(self) -> None:
        """Show a zero current rate while preserving the last useful trace."""
        if not self._live and self._current == 0.0:
            return
        if self._live:
            self._history.pop(0)
            self._history.append(0.0)
        self._current = 0.0
        self._live = False
        self._recompute_stats()
        self._request_repaint()

    def _recompute_stats(self) -> None:
        measured = [value for value in self._history if value > 0.0]
        self._has_history = bool(measured)
        self._peak = max(measured, default=0.0)
        self._avg = sum(measured) / len(measured) if measured else 0.0

    def _request_repaint(self) -> None:
        if not self._paint_requested:
            self._paint_requested = True
            self._debounce_timer.start(80)

    def _do_update(self):
        self._paint_requested = False
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.width(), self.height()

        margin = 16.0
        title_font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        label_font = QFont("Segoe UI", 8)
        painter.setFont(title_font)
        title = (
            "LIVE TRANSFER SPEED" if self._live or not self._has_history
            else "LAST TRANSFER SESSION"
        )
        painter.setPen(QColor("#E87982") if self._live else QColor("#B9B5B6"))
        painter.drawText(
            QRectF(margin + 2, 8, 230, 18), Qt.AlignmentFlag.AlignVCenter, title
        )

        stats = [
            ("NOW", self._current, "#F4F0EB"),
            ("AVERAGE", self._avg, "#BDB5B6"),
            ("PEAK", self._peak, "#E87982"),
        ]
        painter.setFont(label_font)
        right = width - margin
        for label, value, color in reversed(stats):
            value_text = fmt_speed(int(value * 1024)) if value > 0 else "0 B/s"
            group = f"{label}  {value_text}"
            group_width = painter.fontMetrics().horizontalAdvance(group)
            right -= group_width
            painter.setPen(QColor("#817C80"))
            painter.drawText(
                QRectF(right, 8, group_width, 18), Qt.AlignmentFlag.AlignVCenter, label
            )
            label_width = painter.fontMetrics().horizontalAdvance(label + "  ")
            painter.setPen(QColor(color))
            painter.drawText(
                QRectF(right + label_width, 8, group_width - label_width, 18),
                Qt.AlignmentFlag.AlignVCenter,
                value_text,
            )
            right -= 18

        plot = QRectF(
            margin + 70,
            36,
            max(0.0, width - margin * 2 - 76),
            max(0.0, height - 59),
        )
        maximum = max(max(self._history, default=0.0) * 1.18, 16.0)
        painter.setFont(label_font)
        painter.setPen(QColor("#827D80"))
        painter.drawText(
            QRectF(margin, plot.top() - 7, 60, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            fmt_speed(int(maximum * 1024)),
        )
        painter.drawText(
            QRectF(margin, plot.bottom() - 7, 60, 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "0 B/s",
        )

        grid_pen = QPen(QColor("#303136"), 1)
        grid_pen.setStyle(Qt.PenStyle.DotLine)
        painter.setPen(grid_pen)
        for fraction in (0.0, 0.5, 1.0):
            y = plot.top() + plot.height() * fraction
            painter.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))
        for fraction in (0.0, 0.25, 0.5, 0.75, 1.0):
            x = plot.left() + plot.width() * fraction
            painter.drawLine(int(x), int(plot.top()), int(x), int(plot.bottom()))

        if not self._has_history:
            painter.setPen(QColor("#C4BFC1"))
            painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            painter.drawText(
                QRectF(plot.left(), plot.top() + 4, plot.width(), 18),
                Qt.AlignmentFlag.AlignCenter,
                "NO TRANSFER HISTORY YET",
            )
            painter.setPen(QColor("#817C80"))
            painter.setFont(label_font)
            painter.drawText(
                QRectF(plot.left(), plot.top() + 21, plot.width(), 16),
                Qt.AlignmentFlag.AlignCenter,
                "Start a download to populate the live speed chart.",
            )
            return

        line = QPainterPath()
        pts = []
        for index, value in enumerate(self._history):
            x = plot.left() + index * plot.width() / (len(self._history) - 1)
            y = plot.bottom() - min(value / maximum, 1.0) * plot.height()
            pts.append((x, y))
        line.moveTo(pts[0][0], pts[0][1])
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            cx = (x0 + x1) * 0.5
            line.cubicTo(cx, y0, cx, y1, x1, y1)

        area = QPainterPath(line)
        area.lineTo(plot.right(), plot.bottom())
        area.lineTo(plot.left(), plot.bottom())
        area.closeSubpath()
        gradient = QLinearGradient(plot.topLeft(), plot.bottomLeft())
        gradient.setColorAt(0.0, QColor(240, 86, 104, 92))
        gradient.setColorAt(0.65, QColor(200, 35, 55, 22))
        gradient.setColorAt(1.0, QColor(200, 35, 55, 0))
        painter.fillPath(area, gradient)

        line_color = QColor("#F05668")
        line_pen = QPen(line_color, 2.0)
        line_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        line_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(line_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line)
        last_y = pts[-1][1]
        painter.setPen(QPen(QColor("#F5F6F8"), 1.6))
        painter.setBrush(line_color)
        painter.drawEllipse(QRectF(plot.right() - 4.0, last_y - 4.0, 8, 8))

        painter.setFont(label_font)
        painter.setPen(QColor("#827D80"))
        painter.drawText(
            QRectF(plot.left(), plot.bottom() + 1, 55, 13),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "30s ago",
        )
        painter.drawText(
            QRectF(plot.right() - 42, plot.bottom() + 1, 42, 13),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "now",
        )
