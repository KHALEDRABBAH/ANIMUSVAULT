from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QLineEdit
from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QIcon
from ui.theme import ThemeTokens
from ui.utils import resource_path
from ui.translations import LiveTranslator
from engine.downloader import DatabaseManager

_tr = LiveTranslator(lambda: DatabaseManager().get_setting('language', 'English'))

class TopBar(QFrame):
    new_download_requested = Signal()
    search_requested = Signal(str)
    settings_requested = Signal()
    start_all_requested = Signal()
    pause_all_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TopBar")
        self.setFixedHeight(64)
        self.setStyleSheet(f"background-color: {ThemeTokens.COLOR_SURFACE}; border-bottom: 1px solid {ThemeTokens.COLOR_BORDER};")
        
        lay = QHBoxLayout(self)
        lay.setContentsMargins(ThemeTokens.SPACING_LG, 0, ThemeTokens.SPACING_LG, 0)
        lay.setSpacing(ThemeTokens.SPACING_MD)
        
        # Primary Action
        self.btn_new = QPushButton("  " + _tr("New Extraction"))
        self.btn_new.setIcon(QIcon(resource_path("assets/icons/plus.svg")))
        self.btn_new.setIconSize(QSize(18, 18))
        self.btn_new.setFont(ThemeTokens.section_font())
        self.btn_new.setCursor(Qt.PointingHandCursor)
        self.btn_new.setStyleSheet(f"""
            QPushButton {{
                background-color: {ThemeTokens.COLOR_ACCENT};
                color: white;
                border: none;
                border-radius: 6px;
                padding: 0 {ThemeTokens.SPACING_LG}px;
            }}
            QPushButton:hover {{
                background-color: #981923;
            }}
        """)
        self.btn_new.setFixedHeight(36)
        self.btn_new.clicked.connect(self.new_download_requested.emit)
        lay.addWidget(self.btn_new)
        
        # Secondary Actions
        self.btn_start_all = self._build_icon_btn("▶", "Start All", self.start_all_requested)
        self.btn_pause_all = self._build_icon_btn("⏸", "Pause All", self.pause_all_requested)
        lay.addWidget(self.btn_start_all)
        lay.addWidget(self.btn_pause_all)
        
        lay.addStretch()
        
        # Search
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(_tr("Search targets or files... (Ctrl+F)"))
        self.search_box.setFixedWidth(280)
        self.search_box.setFixedHeight(36)
        self.search_box.setFont(ThemeTokens.body_font())
        self.search_box.setStyleSheet(f"""
            QLineEdit {{
                background-color: {ThemeTokens.COLOR_BG};
                border: 1px solid {ThemeTokens.COLOR_BORDER};
                border-radius: 6px;
                padding: 0 {ThemeTokens.SPACING_MD}px;
                color: {ThemeTokens.COLOR_TEXT};
            }}
            QLineEdit:focus {{
                border: 1px solid {ThemeTokens.COLOR_ACCENT};
                background-color: {ThemeTokens.COLOR_SURFACE};
            }}
        """)
        self.search_box.textChanged.connect(self.search_requested.emit)
        lay.addWidget(self.search_box)
        
        # Settings
        self.btn_settings = self._build_icon_btn("⚙", "Settings", self.settings_requested)
        lay.addWidget(self.btn_settings)

    def _build_icon_btn(self, text, tooltip, signal):
        btn = QPushButton(text)
        btn.setToolTip(tooltip)
        btn.setFont(ThemeTokens.title_font())
        btn.setFixedSize(36, 36)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 6px;
                color: {ThemeTokens.COLOR_TEXT_SEC};
            }}
            QPushButton:hover {{
                background: {ThemeTokens.COLOR_BG};
                color: {ThemeTokens.COLOR_TEXT};
            }}
        """)
        btn.clicked.connect(signal.emit)
        return btn
