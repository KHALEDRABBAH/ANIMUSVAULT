from PySide6.QtWidgets import QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QWidget, QSizePolicy
from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QIcon, QPixmap
from ui.theme import ThemeTokens
from ui.utils import resource_path
from ui.translations import LiveTranslator
from engine.downloader import DatabaseManager

_tr = LiveTranslator(lambda: DatabaseManager().get_setting('language', 'English'))

class Sidebar(QFrame):
    route_changed = Signal(str, str) # category, value

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setFixedWidth(250)
        self.setStyleSheet(f"background-color: {ThemeTokens.COLOR_SURFACE}; border-right: 1px solid {ThemeTokens.COLOR_BORDER};")
        
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(ThemeTokens.SPACING_MD, ThemeTokens.SPACING_LG, ThemeTokens.SPACING_MD, ThemeTokens.SPACING_LG)
        self.lay.setSpacing(ThemeTokens.SPACING_XS)
        
        self._build_brand()
        self.lay.addSpacing(ThemeTokens.SPACING_LG)
        
        self._btns = {}
        self._badges = {}
        
        self._build_section(_tr("HOME"), [
            ("overview", "home.svg", _tr("Overview")),
            ("downloading", "download.svg", _tr("Active Contracts")),
            ("completed", "check.svg", _tr("Completed")),
            ("paused", "pause.svg", _tr("Paused")),
            ("failed", "error.svg", _tr("Failed")),
        ], "status", is_primary=True)
        
        self.lay.addSpacing(ThemeTokens.SPACING_MD)
        
        self._build_section(_tr("LIBRARY"), [
            ("all_files", "folder.svg", _tr("All Files")),
            ("videos", "video.svg", _tr("Videos")),
            ("documents", "document.svg", _tr("Documents")),
            ("compressed", "archive.svg", _tr("Archives")),
            ("programs", "program.svg", _tr("Programs")),
            ("music", "music.svg", _tr("Music")),
            ("others", "other.svg", _tr("Others")),
        ], "category", is_primary=False)
        
        self.lay.addStretch()
        
        self._build_section(_tr("SYSTEM"), [
            ("diagnostics", "activity.svg", _tr("Diagnostics")),
            ("help", "help.svg", _tr("Help Center")),
        ], "tool", is_primary=True)

    def _build_brand(self):
        w = QWidget()
        l = QHBoxLayout(w)
        l.setContentsMargins(ThemeTokens.SPACING_XS, 0, ThemeTokens.SPACING_XS, 0)
        l.setSpacing(ThemeTokens.SPACING_SM)
        
        logo = QLabel()
        pix = QPixmap(resource_path("assets/branding/animusvault-emblem.png")).scaled(32, 32, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        logo.setPixmap(pix)
        
        title = QLabel(f"<span style='color:{ThemeTokens.COLOR_TEXT};'>ANIMUS</span><span style='color:{ThemeTokens.COLOR_ACCENT};'>VAULT</span>")
        title.setFont(ThemeTokens.body_semibold_font())
        title.setStyleSheet("line-height: 1;")
        
        l.addWidget(logo)
        l.addWidget(title)
        l.addStretch()
        self.lay.addWidget(w)

    def _build_section(self, title_text, items, route_type, is_primary):
        lbl = QLabel(title_text)
        lbl.setFont(ThemeTokens.caption_semibold_font())
        lbl.setStyleSheet(f"color: {ThemeTokens.COLOR_TEXT_SEC}; padding-left: {ThemeTokens.SPACING_SM}px;")
        self.lay.addWidget(lbl)
        self.lay.addSpacing(ThemeTokens.SPACING_XS)
        
        for key, icon, text in items:
            w = QWidget()
            w.setFixedHeight(36)
            l = QHBoxLayout(w)
            l.setContentsMargins(0,0,0,0)
            l.setSpacing(0)
            
            btn = QPushButton(f"  {text}")
            btn.setIcon(QIcon(resource_path(f"assets/icons/{icon}")))
            btn.setIconSize(QSize(16, 16))
            
            font = ThemeTokens.body_font() if is_primary else ThemeTokens.caption_font()
            btn.setFont(font)
            
            color = ThemeTokens.COLOR_TEXT if is_primary else ThemeTokens.COLOR_TEXT_SEC
            btn.setStyleSheet(f"""
                QPushButton {{
                    text-align: left;
                    padding: 0 12px;
                    border-radius: 6px;
                    background: transparent;
                    border: none;
                    color: {color};
                }}
                QPushButton:hover {{
                    background: {ThemeTokens.COLOR_BG};
                }}
                QPushButton:checked {{
                    background: {ThemeTokens.COLOR_BG};
                    font-weight: bold;
                    color: {ThemeTokens.COLOR_ACCENT};
                }}
            """)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key, t=route_type: self._on_route(t, k))
            
            badge = QLabel("")
            badge.setFont(ThemeTokens.caption_semibold_font())
            badge.setStyleSheet(f"color: {ThemeTokens.COLOR_TEXT_SEC}; padding-right: 12px;")
            badge.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            
            l.addWidget(btn, stretch=1)
            l.addWidget(badge)
            
            # Make clicking anywhere on the row trigger the button
            w.mousePressEvent = lambda e, b=btn: b.click() if e.button() == Qt.LeftButton else None
            
            self.lay.addWidget(w)
            self._btns[f"{route_type}:{key}"] = btn
            self._badges[f"{route_type}:{key}"] = badge

    def update_counts(self, counts_dict):
        """counts_dict should map 'route_type:key' to integer count"""
        for k, badge in self._badges.items():
            cnt = counts_dict.get(k, 0)
            if cnt > 0:
                badge.setText(str(cnt))
            else:
                badge.setText("")

    def _on_route(self, route_type, key):
        for k, b in self._btns.items():
            b.setChecked(k == f"{route_type}:{key}")
        self.route_changed.emit(route_type, key)
