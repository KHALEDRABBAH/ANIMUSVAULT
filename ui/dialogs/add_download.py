from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit, QPushButton, QCheckBox, QComboBox, QWidget, QStackedWidget, QLineEdit
from PySide6.QtCore import Qt, Signal
from ui.theme import ThemeTokens

class AddDownloadDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Extraction · ANIMUSVAULT")
        self.setMinimumSize(600, 450)
        self.setStyleSheet(f"background-color: {ThemeTokens.COLOR_SURFACE};")
        
        self.urls = []
        self.quality = "best"
        self.checksum = ""
        self.checksum_algo = "sha256"
        
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(16)
        
        # Header
        lbl_title = QLabel("New Extraction")
        lbl_title.setFont(ThemeTokens.title_font())
        lay.addWidget(lbl_title)
        
        # Text Area
        self.txt_urls = QTextEdit()
        self.txt_urls.setPlaceholderText("Paste targets here, one per line…")
        self.txt_urls.setFont(ThemeTokens.body_font())
        self.txt_urls.setStyleSheet(f"""
            QTextEdit {{
                background-color: {ThemeTokens.COLOR_BG};
                border: 1px solid {ThemeTokens.COLOR_BORDER};
                border-radius: 6px;
                padding: 8px;
            }}
        """)
        lay.addWidget(self.txt_urls)
        
        # Advanced Expandable Area (simplified for now)
        self.adv_btn = QPushButton("▸ Hidden Mode · Optional")
        self.adv_btn.setFlat(True)
        self.adv_btn.setFont(ThemeTokens.section_font())
        self.adv_btn.setStyleSheet(f"color: {ThemeTokens.COLOR_ACCENT}; text-align: left;")
        self.adv_btn.clicked.connect(self._toggle_advanced)
        lay.addWidget(self.adv_btn)
        
        self.adv_widget = QWidget()
        adv_lay = QVBoxLayout(self.adv_widget)
        adv_lay.setContentsMargins(0,0,0,0)
        
        # Checksum
        chk_lay = QHBoxLayout()
        chk_lbl = QLabel("Checksum:")
        chk_lbl.setFont(ThemeTokens.body_font())
        self.chk_algo = QComboBox()
        self.chk_algo.addItems(["sha256", "md5", "sha1"])
        self.chk_val = QLineEdit()
        self.chk_val.setPlaceholderText("Hash value...")
        chk_lay.addWidget(chk_lbl)
        chk_lay.addWidget(self.chk_algo)
        chk_lay.addWidget(self.chk_val)
        adv_lay.addLayout(chk_lay)
        
        self.adv_widget.hide()
        lay.addWidget(self.adv_widget)
        
        lay.addStretch()
        
        # Footer buttons
        btn_lay = QHBoxLayout()
        btn_lay.addStretch()
        
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.clicked.connect(self.reject)
        
        self.btn_start = QPushButton("Extract Now")
        self.btn_start.setStyleSheet(f"""
            QPushButton {{
                background-color: {ThemeTokens.COLOR_ACCENT};
                color: white;
                border-radius: 4px;
                padding: 6px 16px;
            }}
        """)
        self.btn_start.clicked.connect(self.accept)
        
        btn_lay.addWidget(self.btn_cancel)
        btn_lay.addWidget(self.btn_start)
        lay.addLayout(btn_lay)

    def _toggle_advanced(self):
        if self.adv_widget.isVisible():
            self.adv_widget.hide()
            self.adv_btn.setText("▸ Hidden Mode · Optional")
        else:
            self.adv_widget.show()
            self.adv_btn.setText("▾ Hidden Mode · Optional")

    def accept(self):
        text = self.txt_urls.toPlainText().strip()
        if text:
            self.urls = [u.strip() for u in text.split('\n') if u.strip()]
            self.checksum = self.chk_val.text().strip()
            self.checksum_algo = self.chk_algo.currentText()
            super().accept()
