from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from ui.theme import ThemeTokens

class StatusPill(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(24)
        
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(8, 0, 8, 0)
        self.lay.setSpacing(6)
        
        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(14, 14)
        
        self.text_lbl = QLabel()
        self.text_lbl.setFont(ThemeTokens.caption_semibold_font())
        
        self.lay.addWidget(self.icon_lbl)
        self.lay.addWidget(self.text_lbl)
        
        self.update_state('QUEUED')

    def update_state(self, state_str: str, extra_info: str = ""):
        color = ThemeTokens.COLOR_TEXT_SEC
        bg = ThemeTokens.COLOR_BORDER
        icon_str = "⌛"
        text_str = state_str.title()
        
        if state_str == 'DOWNLOADING':
            color = ThemeTokens.COLOR_ACCENT
            bg = f"{ThemeTokens.COLOR_ACCENT}22" # transparent accent
            icon_str = "⭳"
        elif state_str == 'COMPLETE':
            color = ThemeTokens.COLOR_SUCCESS
            bg = f"{ThemeTokens.COLOR_SUCCESS}22"
            icon_str = "✓"
        elif state_str == 'FAILED':
            color = ThemeTokens.COLOR_DANGER
            bg = f"{ThemeTokens.COLOR_DANGER}22"
            icon_str = "⚠"
        elif state_str == 'PAUSED':
            icon_str = "⏸"
        elif state_str == 'VERIFYING':
            color = ThemeTokens.COLOR_INFO
            bg = f"{ThemeTokens.COLOR_INFO}22"
            icon_str = "⟳"
            
        if extra_info:
            text_str += f" {extra_info}"
            
        self.setStyleSheet(f"""
            QWidget {{
                background-color: {bg};
                border-radius: 12px;
            }}
        """)
        self.text_lbl.setStyleSheet(f"color: {color};")
        self.text_lbl.setText(text_str)
        self.icon_lbl.setText(icon_str)
        self.icon_lbl.setStyleSheet(f"color: {color}; font-size: 10px;")
