"""Dashboard metric summary card widget."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout
from pyside6_fluent_ui.style import set_fluent_property


class DashboardCard(QFrame):
    def __init__(self, title: str, value: str, icon: str, icon_bg: str, parent=None):
        super().__init__(parent)
        set_fluent_property(self, "fluentRole", "card")
        self.setObjectName("MetricCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        accent_color = {
            "01": "#F05668",
            "02": "#E3B341",
            "03": "#58A6FF",
            "04": "#3FB950",
            "05": "#F85149",
            "06": "#A371F7",
        }.get(str(icon), "#F05668")

        self.index_lbl = QLabel("")
        self.index_lbl.setObjectName("MetricIndex")
        self.index_lbl.setFixedSize(16, 3)
        self.index_lbl.setStyleSheet(f"background: {accent_color}; border-radius: 1px;")
        top_row.addWidget(self.index_lbl, 0, Qt.AlignVCenter)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("MetricEyebrow")
        self.title_lbl.setMinimumWidth(0)
        top_row.addWidget(self.title_lbl, 1, Qt.AlignVCenter)
        lay.addLayout(top_row)

        self.value_lbl = QLabel(value)
        self.value_lbl.setObjectName("MetricValue")
        self.value_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.value_lbl)
        self.setMinimumHeight(58)
        self.setMaximumHeight(66)
        
    def set_value(self, value: str):
        self.value_lbl.setText(value)


__all__ = ['DashboardCard']
