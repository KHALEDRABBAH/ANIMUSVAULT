from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTextBrowser, 
    QListWidget, QSplitter, QPushButton, QWidget
)
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QPixmap
from pyside6_fluent_ui.style import set_fluent_property
from ui.app_brand import APP_NAME, APP_VERSION, PRIMARY_TAGLINE, SECONDARY_TAGLINE
from ui.utils import resource_path

class HelpCenterDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} · Help & Intel")
        self.setMinimumSize(800, 600)
        set_fluent_property(self, "fluentRole", "dialog")
        
        main_lay = QVBoxLayout(self)
        main_lay.setContentsMargins(18, 16, 18, 14)
        main_lay.setSpacing(10)
        
        brand_header = QWidget()
        brand_header_lay = QHBoxLayout(brand_header)
        brand_header_lay.setContentsMargins(0, 0, 0, 8)
        brand_mark = QLabel()
        brand_mark.setPixmap(QPixmap(resource_path("assets/branding/animusvault-emblem.png")).scaled(
            38, 38, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand_header_lay.addWidget(brand_mark)
        brand_copy = QVBoxLayout()
        header = QLabel("ANIMUSVAULT FIELD GUIDE")
        header.setObjectName("GuideTitle")
        tagline = QLabel(PRIMARY_TAGLINE)
        tagline.setObjectName("GuideTagline")
        brand_copy.addWidget(header)
        brand_copy.addWidget(tagline)
        brand_header_lay.addLayout(brand_copy)
        brand_header_lay.addStretch()
        main_lay.addWidget(brand_header)
        
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(5)
        
        self.toc = QListWidget()
        self.toc.setObjectName("HelpTopics")
        self.toc.setFixedWidth(200)
        
        self.content = QTextBrowser()
        self.content.setObjectName("HelpContent")
        self.content.setOpenExternalLinks(True)
        
        splitter.addWidget(self.toc)
        splitter.addWidget(self.content)
        main_lay.addWidget(splitter, 1)
        
        btn_lay = QHBoxLayout()
        btn_lay.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(lambda *_: self.accept())
        btn_lay.addWidget(close_btn)
        main_lay.addLayout(btn_lay)
        
        self._docs = {
            "Getting Started": "<h1>Start an extraction</h1><p>Choose <b>New Extraction</b>, paste one or more targets, review what ANIMUSVAULT detected, then add the items you want to your contracts.</p><p>Video, image, audio, playlist, document, archive, torrent, and direct file links are supported by the installed resolvers. Playlists open a video picker; selected videos go into a folder named after the playlist and keep their original position numbers.</p>",
            "Browser Integration": "<h1>Browser Bridge</h1><p>Load the shipped <b>browser_extension</b> folder from your browser's extensions page with Developer mode enabled. In the extension popup, paste the token from <b>Settings → Browser Bridge</b>, test the connection, and save.</p><p>Reload open YouTube tabs to show the <b>تحميل الفيديو</b> button. Clicking it starts a video contract in ANIMUSVAULT. Regular browser downloads are routed to the app while the bridge is connected; otherwise the browser continues its download.</p><p>For a SharePoint recording, choose <b>Open in Default Browser</b>, sign in, then open the extension on that recording page and click <b>Send current SharePoint session</b>. Or choose <b>Open Isolated Sign-In Window</b> to sign in in a separate window that returns its session directly to the app.</p><p>In Settings, enable <b>Detect copied download links</b> to show an in-app queue prompt when you copy a supported link. Downloads still start only when you start the queue.</p>",
            "Bandwidth Limits": "<h1>Bandwidth limits and performance</h1><p>Choose <b>Balanced</b> or <b>Maximum throughput</b> from the dashboard for a quick profile, or choose <b>Custom</b> to edit concurrency and connections per file. Maximum throughput uses up to 6 simultaneous tasks and 16 connections per file; Balanced uses 3 tasks and 4 connections. These are concurrency settings, not a promise of a particular speed.</p><p>The global cap is shared across active HTTP/yt-dlp transfers and aria2. Speed limits use KiB/s (1 KiB/s = 1024 bytes/s); 0 means unlimited. Servers can refuse parallel connections or range requests, in which case the HTTP engine falls back to a single stream.</p>",
            "Video Formats": "<h1>Choose a video format</h1><p>Paste a supported video link and select one of the formats yt-dlp reports for that source. The chooser shows resolution, frame rate, container, codecs, and estimated size when the source provides them. <b>Ask me every time</b> leaves the choice unselected until you pick one. A preferred quality in Settings only preselects a matching source format; it never upgrades a capped resolution.</p><p>Separate video and audio streams are offered only when FFmpeg is available. yt-dlp support for YouTube can also require the current yt-dlp JavaScript components and a supported JavaScript runtime. Check Diagnostics for installed media tools. Playlist downloads show the original item numbers and use a folder named after the playlist.</p>",
            "Troubleshooting": "<h1>Troubleshooting</h1><p>If an extraction fails, review its status and last error in Contract Intel. Reduce connection counts for servers that limit parallel requests. Diagnostics can copy a support bundle.</p>",
            "About ANIMUSVAULT": f"<h1>{APP_NAME}</h1><p><b>{PRIMARY_TAGLINE}</b></p><p>{SECONDARY_TAGLINE}</p><p>A universal desktop extraction workspace for media, documents, playlists, and direct files.</p><p>Version {APP_VERSION}</p>"
        }
        
        self.toc.addItems(list(self._docs.keys()))
        self.toc.currentTextChanged.connect(self._on_topic_changed)
        if self.toc.count() > 0:
            self.toc.setCurrentRow(0)
            
    def _on_topic_changed(self, topic):
        html = self._docs.get(topic, "")
        self.content.setHtml(html)
