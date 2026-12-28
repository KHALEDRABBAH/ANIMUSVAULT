from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QFrame, QGridLayout
from PySide6.QtCore import Qt
from ui.theme import ThemeTokens
from engine.utils import fmt_size, fmt_speed, fmt_eta

class DetailsDrawer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(400)
        self.setStyleSheet(f"""
            QWidget {{
                background-color: {ThemeTokens.COLOR_SURFACE};
                border-left: 1px solid {ThemeTokens.COLOR_BORDER};
            }}
        """)
        
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        
        # Header
        header = QFrame()
        header.setFixedHeight(60)
        header.setStyleSheet(f"border-bottom: 1px solid {ThemeTokens.COLOR_BORDER};")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(ThemeTokens.SPACING_MD, 0, ThemeTokens.SPACING_MD, 0)
        
        self.title = QLabel("Contract Intel")
        self.title.setFont(ThemeTokens.title_font())
        h_lay.addWidget(self.title)
        h_lay.addStretch()
        
        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(32, 32)
        self.close_btn.setStyleSheet("border: none; background: transparent; font-size: 16px;")
        self.close_btn.clicked.connect(self.hide)
        h_lay.addWidget(self.close_btn)
        lay.addWidget(header)
        
        # Scrollable Content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("border: none; background: transparent;")
        
        self.content = QWidget()
        self.content_lay = QVBoxLayout(self.content)
        self.content_lay.setContentsMargins(ThemeTokens.SPACING_MD, ThemeTokens.SPACING_MD, ThemeTokens.SPACING_MD, ThemeTokens.SPACING_MD)
        self.content_lay.setSpacing(ThemeTokens.SPACING_LG)
        self.content_lay.addStretch()
        
        scroll.setWidget(self.content)
        lay.addWidget(scroll, stretch=1)
        
        self.hide()

    def show_task(self, task):
        # Clear old content
        while self.content_lay.count() > 1:
            item = self.content_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
                
        # Build Overview
        self._add_section("Overview", [
            ("File", task.filename),
            ("Size", fmt_size(getattr(task, 'total_size', 0))),
            ("Extracted", fmt_size(getattr(task, 'downloaded', 0))),
            ("State", task.state.name if hasattr(task.state, "name") else str(task.state)),
        ])
        
        # Network
        self._add_section("Network", [
            ("Backend", task.engine),
            ("Connections", str(getattr(task, 'num_segments', 1))),
            ("Speed", fmt_speed(getattr(task, 'speed', 0))),
            ("ETA", fmt_eta(getattr(task, 'eta_seconds', 0))),
        ])
        
        # Integrity & Security
        self._add_section("Integrity", [
            ("Verification", getattr(task, 'integrity_status', 'Not Verified')),
            ("Hash Algorithm", getattr(task, 'checksum_algo', 'None')),
        ])
        
        # Storage
        self._add_section("Storage", [
            ("Destination", task.save_dir),
            ("Parts Path", getattr(task, '_part_path', 'N/A')),
        ])
        
        self.show()

    def _add_section(self, title_text, rows):
        w = QFrame()
        w.setStyleSheet(f"""
            QFrame {{
                background-color: {ThemeTokens.COLOR_BG};
                border-radius: 6px;
            }}
        """)
        l = QVBoxLayout(w)
        l.setContentsMargins(ThemeTokens.SPACING_MD, ThemeTokens.SPACING_MD, ThemeTokens.SPACING_MD, ThemeTokens.SPACING_MD)
        l.setSpacing(ThemeTokens.SPACING_SM)
        
        t = QLabel(title_text)
        t.setFont(ThemeTokens.section_font())
        l.addWidget(t)
        
        for k, v in rows:
            r = QHBoxLayout()
            kl = QLabel(k)
            kl.setFont(ThemeTokens.body_font())
            kl.setStyleSheet(f"color: {ThemeTokens.COLOR_TEXT_SEC};")
            vl = QLabel(str(v))
            vl.setFont(ThemeTokens.body_font())
            vl.setAlignment(Qt.AlignRight)
            vl.setWordWrap(True)
            r.addWidget(kl)
            r.addWidget(vl, stretch=1)
            l.addLayout(r)
            
        self.content_lay.insertWidget(self.content_lay.count() - 1, w)
