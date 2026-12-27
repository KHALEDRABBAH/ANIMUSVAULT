"""
GUI layer  Premium dark-themed download manager with link resolver, browser downloads,
yt-dlp playlist support, and segmented download visualization.
"""
from __future__ import annotations
import csv, ctypes, hashlib, logging, os, re, shutil, subprocess, sys, threading, time
from typing import Optional
from PySide6.QtCore import Qt, QTimer, Slot, QSize, Signal
from PySide6.QtGui import QIcon, QPixmap
from translations import LiveTranslator
from downloader import DatabaseManager
from app_brand import APP_NAME, PRIMARY_TAGLINE, SECONDARY_TAGLINE
# H10: Live translator that reads current language from DB on each call
_tr = LiveTranslator(lambda: DatabaseManager().get_setting('language', 'English'))

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
    QLabel, QDialog, QPushButton, QFileDialog, QMenu, QAbstractItemView,
    QApplication, QComboBox, QStackedWidget, QFrame, QLineEdit, QMessageBox
)
from downloader import DownloadManager, TaskState
from extension_bridge import ExtensionBridge
from card_ui import DownloadCard
from help_center_ui import HelpCenterDialog
from diagnostics_ui import DiagnosticsDialog
from pyside6_fluent_ui.workbench import FluentWorkbenchWindow
from pyside6_fluent_ui.title_bar import TitleBarMode
from pyside6_fluent_ui.style import set_fluent_property
from ui_components import (InterceptDialog, AddUrlsDialog, DuplicateDialog,
                           SettingsDialog, DashboardCard, DiscoveryDialog,
                           PlaylistSelectionDialog, PlaylistQualityDialog,
                           DiskSpaceDialog, VideoFormatDialog)

def _url_basename(url: str) -> str:
    """Best-effort filename from a URL (universal input display)."""
    try:
        from urllib.parse import urlparse, unquote
        return unquote(os.path.basename(urlparse(url).path))
    except Exception:
        return ""


def _clipboard_fingerprint(text: str) -> tuple[int, bytes]:
    """Return a bounded deduplication key without retaining clipboard text."""
    text = text or ""
    sample = text[:256 * 1024]
    digest = hashlib.blake2s(sample.encode("utf-8", errors="replace"), digest_size=16).digest()
    return len(text), digest


logger = logging.getLogger(__name__)

def resource_path(relative_path):
    """Get absolute path to resource, works for dev and PyInstaller."""
    if getattr(sys, 'frozen', False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_path)

def enable_dark_titlebar(hwnd):
    """Force dark title bar on Windows 10/11."""
    try:
        DWMWA = 20
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA, ctypes.byref(ctypes.c_int(1)), ctypes.sizeof(ctypes.c_int))
    except Exception:
        pass

def get_file_category(filename):
    """Classify a file into a category based on extension."""
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if ext in ('mp4', 'mkv', 'avi', 'mov', 'webm', 'wmv', 'flv', 'ts'):
        return 'videos'
    if ext in ('mp3', 'wav', 'flac', 'm4a', 'aac', 'ogg', 'wma'):
        return 'music'
    if ext in ('pdf', 'doc', 'docx', 'txt', 'epub', 'pptx', 'xlsx', 'csv', 'rtf'):
        return 'documents'
    if ext in ('zip', 'rar', '7z', 'tar', 'gz', 'bz2', 'xz'):
        return 'compressed'
    if ext in ('exe', 'msi', 'bin', 'sh', 'dmg', 'deb', 'rpm', 'apk'):
        return 'programs'
    return 'others'

def get_auto_save_dir(filename, db=None):
    """Return the appropriate user directory for a file type.
    If db is provided, checks user-configured category directories first."""
    cat = get_file_category(filename)
    # Check user-configured custom directories first
    if db and db.get_setting("use_category_dirs", False):
        custom = db.get_setting(f"dir_{cat}", "")
        if custom and os.path.isdir(custom):
            return custom
    if db:
        default_dir = db.get_setting("download_dir") or db.get_setting("save_dir")
        if default_dir and os.path.isdir(default_dir):
            return default_dir
    home = os.path.expanduser('~')
    dirs = {
        'videos': os.path.join(home, 'Videos'),
        'music': os.path.join(home, 'Music'),
        'documents': os.path.join(home, 'Documents'),
        'compressed': os.path.join(home, 'Downloads', 'Compressed'),
        'programs': os.path.join(home, 'Downloads', 'Programs'),
        'others': os.path.join(home, 'Downloads', 'Others')
    }
    d = dirs.get(cat, os.path.join(home, 'Downloads'))
    os.makedirs(d, exist_ok=True)
    return d


from utils import fmt_size, fmt_speed
from integrity import redact_url, redact_text_urls

class MainWindow(FluentWorkbenchWindow):
    duplicate_query_requested = Signal(object)  # P0-F: marshals duplicate queries to the GUI thread
    discovery_query_requested = Signal(object)  # Section 5: page-content selection on the GUI thread
    playlist_selection_requested = Signal(object)
    playlist_quality_requested = Signal(object)
    video_selection_requested = Signal(object)
    space_query_requested = Signal(object)
    auth_query_requested = Signal(object)       # Section 9: sign-in prompts on the GUI thread
    status_update_requested = Signal(str)

    def __init__(self, manager: DownloadManager, theme_manager=None, scheduler=None):
        super().__init__(
            title=APP_NAME,
            title_bar_mode=TitleBarMode.FRAMELESS,
            theme_manager=theme_manager
        )
        self.mgr = manager
        self._scheduler = scheduler
        self._theme_manager = theme_manager
        self._active_filter = "overview"
        self._active_category = None
        self._shutdown_batch_armed = False
        self._shutdown_batch_failed = False
        self._shutdown_batch_completed = 0
        self._clipboard_monitor_connected = False
        self._clipboard_last_digest = None
        self._clipboard_entries = []
        self._sharepoint_session_lock = threading.Lock()
        self._sharepoint_session_waiters = {}
        
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(resource_path("assets/branding/animusvault.ico")))
        self.setMinimumSize(1100, 700)
        self.resize(1300, 800)

        # Replace the generic caption text with a compact, app-branded lockup.
        self.title_bar.set_title_visible(False)
        title_lockup = QWidget(self.title_bar)
        title_lockup.setObjectName("WindowBrandLockup")
        title_lockup_layout = QHBoxLayout(title_lockup)
        title_lockup_layout.setContentsMargins(12, 0, 10, 0)
        title_lockup_layout.setSpacing(7)
        title_mark = QLabel(title_lockup)
        title_mark.setObjectName("WindowBrandEmblem")
        title_mark.setPixmap(QPixmap(resource_path("assets/branding/animusvault-emblem.png")).scaled(
            22, 22, Qt.KeepAspectRatio, Qt.SmoothTransformation
        ))
        title_lockup_layout.addWidget(title_mark)
        title_copy = QVBoxLayout()
        title_copy.setContentsMargins(0, 0, 0, 0)
        title_copy.setSpacing(0)
        title_wordmark = QHBoxLayout()
        title_wordmark.setSpacing(0)
        animus_label = QLabel("ANIMUS", title_lockup)
        animus_label.setObjectName("WindowBrandPrimary")
        title_wordmark.addWidget(animus_label)
        vault_label = QLabel("VAULT", title_lockup)
        vault_label.setObjectName("WindowBrandVault")
        title_wordmark.addWidget(vault_label)
        title_copy.addLayout(title_wordmark)
        title_caption = QLabel("DOWNLOAD MANAGER", title_lockup)
        title_caption.setObjectName("WindowBrandTagline")
        title_copy.addWidget(title_caption)
        title_lockup_layout.addLayout(title_copy)
        self.title_bar.add_leading_widget(title_lockup)
        
        # Dark title bar (Windows)
        if sys.platform == 'win32':
            pass
        
        self._build_ui()
        self._connect()
        
        # Enable Drag & Drop
        self.setAcceptDrops(True)
        
        # Initialize already loaded tasks
        for tid in list(self.mgr.tasks.keys()):
            self._on_added(tid)
            
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(500)

        # Ensure auth_token exists
        auth_token = self.mgr.db.get_setting("auth_token")
        if not auth_token:
            import secrets
            auth_token = secrets.token_urlsafe(32)
            self.mgr.db.set_setting("auth_token", auth_token)

        # Start Browser Extension Bridge
        _ext_id = str(self.mgr.db.get_setting("chrome_extension_id", "") or "").strip()
        self._bridge = ExtensionBridge(
            auth_token=auth_token, parent=self,
            allowed_extension_ids=[_ext_id] if _ext_id else None)
        self._bridge.link_received.connect(self._on_extension_link)
        self._bridge.download_received.connect(self._on_extension_download)
        self._bridge.sharepoint_session_received.connect(
            self._on_extension_sharepoint_session
        )
        self._bridge.sharepoint_manifest_received.connect(
            self._on_extension_sharepoint_manifest
        )
        self._bridge.start()
        self.mgr.signals.queue_finished.connect(self._on_queue_finished)

        # Clipboard monitoring is opt-in. Capture only supported links and
        # offer them for the queue; copying a URL never starts a download.
        self._sync_clipboard_monitoring()

        # P0-F: duplicate decisions are asked in the GUI thread while workers block
        self.mgr.on_duplicate = self._on_duplicate_query
        self.mgr.on_space_check = self._request_space_decision
        self.duplicate_query_requested.connect(self._show_duplicate_dialog)

        # Section 5: discovery selection is asked in the GUI thread
        self.discovery_query_requested.connect(self._show_discovery_dialog)
        self.playlist_selection_requested.connect(self._show_playlist_selection_dialog)
        self.playlist_quality_requested.connect(self._show_playlist_quality_dialog)
        self.video_selection_requested.connect(self._show_video_selection_dialog)
        self.space_query_requested.connect(self._show_disk_space_dialog)

        # Section 9: authentication prompts are asked in the GUI thread
        self.auth_query_requested.connect(self._show_auth_dialog)

    def _show_auth_dialog(self, query):
        """Runs in the GUI thread via queued signal connection."""
        from ui_components import AuthPromptDialog
        dlg = AuthPromptDialog(
            query["domain"], query["has_session"], self,
            browser_only=query.get("browser_only", False),
        )
        if dlg.exec_() == QDialog.Accepted:
            query["choice"] = dlg.choice
            query["username"] = dlg.username
            query["password"] = dlg.password
            query["remember"] = dlg.remember
        query["event"].set()

    def _show_discovery_dialog(self, query):
        """Runs in the GUI thread via queued signal connection."""
        dlg = DiscoveryDialog(query["result"], self)
        if dlg.exec_() == QDialog.Accepted and dlg.selected:
            query["selected"] = dlg.selected
        query["event"].set()

    def _show_playlist_selection_dialog(self, query):
        """Show playlist entries and return the checked videos to the resolver worker."""
        dlg = PlaylistSelectionDialog(query["result"], self)
        if dlg.exec() == QDialog.Accepted:
            query["selected"] = dlg.selected
        query["event"].set()

    def _show_playlist_quality_dialog(self, query):
        dlg = PlaylistQualityDialog(
            query["items"], playlist_title=query.get("title", "Playlist"), parent=self
        )
        if dlg.exec() == QDialog.Accepted:
            query["selections"] = dlg.selections
        query["event"].set()

    def _show_disk_space_dialog(self, query):
        dlg = DiskSpaceDialog(
            query["filename"], query["size"], query["free"], query["save_dir"], self
        )
        if dlg.exec() == QDialog.Accepted:
            query["selection"] = dlg.selection
        query["event"].set()

    def _show_video_selection_dialog(self, query):
        """Show real source formats and return the user's explicit choice."""
        dlg = VideoFormatDialog(
            query["result"],
            default_quality=query.get("default_quality", "ask"),
            save_dir=query.get("save_dir", self.mgr.save_dir),
            parent=self,
        )
        if dlg.exec() == QDialog.Accepted:
            query["selection"] = dlg.selection
        query["event"].set()

    def _request_space_decision(self, filename, size_bytes, save_dir):
        """Ask the GUI only when a known size is larger than its target volume."""
        try:
            size_bytes = max(0, int(size_bytes or 0))
        except (TypeError, ValueError, OverflowError):
            size_bytes = 0
        if not size_bytes:
            return {"action": "download", "save_dir": save_dir, "allow_insufficient": False}

        probe_path = os.path.abspath(save_dir or self.mgr.save_dir)
        while not os.path.isdir(probe_path):
            parent = os.path.dirname(probe_path)
            if parent == probe_path:
                return {"action": "download", "save_dir": save_dir, "allow_insufficient": False}
            probe_path = parent
        try:
            free_bytes = shutil.disk_usage(probe_path).free
        except OSError:
            return {"action": "download", "save_dir": save_dir, "allow_insufficient": False}
        if size_bytes <= free_bytes:
            return {"action": "download", "save_dir": save_dir, "allow_insufficient": False}

        query = {
            "filename": str(filename or _tr("Download")),
            "size": size_bytes,
            "free": free_bytes,
            "save_dir": save_dir,
            "event": threading.Event(),
            "selection": {"action": "cancel", "save_dir": save_dir,
                          "allow_insufficient": False},
        }
        self.space_query_requested.emit(query)
        if not query["event"].wait(600):
            return {"action": "cancel", "save_dir": save_dir, "allow_insufficient": False}
        return query["selection"]

    def _on_duplicate_query(self, filepath, size, task):
        """Runs in a download worker thread: ask the user and block until answered."""
        query = {
            "filepath": filepath, "size": size,
            "event": threading.Event(), "decision": "rename", "custom_name": None,
        }
        self.duplicate_query_requested.emit(query)
        if not query["event"].wait(300):
            return "rename"
        return query["decision"], query["custom_name"]

    def _show_duplicate_dialog(self, query):
        """Runs in the GUI thread via queued signal connection."""
        dlg = DuplicateDialog(query["filepath"], query["size"], self)
        dlg.exec_()
        query["decision"] = dlg.decision
        query["custom_name"] = dlg.custom_name
        query["event"].set()


    def _open_help(self):
        HelpCenterDialog(self).exec_()

    def _open_diagnostics(self):
        DiagnosticsDialog(self.mgr, self).exec_()
    def _build_ui(self):
        # Sidebar: a quiet, compact navigation rail with a clear brand mark.
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        set_fluent_property(sidebar, "fluentRole", "sidebar")
        sidebar.setFixedWidth(248)
        side_lay = QVBoxLayout(sidebar)
        side_lay.setContentsMargins(14, 12, 14, 14)
        side_lay.setSpacing(2)

        brand_w = QWidget()
        brand_w.setObjectName("BrandBlock")
        brand_l = QHBoxLayout(brand_w)
        brand_l.setContentsMargins(2, 3, 2, 10)
        brand_l.setSpacing(10)
        logo_lbl = QLabel()
        logo_lbl.setPixmap(QPixmap(resource_path("assets/branding/animusvault-emblem.png")).scaled(
            42, 42, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo_lbl.setFixedSize(42, 42)
        brand_copy = QVBoxLayout()
        brand_copy.setContentsMargins(0, 0, 0, 0)
        brand_copy.setSpacing(3)
        wordmark = QWidget()
        wordmark_l = QHBoxLayout(wordmark)
        wordmark_l.setContentsMargins(0, 0, 0, 0)
        wordmark_l.setSpacing(0)
        wordmark_a = QLabel("ANIMUS")
        wordmark_a.setObjectName("BrandWordmark")
        wordmark_b = QLabel("VAULT")
        wordmark_b.setObjectName("BrandWordmark")
        wordmark_b.setStyleSheet("color: #E55A63;")
        wordmark_l.addWidget(wordmark_a)
        wordmark_l.addWidget(wordmark_b)
        brand_tagline = QLabel("EXTRACT ANYTHING")
        brand_tagline.setObjectName("BrandTagline")
        brand_tagline.setToolTip(PRIMARY_TAGLINE)
        brand_tagline.setWordWrap(True)
        brand_copy.addWidget(wordmark)
        brand_copy.addWidget(brand_tagline)
        brand_l.addWidget(logo_lbl)
        brand_l.addLayout(brand_copy, 1)
        side_lay.addWidget(brand_w)

        def add_section_label(text):
            label = QLabel(text)
            label.setObjectName("SidebarSection")
            side_lay.addWidget(label)

        add_section_label("WORKSPACE")
        self._side_btns = {}

        def make_side_btn(key, icon_file, text):
            button = QPushButton(f"  {text}")
            button.setIcon(QIcon(resource_path(f"icons/{icon_file}")))
            button.setIconSize(QSize(18, 18))
            button.setObjectName("NavButton")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _, k=key: self._set_filter_and_search("status", k))
            self._side_btns[key] = button
            return button

        for key, icon, text in [
            ("overview", "home.svg", "Overview"),
            ("all", "folder.svg", "Contracts"),
            ("downloading", "download.svg", "Active Contracts"),
            ("later", "later.svg", "Later"),
            ("completed", "check.svg", "Completed"),
            ("paused", "pause.svg", "Paused"),
            ("failed", "error.svg", "Failed"),
        ]:
            side_lay.addWidget(make_side_btn(key, icon, text))
        self._side_btns["overview"].setObjectName("NavButtonActive")
        side_lay.addSpacing(8)

        add_section_label("FILE TYPES")
        self._cat_counts = {}
        self._cat_btns = {}
        for key, icon, text in [
            ("all_files", "folder.svg", "All Files"),
            ("videos", "video.svg", "Videos"),
            ("documents", "document.svg", "Documents"),
            ("compressed", "archive.svg", "Compressed"),
            ("programs", "program.svg", "Programs"),
            ("music", "music.svg", "Music"),
            ("others", "other.svg", "Others"),
        ]:
            button = QPushButton(f"  {text}")
            button.setIcon(QIcon(resource_path(f"icons/{icon}")))
            button.setIconSize(QSize(17, 17))
            button.setObjectName("CategoryButton")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _, k=key: self._set_filter_and_search("category", k))
            self._cat_counts[key] = 0
            self._cat_btns[key] = button
            side_lay.addWidget(button)

        side_lay.addSpacing(7)
        btn_help = QPushButton("  Help and Intel")
        btn_help.setIcon(QIcon(resource_path("icons/info.svg")))
        btn_help.setIconSize(QSize(17, 17))
        btn_help.setObjectName("NavButton")
        btn_help.clicked.connect(lambda *_: self._open_help())
        side_lay.addWidget(btn_help)
        btn_diag = QPushButton("  Diagnostics")
        btn_diag.setIcon(QIcon(resource_path("icons/settings.svg")))
        btn_diag.setIconSize(QSize(17, 17))
        btn_diag.setObjectName("NavButton")
        btn_diag.clicked.connect(lambda *_: self._open_diagnostics())
        side_lay.addWidget(btn_diag)

        side_lay.addStretch(1)
        banner = QFrame()
        banner.setObjectName("SidebarFooter")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(12, 6, 12, 6)
        bl.setSpacing(0)
        footer_title = QLabel(SECONDARY_TAGLINE)
        footer_title.setObjectName("SidebarFooterTitle")
        bl.addWidget(footer_title)
        side_lay.addWidget(banner)

        # Main dashboard: brand statement, transfer commands, clear metrics,
        # a compact live chart, then the download list.
        right_w = QWidget()
        right_w.setObjectName("MainContent")
        set_fluent_property(right_w, "fluentRole", "panel")
        right_lay = QVBoxLayout(right_w)
        right_lay.setContentsMargins(18, 12, 18, 10)
        right_lay.setSpacing(8)

        hero = QFrame()
        hero.setObjectName("DashboardHero")
        hero_lay = QVBoxLayout(hero)
        hero_lay.setContentsMargins(16, 10, 14, 10)
        hero_lay.setSpacing(8)

        header_top = QHBoxLayout()
        header_top.setContentsMargins(0, 0, 0, 0)
        header_top.setSpacing(10)
        hero_copy = QVBoxLayout()
        hero_copy.setContentsMargins(0, 0, 0, 0)
        hero_copy.setSpacing(1)
        eyebrow = QLabel("ANIMUSVAULT  ·  UNIVERSAL TRANSFER CONTROL")
        eyebrow.setObjectName("ScreenEyebrow")
        title = QLabel("The Vault")
        title.setObjectName("ScreenTitle")
        hero_copy.addWidget(eyebrow)
        hero_copy.addWidget(title)
        header_top.addLayout(hero_copy, 1)

        system_pill = QLabel("●  READY")
        system_pill.setObjectName("SystemPill")
        header_top.addWidget(system_pill, 0, Qt.AlignVCenter)
        btn_settings = QPushButton("Settings")
        btn_settings.setObjectName("CommandButton")
        btn_settings.setCursor(Qt.PointingHandCursor)
        btn_settings.clicked.connect(lambda *_: self._on_settings())
        header_top.addWidget(btn_settings, 0, Qt.AlignVCenter)
        hero_add = QPushButton("Batch Add")
        hero_add.setObjectName("NewExtractionButton")
        hero_add.setIcon(QIcon(resource_path("icons/plus.svg")))
        hero_add.setIconSize(QSize(15, 15))
        hero_add.setToolTip("Open multi-URL extraction dialog")
        hero_add.setCursor(Qt.PointingHandCursor)
        hero_add.clicked.connect(lambda *_: self._on_add())
        header_top.addWidget(hero_add, 0, Qt.AlignVCenter)
        hero_lay.addLayout(header_top)

        # Inline Quick-Add URL bar: paste any link and hit Enter to download instantly.
        quick_bar = QFrame()
        quick_bar.setObjectName("QuickAddBar")
        quick_lay = QHBoxLayout(quick_bar)
        quick_lay.setContentsMargins(6, 4, 5, 4)
        quick_lay.setSpacing(6)
        self._quick_url_input = QLineEdit()
        self._quick_url_input.setObjectName("QuickAddInput")
        self._quick_url_input.setPlaceholderText(
            "Paste any link — YouTube, Drive, Facebook, Instagram, SharePoint, magnet, or direct URL — and press Enter"
        )
        self._quick_url_input.setClearButtonEnabled(True)
        self._quick_url_input.returnPressed.connect(self._on_quick_add_url)
        quick_lay.addWidget(self._quick_url_input, 1)
        quick_paste = QPushButton("Paste")
        quick_paste.setObjectName("QuickPasteButton")
        quick_paste.setCursor(Qt.PointingHandCursor)
        quick_paste.clicked.connect(self._on_quick_paste)
        quick_lay.addWidget(quick_paste)
        quick_go = QPushButton("Extract")
        quick_go.setObjectName("QuickAddButton")
        quick_go.setCursor(Qt.PointingHandCursor)
        quick_go.clicked.connect(self._on_quick_add_url)
        quick_lay.addWidget(quick_go)
        hero_lay.addWidget(quick_bar)
        right_lay.addWidget(hero)

        self._clipboard_banner = QFrame()
        self._clipboard_banner.setObjectName("ClipboardBanner")
        clipboard_lay = QHBoxLayout(self._clipboard_banner)
        clipboard_lay.setContentsMargins(14, 8, 10, 8)
        clipboard_lay.setSpacing(10)
        self._clipboard_banner_label = QLabel()
        self._clipboard_banner_label.setObjectName("ClipboardNotice")
        self._clipboard_banner_label.setWordWrap(True)
        clipboard_lay.addWidget(self._clipboard_banner_label, 1)
        clipboard_add = QPushButton(_tr("Add to queue"))
        clipboard_add.setObjectName("CommandStart")
        clipboard_add.setCursor(Qt.PointingHandCursor)
        clipboard_add.clicked.connect(self._add_clipboard_links)
        clipboard_dismiss = QPushButton(_tr("Dismiss"))
        clipboard_dismiss.setObjectName("CommandButton")
        clipboard_dismiss.setCursor(Qt.PointingHandCursor)
        clipboard_dismiss.clicked.connect(self._dismiss_clipboard_links)
        clipboard_lay.addWidget(clipboard_add)
        clipboard_lay.addWidget(clipboard_dismiss)
        self._clipboard_banner.hide()
        right_lay.addWidget(self._clipboard_banner)

        command_row = QHBoxLayout()
        command_row.setContentsMargins(1, 0, 1, 0)
        command_row.setSpacing(7)
        overview_label = QLabel("TRANSFER OVERVIEW")
        overview_label.setObjectName("SectionEyebrow")
        command_row.addWidget(overview_label)
        command_row.addStretch(1)

        self._quick_performance = QComboBox()
        self._quick_performance.setObjectName("PerformanceQuickSelect")
        for label, value in (("Balanced", "balanced"),
                             ("Maximum throughput", "maximum"),
                             ("Custom…", "custom")):
            self._quick_performance.addItem(_tr(label), value)
        saved_profile = str(self.mgr.db.get_setting("performance_mode", "custom"))
        profile_index = self._quick_performance.findData(saved_profile)
        self._quick_performance.setCurrentIndex(profile_index if profile_index >= 0 else 2)
        self._quick_performance.setFixedWidth(170)
        self._quick_performance.setToolTip(_tr(
            "Quickly choose a network profile. Custom opens the detailed performance settings."
        ))
        self._quick_performance.currentIndexChanged.connect(self._on_quick_performance_changed)
        command_row.addWidget(self._quick_performance)

        def command_button(label, style_name, callback):
            button = QPushButton(label)
            button.setObjectName(style_name)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda *_: callback())
            command_row.addWidget(button)
            return button

        command_button("Start all", "CommandStart", lambda: (self.mgr.resume_all(), self.mgr.start_all(resume_paused_queue=True)))
        command_button("Pause all", "CommandPause", self.mgr.pause_all)
        command_button("Stop", "CommandStop", self.mgr.stop_all)
        command_button("Clear completed", "CommandButton", self._delete_completed)
        self._download_later_button = command_button(
            "Download later items", "CommandStart", self._download_later_items
        )
        self._download_later_button.hide()
        right_lay.addLayout(command_row)

        dash_layout = QHBoxLayout()
        dash_layout.setSpacing(10)
        self.card_active = DashboardCard(_tr("Active transfers"), "0", "01", "#302024")
        self.card_speed = DashboardCard(_tr("Current speed"), "0 B/s", "02", "#272219")
        self.card_queued = DashboardCard(_tr("Queued"), "0", "03", "#28252E")
        self.card_completed = DashboardCard(_tr("Completed"), "0", "04", "#1C2A23")
        self.card_failed = DashboardCard(_tr("Failed"), "0", "05", "#302024")
        self.card_total = DashboardCard(_tr("Total transferred"), "—", "06", "#252327")
        self._dashboard_cards = (
            self.card_active, self.card_speed, self.card_queued,
            self.card_completed, self.card_failed, self.card_total,
        )
        for card in self._dashboard_cards:
            dash_layout.addWidget(card, 1)
        right_lay.addLayout(dash_layout)

        from ui.components.speed_graph import SpeedGraph
        self.speed_graph = SpeedGraph()
        self.speed_graph.set_history(self.mgr.db.get_setting("speed_graph_history", []))
        self._speed_history_saved_at = 0.0
        right_lay.addWidget(self.speed_graph)

        table_row = QHBoxLayout()
        table_row.setContentsMargins(0, 2, 0, 0)
        table_row.setSpacing(10)
        section_copy = QVBoxLayout()
        section_copy.setSpacing(1)
        downloads_title = QLabel(_tr("Recent downloads"))
        downloads_title.setObjectName("DownloadsTitle")
        self._downloads_count = QLabel("0 items in your vault")
        self._downloads_count.setObjectName("DownloadsCount")
        self._storage_info = QLabel()
        self._storage_info.setObjectName("StorageInfo")
        section_copy.addWidget(downloads_title)
        section_copy.addWidget(self._downloads_count)
        section_copy.addWidget(self._storage_info)
        table_row.addLayout(section_copy)
        table_row.addStretch(1)

        self._date_filter = QComboBox()
        self._date_filter.setObjectName("DateFilter")
        self._date_filter.addItems(["All Time", "Today", "Yesterday", "This Week", "This Month"])
        self._date_filter.currentTextChanged.connect(lambda: self._on_search())
        self._date_filter.setFixedWidth(122)
        table_row.addWidget(self._date_filter)
        self._search_box = QLineEdit()
        self._search_box.setObjectName("SearchBox")
        self._search_box.setPlaceholderText("Search targets or files  ·  Ctrl+F")
        self._search_box.setClearButtonEnabled(True)
        self._search_box.textChanged.connect(self._on_search)
        self._search_box.setFixedWidth(246)
        table_row.addWidget(self._search_box)
        right_lay.addLayout(table_row)

        self.stack = QStackedWidget()
        self._list = QListWidget()
        self._list.setObjectName("DownloadList")
        self._list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._list.setResizeMode(QListWidget.Adjust)
        self._list.setUniformItemSizes(False)
        self._list.setSpacing(5)
        self._list.setContextMenuPolicy(Qt.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._ctx_menu)
        self._cards = {}
        self.stack.addWidget(self._list)

        empty_page = QWidget()
        empty_page.setObjectName("EmptyState")
        empty_lay = QVBoxLayout(empty_page)
        empty_lay.setContentsMargins(22, 18, 22, 18)
        empty_lay.setAlignment(Qt.AlignCenter)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(QPixmap(resource_path("assets/branding/animusvault-emblem.png")).scaled(
            54, 54, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        icon_lbl.setAlignment(Qt.AlignCenter)
        title_lbl = QLabel("Your vault is ready.")
        self._empty_state_title = title_lbl
        title_lbl.setObjectName("EmptyStateTitle")
        title_lbl.setAlignment(Qt.AlignCenter)
        txt_lbl = QLabel("Add a link or file to begin your first extraction.")
        self._empty_state_text = txt_lbl
        txt_lbl.setObjectName("EmptyStateText")
        txt_lbl.setAlignment(Qt.AlignCenter)
        empty_add = QPushButton("Add your first target")
        empty_add.setObjectName("NewExtractionButton")
        empty_add.setIcon(QIcon(resource_path("icons/plus.svg")))
        empty_add.setIconSize(QSize(16, 16))
        empty_add.setCursor(Qt.PointingHandCursor)
        empty_add.clicked.connect(lambda *_: self._on_add())
        empty_lay.setSpacing(8)
        empty_lay.addWidget(icon_lbl)
        empty_lay.addWidget(title_lbl)
        empty_lay.addWidget(txt_lbl)
        empty_lay.addSpacing(4)
        empty_lay.addWidget(empty_add, 0, Qt.AlignHCenter)
        self.stack.addWidget(empty_page)
        self.stack.setCurrentIndex(1)
        right_lay.addWidget(self.stack, 1)

        self.add_view(
            view_id="downloads",
            label="Contracts",
            icon=QIcon(),
            content=right_w,
            sidebar=sidebar
        )
        self.activity_bar.hide()

        # Use FluentWorkbenchWindow status_bar instead
        from pyside6_fluent_ui.status_bar import StatusAlignment
        ready_entry = self.status_bar.add_entry(
            "status", "VAULT READY", alignment=StatusAlignment.LEFT, priority=100,
            icon=QIcon(resource_path("icons/status-ready.svg")), severity="success",
        )
        ready_entry.setObjectName("StatusReady")
        activity_entry = self.status_bar.add_entry(
            "activity", "0 ACTIVE  ·  0 QUEUED",
            alignment=StatusAlignment.RIGHT, priority=2,
            icon=QIcon(resource_path("icons/activity.svg")),
        )
        activity_entry.setObjectName("StatusActivity")
        speed_entry = self.status_bar.add_entry(
            "transfer_speed", "0 B/s",
            alignment=StatusAlignment.RIGHT, priority=10,
            icon=QIcon(resource_path("icons/speed.svg")),
        )
        speed_entry.setObjectName("StatusTransferSpeed")

    @Slot(str, dict)
    def _on_extension_link(self, url: str, headers: dict):
        logger.info("[GUI] Received link from browser extension: %s", redact_url(url))
        # Section 3/4: route through the universal input normalizer so
        # magnets, torrents, metalinks and page URLs all take the right path
        from discovery.input import normalize_input, InputKind
        entries = normalize_input(url)
        if not entries:
            logger.warning("[GUI] Extension sent unparseable input; ignoring")
            return
        entry = entries[0]
        if len(entries) == 1 and entry.kind == InputKind.MEDIA_URL:
            # A browser download action uses the same quality chooser as pasted
            # media links and keeps the page's authorized session headers.
            self._resolve_and_add(entries, "best", extra_headers=headers, start_immediately=True)
            return

        from sharepoint import parse_stream_url
        if len(entries) == 1 and parse_stream_url(url) is not None:
            self._resolve_and_add(
                entries, "best", extra_headers=headers, start_immediately=True
            )
            return

        # multi-entry input (e.g. a Metalink that expands to many files), cloud
        # storage / file-host pages (Drive, Dropbox, OneDrive, etc.), or
        # anything needing resolution/discovery goes through the normal flow
        # while keeping the browser's authorized session headers.
        from discovery.input import _is_cloud_or_file_host_url
        if len(entries) > 1 or _is_cloud_or_file_host_url(url) or entry.kind in (
            InputKind.MAGNET, InputKind.TORRENT_FILE,
            InputKind.METALINK_FILE, InputKind.WEBPAGE_URL,
            InputKind.PLAYLIST_URL, InputKind.MEDIA_URL,
        ):
            self._resolve_and_add(entries, "best", extra_headers=headers, start_immediately=True)
            self.status_bar.update_entry("status", text=
                                         f"Extension: {entry.kind.replace('_', ' ')} received")
            return

        # direct download: show intercept dialog as before
        default_dir = (
            self.mgr.db.get_setting("download_dir")
            or self.mgr.db.get_setting("save_dir")
            or os.path.expanduser("~/Downloads")
        )
        dlg = InterceptDialog(url, headers, default_dir, parent=self)
        if dlg.exec() == QDialog.Accepted:
            save_path = dlg.save_dir
            if dlg.action == "NOW":
                task_id = self.mgr.add_task(url=url, extra_headers=headers, save_dir=save_path)
                self.mgr.start_task(task_id)
            elif dlg.action == "LATER":
                self._queue_task(url=url, extra_headers=headers, save_dir=save_path)

    @Slot(str, dict, dict)
    def _on_extension_download(self, url: str, headers: dict, metadata: dict):
        """Start a Chrome-initiated file download as an ANIMUSVAULT contract."""
        import mimetypes
        from urllib.parse import unquote, urlsplit

        # Chrome can report the SharePoint Stream viewer page itself as the
        # download URL. Treating that HTML page as a file makes the generic
        # downloader launch BrowserExtractor and eventually fail after 90s.
        # Resolve it through the authenticated SharePoint file endpoint instead.
        from sharepoint import parse_stream_url
        if parse_stream_url(url) is not None:
            self._resolve_and_add(
                [url], "best", extra_headers=headers, start_immediately=True
            )
            self.status_bar.update_entry(
                "status", text="SharePoint recording sent to the direct download flow."
            )
            return

        filename = str(metadata.get("filename", "") or "").replace("\\", "/").split("/")[-1].strip()
        if not filename:
            filename = os.path.basename(unquote(urlsplit(url).path)) or "download"
        mime_type = str(metadata.get("mime_type", "") or "").split(";", 1)[0].strip().lower()
        if "." not in filename and mime_type:
            extension = mimetypes.guess_extension(mime_type, strict=False)
            if extension:
                filename += extension

        save_dir = get_auto_save_dir(filename, self.mgr.db)
        total_size = max(0, int(metadata.get("total_size") or 0))
        space = self._request_space_decision(filename, total_size, save_dir)
        if space["action"] == "cancel":
            self.status_bar.update_entry("status", text="Browser download was not added.")
            return
        task_id = self._queue_task(
            url=url,
            filename=filename,
            total_size=total_size,
            extra_headers=headers,
            save_dir=space["save_dir"],
            original_url=url,
            deferred=space["action"] == "later",
            allow_insufficient_space=space["allow_insufficient"],
        )
        if space["action"] == "download":
            self.mgr.start_task(task_id)
            message = f"Browser download started: {filename}"
        else:
            message = f"Browser download saved for later: {filename}"
        self.status_bar.update_entry("status", text=message)

    @Slot(str, dict, dict)
    def _on_extension_sharepoint_manifest(self, manifest_url: str, headers: dict, metadata: dict):
        """Queue a view-only SharePoint / Stream DASH videomanifest via yt-dlp + FFmpeg."""
        from downloader import _sanitize_filename, _validate_url
        if not _validate_url(manifest_url):
            self.status_bar.update_entry("status", text="Blocked invalid SharePoint stream URL.")
            return
        raw_name = str(metadata.get("filename", "") or "").strip()
        if raw_name.endswith(" - SharePoint") or raw_name.endswith(" - OneDrive"):
            raw_name = raw_name.rsplit(" - ", 1)[0].strip()
        safe_name = _sanitize_filename(raw_name or "SharePoint Video")
        base_name, ext = os.path.splitext(safe_name)
        if not base_name:
            base_name = "SharePoint Video"
        if ext.lower() not in (".mp4", ".mkv", ".webm", ".mov"):
            safe_name = f"{base_name}.mp4"
        try:
            total_size = max(0, int(metadata.get("total_size", 0) or 0))
        except (TypeError, ValueError):
            total_size = 0
        save_dir = get_auto_save_dir(safe_name, self.mgr.db)
        task_id = self._queue_task(
            manifest_url,
            filename=safe_name,
            total_size=total_size,
            engine="yt-dlp",
            ytdlp_quality="best",
            ytdlp_output_template=f"{base_name}.%(ext)s",
            save_dir=save_dir,
            original_url=headers.get("Referer") or manifest_url,
            extra_headers=headers,
        )
        self.mgr.start_task(task_id)
        self.status_bar.update_entry(
            "status", text=f"SharePoint view-only video queued: {safe_name}"
        )

    @Slot(str, dict)
    def _on_extension_sharepoint_session(self, url: str, headers: dict):
        """Deliver an explicitly shared, tenant-scoped browser session to a waiter."""
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        cookie = next((value for key, value in headers.items()
                       if isinstance(key, str) and key.lower() == "cookie"
                       and isinstance(value, str)), "")
        from sharepoint import _is_sharepoint_host
        if not _is_sharepoint_host(host) or not cookie or len(cookie) > 16_384:
            return

        safe_headers = {key: value for key, value in headers.items()
                        if isinstance(key, str) and isinstance(value, str)
                        and key.lower() in {"cookie", "user-agent"}}
        with self._sharepoint_session_lock:
            waiters = self._sharepoint_session_waiters.get(host, [])
            waiter = next((item for item in waiters
                           if not item["event"].is_set()), None)
            if waiter is None:
                self.status_bar.update_entry(
                    "status", text="SharePoint session received. Add the recording link again to use it."
                )
                return
            waiter["headers"] = safe_headers
            waiter["event"].set()
        self.status_bar.update_entry(
            "status", text="SharePoint session received. Checking recording access…"
        )

    def closeEvent(self, event):
        self._bridge.stop()
        self._bridge.wait(2000)
        self._persist_speed_history()
        self.mgr.stop_all(wait=True, timeout=3.0)
        super().closeEvent(event)

    def keyPressEvent(self, event):
        """Handle global keyboard shortcuts."""
        from PySide6.QtCore import Qt
        if event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_F:
            self._search_box.setFocus()
            self._search_box.selectAll()
        elif event.key() == Qt.Key_Delete:
            selected_items = self._list.selectedItems()
            if selected_items:
                tids_to_remove = []
                for tid, info in self._cards.items():
                    if info["item"] in selected_items:
                        tids_to_remove.append(tid)
                if tids_to_remove:
                    self._remove_tasks(tids_to_remove)
        else:
            super().keyPressEvent(event)

    def dragEnterEvent(self, event):
        """Accept drag events that contain URLs or text."""
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):
        """Handle dropped URLs/files/text — normalized through the universal
        input system (section 4) so pasted blobs, magnets and metalinks all work."""
        from discovery.input import normalize_input, extract_urls
        raw = ""
        if event.mimeData().hasUrls():
            for qurl in event.mimeData().urls():
                raw += qurl.toString() + "\n"
        elif event.mimeData().hasText():
            raw = event.mimeData().text()
        if not raw.strip():
            return
        entries = normalize_input(raw)
        if not entries:
            self.status_bar.update_entry("status", text= _tr("No URLs found"))
            return
        self._resolve_and_add(entries, "best")
        kinds = {}
        for e in entries:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
        summary = ", ".join(f"{n}× {k.replace('_', ' ')}" for k, n in kinds.items())
        self.status_bar.update_entry("status", text= f"Dropped: {summary}")

    def _rotate_bridge_token(self) -> str:
        """Generate, persist and live-apply a new bridge token."""
        import secrets
        new_token = secrets.token_urlsafe(32)
        self.mgr.db.set_setting("auth_token", new_token)
        self._bridge.rotate_token(new_token)
        return new_token

    def _on_settings(self):
        d = SettingsDialog(
            self.mgr, self, scheduler=self._scheduler,
            theme_manager=self._theme_manager,
            on_token_rotated=self._rotate_bridge_token,
        )
        d.exec_()
        self._sync_clipboard_monitoring()
        profile = str(self.mgr.db.get_setting("performance_mode", "custom"))
        index = self._quick_performance.findData(profile)
        self._quick_performance.blockSignals(True)
        self._quick_performance.setCurrentIndex(index if index >= 0 else 2)
        self._quick_performance.blockSignals(False)

    def _on_quick_performance_changed(self, *_args):
        profile = self._quick_performance.currentData()
        if profile == "custom":
            self._on_settings()
            return
        parallel, max_parallel, segments = (
            (True, 6, 16) if profile == "maximum" else (True, 3, 4)
        )
        max_parallel_per_host = 6 if profile == "maximum" else 3
        self.mgr.parallel = parallel
        self.mgr.max_parallel = max_parallel
        self.mgr.max_parallel_per_host = max_parallel_per_host
        self.mgr.num_segments = segments
        self.mgr.segmented_enabled = True
        self.mgr.db.set_setting("parallel", parallel)
        self.mgr.db.set_setting("max_parallel", max_parallel)
        self.mgr.db.set_setting("max_parallel_per_host", max_parallel_per_host)
        self.mgr.db.set_setting("num_segments", segments)
        self.mgr.db.set_setting("segmented_enabled", True)
        self.mgr.db.set_setting("performance_mode", profile)
        self.status_bar.update_entry(
            "status",
            text=_tr("Maximum throughput selected. New downloads will use up to 6 tasks and 16 connections per file.")
            if profile == "maximum" else
            _tr("Balanced selected. New downloads will use up to 3 tasks and 4 connections per file."),
        )

    def _sync_clipboard_monitoring(self):
        """Apply the user's clipboard-link monitoring preference immediately."""
        enabled = bool(self.mgr.db.get_setting("watch_clipboard_links", False))
        clipboard = QApplication.clipboard()
        if enabled and not self._clipboard_monitor_connected:
            # Do not offer a link that was already on the clipboard when the
            # feature was enabled or when the application started.
            self._clipboard_last_digest = _clipboard_fingerprint(clipboard.text())
            clipboard.dataChanged.connect(self._on_clipboard_changed)
            self._clipboard_monitor_connected = True
        elif not enabled and self._clipboard_monitor_connected:
            try:
                clipboard.dataChanged.disconnect(self._on_clipboard_changed)
            except (RuntimeError, TypeError):
                pass
            self._clipboard_monitor_connected = False
            self._dismiss_clipboard_links()

    @Slot()
    def _on_clipboard_changed(self):
        """Inspect copied text transiently and retain only supported URL entries."""
        text = QApplication.clipboard().text()
        digest = _clipboard_fingerprint(text)
        if digest == self._clipboard_last_digest:
            return
        self._clipboard_last_digest = digest

        if len(text) > 256 * 1024:
            self._dismiss_clipboard_links()
            self.status_bar.update_entry(
                "status", text=_tr("Clipboard text is too large to scan. Use New Extraction to review it.")
            )
            return

        from discovery.input import InputKind, extract_urls, normalize_input
        candidate_urls = [
            url for url in extract_urls(text)
            if url.lower().startswith(("http://", "https://", "magnet:"))
        ]
        if len(candidate_urls) > 100:
            self._dismiss_clipboard_links()
            self.status_bar.update_entry(
                "status", text=_tr("More than 100 links were copied. Use New Extraction to review the list.")
            )
            return

        link_kinds = {
            InputKind.DIRECT_URL,
            InputKind.WEBPAGE_URL,
            InputKind.MEDIA_URL,
            InputKind.PLAYLIST_URL,
            InputKind.MAGNET,
        }
        entries = []
        for url in candidate_urls:
            try:
                entries.extend(entry for entry in normalize_input(url) if entry.kind in link_kinds)
            except (TypeError, ValueError):
                continue
        if not entries:
            self._dismiss_clipboard_links()
            return

        self._clipboard_entries = entries
        try:
            from urllib.parse import urlsplit
            host = urlsplit(entries[0].url).hostname or "link"
        except (TypeError, ValueError):
            host = "link"
        count = len(entries)
        description = _tr("{count} copied link(s) detected from {host}. Add them to your queue?").format(
            count=count, host=host
        )
        self._clipboard_banner_label.setText(description)
        self._clipboard_banner.setAccessibleName(_tr("Copied links detected"))
        self._clipboard_banner.show()

    @Slot()
    def _add_clipboard_links(self):
        entries = self._clipboard_entries
        if not entries:
            self._dismiss_clipboard_links()
            return
        self._dismiss_clipboard_links()
        self._resolve_and_add(entries, "best")
        self.status_bar.update_entry(
            "status", text=_tr("Added {count} copied link(s) to the queue").format(count=len(entries))
        )

    @Slot()
    def _dismiss_clipboard_links(self):
        self._clipboard_entries = []
        if hasattr(self, "_clipboard_banner"):
            self._clipboard_banner.hide()

    def _connect(self):
        self.status_update_requested.connect(self._set_status)
        s = self.mgr.download_signals
        s.progress.connect(self._on_progress)
        s.state_changed.connect(self._on_state)
        s.completed.connect(self._on_complete)
        s.error.connect(self._on_error)
        s.torrent_files_ready.connect(self._show_torrent_dialog)
        s.filename_resolved.connect(self._on_fname)
        s.size_resolved.connect(self._on_size)
        self.mgr.signals.task_added.connect(self._on_added)

    @Slot(str)
    def _set_status(self, message):
        self.status_bar.update_entry("status", text= message)

    def _update_stack_state(self):
        if hasattr(self, "_downloads_count"):
            total = sum(not getattr(task, "deferred", False)
                        for task in self.mgr.tasks.values())
            self._downloads_count.setText(
                f"{total} item{'s' if total != 1 else ''} in your vault"
            )
        visible_items = (
            sum(not self._list.item(index).isHidden() for index in range(self._list.count()))
            if hasattr(self, "_list") else 0
        )
        if visible_items:
            self.stack.setCurrentIndex(0)
        else:
            if hasattr(self, "_empty_state_title"):
                if self._active_filter == "later":
                    self._empty_state_title.setText("Nothing saved for later.")
                    self._empty_state_text.setText(
                        "Items you postpone for disk space will stay here until you start them."
                    )
                elif self._active_filter not in ("overview", "all") or self._active_category:
                    self._empty_state_title.setText("No matching downloads.")
                    self._empty_state_text.setText(
                        "Try another filter, or add a new download."
                    )
                else:
                    self._empty_state_title.setText("Your vault is ready.")
                    self._empty_state_text.setText(
                        "Add a link or file to begin your first extraction."
                    )
            self.stack.setCurrentIndex(1)

    @Slot(str)
    def _on_added(self, tid):
        t = self.mgr.tasks.get(tid)
        if not t: return
        card = DownloadCard(tid, t, self.mgr)
        card.remove_requested.connect(self._remove_task)
        card.details_requested.connect(self._show_task_details)
        card.open_folder_requested.connect(self._open_task_folder)
        card.retry_requested.connect(lambda task_id: self._retry_tasks([task_id]))
        item = QListWidgetItem(self._list)
        hint = card.sizeHint()
        hint.setWidth(0)
        hint.setHeight(max(78, min(86, hint.height())))
        item.setSizeHint(hint)
        self._list.addItem(item)
        self._list.setItemWidget(item, card)
        self._cards[tid] = {"card": card, "item": item}
        self._update_stack_state()
        self._on_search()

    @Slot(str, int, int, float)
    def _on_progress(self, tid, dl, tot, spd):
        card_info = self._cards.get(tid)
        if not card_info: return
        t = self.mgr.tasks.get(tid)
        if t:
            card_info["card"].update_ui(t, dl=dl, tot=tot, spd=spd)

    @Slot(str, object)
    def _on_state(self, tid, st):
        active_states = {
            TaskState.DOWNLOADING, TaskState.EXTRACTING, TaskState.RESOLVING,
            TaskState.PREPARING, TaskState.RETRYING, TaskState.VERIFYING,
            TaskState.REFRESHING,
        }
        if st in active_states:
            if not self._shutdown_batch_armed:
                self._shutdown_batch_failed = False
                self._shutdown_batch_completed = 0
            self._shutdown_batch_armed = True
        elif self._shutdown_batch_armed and st == TaskState.COMPLETE:
            self._shutdown_batch_completed += 1
        elif self._shutdown_batch_armed and st in (
            TaskState.ERROR, TaskState.STOPPED, TaskState.VERIFY_FAILED,
        ):
            self._shutdown_batch_failed = True

        if st == TaskState.COMPLETE and self.mgr.get_active_count() == 0:
            self.speed_graph.set_idle()
            self._persist_speed_history()

        card_info = self._cards.get(tid)
        if not card_info: return
        t = self.mgr.tasks.get(tid)
        if t:
            card_info["card"].update_ui(t)
            if getattr(t, "deferred", False):
                self._on_search()
        if st == TaskState.COMPLETE and self.mgr.db.get_setting("play_sound", True):
            if sys.platform == 'win32':  # C8: guard winsound
                try:
                    import winsound
                    winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)
                except (ImportError, RuntimeError):
                    pass
            QApplication.alert(self, 3000)

    def _toggle_task(self, tid):
        t = self.mgr.tasks.get(tid)
        if not t: return
        if t.deferred:
            self._download_later_items()
            return
        if t.state == TaskState.PAUSED:
            self.mgr.resume_task(tid)  # M13: resume only from PAUSED
        elif t.state in (TaskState.ERROR, TaskState.STOPPED, TaskState.IDLE, TaskState.VERIFY_FAILED):
            self._retry_tasks([tid])
        else:
            self.mgr.pause_task(tid)

    @Slot()
    def _on_queue_finished(self):
        # Power actions are handled centrally in _tick() under the armed-batch
        # safety guard so historical tasks never trigger shutdown and the user
        # always gets a confirmation prompt.
        pass

    @Slot(str)
    def _on_complete(self, tid):
        card_info = self._cards.get(tid)
        if not card_info: return
        t = self.mgr.tasks.get(tid)
        if t:
            card_info["card"].update_ui(t)
            # H6: warn for dangerous files even when the server did not report
            # a total size before the download started.
            from downloader import DANGEROUS_EXTENSIONS
            _, ext = os.path.splitext(t.filename)
            if ext.lower() in DANGEROUS_EXTENSIONS:
                QMessageBox.warning(
                    self,
                    "Security Warning",
                    f"The downloaded file '{t.filename}' is an executable or script.\n\n"
                    "Opening this file could be dangerous if you do not trust the source. "
                    "Always scan with an antivirus before running.",
                    QMessageBox.Ok
                )
            # Power Tools: optional background Windows Defender scan & auto-extract
            try:
                completed_path = t.filepath
            except ValueError:
                completed_path = ""
            if completed_path and os.path.isfile(completed_path):
                if self.mgr.db.get_setting("defender_scan_enabled", False):
                    def _scan_bg(path=completed_path, name=t.filename):
                        from post_actions import scan_file_with_defender
                        ok, msg = scan_file_with_defender(path)
                        self.status_update_requested.emit(f"Defender ({name}): {msg}")
                    threading.Thread(target=_scan_bg, daemon=True).start()
                if self.mgr.db.get_setting("auto_extract_enabled", False):
                    from archive_extractor import is_supported_archive, extract_archive
                    if is_supported_archive(completed_path):
                        del_after = bool(self.mgr.db.get_setting("auto_extract_delete", False))
                        from authentication.credentials import load_archive_passwords, save_archive_passwords
                        raw_pwds = load_archive_passwords()
                        if not raw_pwds:
                            legacy_pwds = str(self.mgr.db.get_setting("archive_passwords", "") or "").strip()
                            if legacy_pwds:
                                if save_archive_passwords(legacy_pwds):
                                    self.mgr.db.set_setting("archive_passwords", "")
                                raw_pwds = legacy_pwds
                        pwds = [p.strip() for p in raw_pwds.replace(",", "\n").splitlines() if p.strip()]
                        pending_names = [
                            task.filename for task in list(self.mgr.tasks.values())
                            if task.task_id != t.task_id and task.state != TaskState.COMPLETE
                        ]
                        def _extract_bg(path=completed_path, name=t.filename, rm=del_after,
                                        passwords=pwds, pending=pending_names):
                            self.status_update_requested.emit(f"Extracting {name}…")
                            outcome = extract_archive(
                                path, delete_after=rm,
                                passwords=passwords, pending_filenames=pending,
                            )
                            self.status_update_requested.emit(
                                f"Extracted {name}: {outcome.message}" if outcome.ok
                                else f"Extract skipped ({name}): {outcome.message}"
                            )
                        threading.Thread(target=_extract_bg, daemon=True).start()

    @Slot(str, str)
    def _on_error(self, tid, msg):
        card_info = self._cards.get(tid)
        t = self.mgr.tasks.get(tid)
        if card_info:
            if t:
                card_info["card"].update_ui(t)

        # Keep failures visible even when the current list filter hides the card.
        filename = t.filename if t else tid
        summary = redact_text_urls(" ".join(str(msg or "Download failed").splitlines()))
        if len(summary) > 120:
            summary = summary[:117].rstrip() + "..."
        self.status_bar.update_entry("status", text= f"{filename}: {summary}")
            
    @Slot(str, str)
    def _on_fname(self, tid, fn):
        card_info = self._cards.get(tid)
        if card_info:
            card_info["card"].name_lbl.setText(fn)
            card_info["card"].set_file_icon(fn)

    @Slot(str, int)
    def _on_size(self, tid, sz):
        card_info = self._cards.get(tid)
        if card_info:
            t = self.mgr.tasks.get(tid)
            if t:
                card_info["card"].update_ui(t)

    def _ctx_menu(self, pos):
        # Find the card under the cursor
        item = self._list.itemAt(pos)
        if not item:
            return
        
        # Find the task IDs for selected items
        tids = []
        selected_items = self._list.selectedItems()
        target_items = selected_items if item in selected_items else [item]
        
        for tid, info in self._cards.items():
            if info["item"] in target_items:
                tids.append(tid)
        
        if not tids:
            return
        
        menu = QMenu(self)
        menu.setStyleSheet("QMenu { background-color: #121316; color: white; border: 1px solid #29282E; padding: 5px; } "
                           "QMenu::item { padding: 6px 20px; } QMenu::item:selected { background-color: #C82733; }")
        
        # --- Resume / Pause ---
        resume_action = menu.addAction("  Resume Selected")
        resume_action.triggered.connect(lambda *_, tids=tids: [self.mgr.resume_task(t) for t in tids])
        
        pause_action = menu.addAction("  Pause Selected")
        pause_action.triggered.connect(lambda *_, tids=tids: [self.mgr.pause_task(t) for t in tids])
        
        menu.addSeparator()
        
        # --- Try Again ---
        retry_action = menu.addAction("  Try Again")
        retry_action.triggered.connect(lambda *_, tids=tids: self._retry_tasks(tids))
        
        # --- Speed Limit ---
        speed_action = menu.addAction("  Set Speed Limit...")
        speed_action.triggered.connect(lambda *_, tids=tids: self._set_tasks_speed(tids))

        priority_menu = menu.addMenu(_tr("Set Queue Priority"))
        selected_priorities = {
            self.mgr.tasks[tid].priority for tid in tids if tid in self.mgr.tasks
        }
        for label_key, priority in (("Normal", 0), ("High", 1), ("Urgent", 2)):
            label = _tr(label_key)
            priority_action = priority_menu.addAction(label)
            priority_action.setCheckable(True)
            priority_action.setChecked(selected_priorities == {priority})
            priority_action.triggered.connect(
                lambda _checked=False, value=priority, selected=tids:
                    self._set_queue_priority(selected, value)
            )

        menu.addSeparator()

        # --- Checksum / Technical details (P0-E / P0-H) ---
        if len(tids) == 1:
            chk_action = menu.addAction("  Set Checksum...")
            chk_action.triggered.connect(lambda *_, tid=tids[0]: self._set_task_checksum(tid))
            details_action = menu.addAction("  View Contract Intel")
            details_action.triggered.connect(lambda *_, tid=tids[0]: self._show_task_details(tid))

        menu.addSeparator()
        
        # --- Change Path ---
        if len(tids) == 1:
            path_action = menu.addAction("  Change Save Location...")
            path_action.triggered.connect(lambda *_, tid=tids[0]: self._change_task_path(tid))
        
        # --- Open Folder ---
        open_action = menu.addAction("  Open File Location")
        open_action.triggered.connect(lambda *_, tid=tids[0]: self._open_task_folder(tid))
        
        # --- Re-download ---
        redown_action = menu.addAction("  Extract Again")
        redown_action.triggered.connect(lambda *_, tids=tids: self._re_download(tids))
        
        # --- Copy URL ---
        copy_action = menu.addAction("  Copy URL")
        def _copy_urls():
            urls = []
            for tid in tids:
                t = self.mgr.tasks.get(tid)
                if t: urls.append(getattr(t, 'original_url', None) or t.url)
            if urls:
                QApplication.clipboard().setText('\n'.join(urls))
                self.status_bar.update_entry("status", text= f"Copied {len(urls)} URL(s)")
        copy_action.triggered.connect(lambda *_: _copy_urls())
        
        menu.addSeparator()
        
        # --- Export ---
        export_action = menu.addAction("  Export List...")
        export_action.triggered.connect(lambda *_: self._export_list())
        
        menu.addSeparator()
        
        # --- Remove ---
        remove_action = menu.addAction("  Remove Selected")
        remove_action.triggered.connect(lambda *_, tids=tids: self._remove_tasks(tids))
        
        menu.exec_(self._list.viewport().mapToGlobal(pos))

    def _set_queue_priority(self, tids, priority):
        updated = sum(self.mgr.set_task_priority(tid, priority) for tid in tids)
        if updated:
            self.status_bar.update_entry(
                "status", text=_tr("Queue priority updated")
            )

    def _set_tasks_speed(self, tids):
        from PySide6.QtWidgets import QInputDialog
        current_kb = 0
        if tids:
            t = self.mgr.tasks.get(tids[0])
            if t and t.speed_limit > 0:
                current_kb = t.speed_limit // 1024

        kb, ok = QInputDialog.getInt(self, "Task Speed Limit", "Enter limit in KiB/s (1024 bytes/s; 0 for unlimited):", current_kb, 0, 1000000, 128)
        if ok:
            for tid in tids:
                self.mgr.set_task_speed_limit(tid, kb * 1024)

    def _set_task_checksum(self, tid):
        """P0-E: attach an expected checksum to a task."""
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        t = self.mgr.tasks.get(tid)
        if not t:
            return
        algos = ["SHA-256", "SHA-1", "MD5"]
        algo, ok = QInputDialog.getItem(self, "Set Checksum", "Algorithm:", algos, 0, False)
        if not ok:
            return
        algo_key = {"SHA-256": "sha256", "SHA-1": "sha1", "MD5": "md5"}[algo]
        current = t.expected_checksum or ""
        value, ok = QInputDialog.getText(self, "Set Checksum", f"Expected {algo} hash:", text=current)
        if not ok:
            return
        value = value.strip()
        if not value:
            self.mgr.set_task_checksum(tid, None, algo_key)
            self.status_bar.update_entry("status", text= "Checksum cleared")
            return
        if not self.mgr.set_task_checksum(tid, value, algo_key):
            QMessageBox.warning(self, "Invalid Checksum",
                                "That value is not a valid hex string for the selected algorithm.")
            return
        self.status_bar.update_entry("status", text= "Checksum set — it will be verified on completion")

    def _show_task_details(self, tid):
        """P0-H: technical details for advanced users (URLs redacted)."""
        from PySide6.QtWidgets import QMessageBox
        t = self.mgr.tasks.get(tid)
        if not t:
            return
        integrity = self.mgr.db.get_integrity(tid)
        lines = [
            f"Task: {tid}",
            f"State: {t.state.name}",
            f"Engine: {t.engine}",
            f"File: {t.filename}",
            f"Save dir: {t.save_dir}",
            f"Downloaded: {t.downloaded:,} / {t.total_size:,} bytes",
            "",
            f"Original URL:\n{redact_url(t.original_url)}",
            f"Current transport URL:\n{redact_url(t.url)}",
        ]
        if t.expected_checksum:
            lines.append(f"\nExpected checksum ({t.checksum_algo}): {t.expected_checksum}")
        if integrity:
            lines.append(f"Integrity: {integrity.get('status')} ({integrity.get('algo')})")
        if t.error_message:
            lines.append(f"\nLast error:\n{redact_text_urls(t.error_message)}")
        QMessageBox.information(self, "Technical Details", "\n".join(lines))

    def _remove_task(self, tid):
        """Remove a single task via the action button."""
        self._remove_tasks([tid])

    def _remove_tasks(self, tids):
        """Remove tasks with confirmation dialog."""
        from PySide6.QtWidgets import QMessageBox, QCheckBox as QCB
        msg = QMessageBox(self)
        msg.setWindowTitle("Remove Contracts")
        msg.setText(f"Remove {len(tids)} contract(s)?")
        msg.setInformativeText("This removes the selected contracts from the list.")
        delete_cb = QCB("Also delete extracted file(s) from disk")
        msg.setCheckBox(delete_cb)
        msg.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        msg.setDefaultButton(QMessageBox.No)
        msg.setStyleSheet(f"QMessageBox {{ background-color: {"#090A0C"}; color: {"#F3F1ED"}; }}")
        if msg.exec_() != QMessageBox.Yes:
            return
        delete_files = delete_cb.isChecked()
        
        for tid in tids:
            t = self.mgr.tasks.get(tid)
            if t:
                try:
                    filepath = t.filepath
                except ValueError as exc:
                    filepath = None
                    logger.warning("Cannot resolve a safe file path for task %s: %s", tid, exc)
                self.mgr.remove_task(tid)
                if delete_files and filepath and os.path.exists(filepath):
                    try:
                        os.remove(filepath)
                    except Exception as e:
                        logger.warning("Could not delete file %s: %s", filepath, e)
                # Also clean up partial segment files
                if delete_files and filepath:
                    partials = {filepath + ".part", filepath + ".tmp"}
                    partials.update(filepath + f".part{i}" for i in range(64))
                    for partial_path in partials:
                        if os.path.exists(partial_path) or os.path.islink(partial_path):
                            try:
                                os.remove(partial_path)
                            except OSError as e:
                                logger.warning("Could not delete partial file %s: %s", partial_path, e)
            
            card_info = self._cards.pop(tid, None)
            if card_info:
                row = self._list.row(card_info["item"])
                self._list.takeItem(row)
                
        self._update_stack_state()

    def _retry_tasks(self, tids):
        """Retry failed/stopped tasks  resumes from incomplete segments."""
        from sharepoint import parse_stream_url
        for tid in tids:
            t = self.mgr.tasks.get(tid)
            if t and t.state in (TaskState.ERROR, TaskState.STOPPED, TaskState.PAUSED,
                                 TaskState.VERIFY_FAILED):
                source_url = getattr(t, "original_url", "") or t.url
                # Valid SharePoint tasks store the authenticated REST download
                # endpoint in t.url. Only legacy tasks still targeting the
                # Stream HTML page need to be inspected and rebuilt.
                if parse_stream_url(t.url) is not None:
                    # Older builds queued Stream HTML as a normal file. It has
                    # no resumable video bytes, so re-inspect the authenticated
                    # page and create a proper direct-file contract.
                    self._resolve_and_add(
                        [source_url], "best", start_immediately=True
                    )
                    self.status_bar.update_entry(
                        "status", text="Rechecking SharePoint access and rebuilding this download…"
                    )
                    continue
                self.mgr.resume_task(tid)

    def _change_task_path(self, tid):
        """Let the user change the download directory for a task."""
        t = self.mgr.tasks.get(tid)
        if not t: return
        d = QFileDialog.getExistingDirectory(self, "Select New Download Path", t.save_dir)
        if not d: return

        d = os.path.abspath(d)
        if os.path.normcase(d) == os.path.normcase(os.path.abspath(t.save_dir)):
            return
        active_states = {
            TaskState.DOWNLOADING, TaskState.QUEUED, TaskState.PAUSED,
            TaskState.EXTRACTING, TaskState.RESOLVING, TaskState.PREPARING,
            TaskState.RETRYING, TaskState.VERIFYING, TaskState.REFRESHING,
        }
        if t.state in active_states:
            QMessageBox.warning(
                self, "Download Is Active",
                "Stop or finish this download before changing its folder.",
            )
            return

        try:
            old_filepath = t.filepath
        except ValueError as exc:
            QMessageBox.warning(self, "Folder Change Failed", f"Could not resolve this download's path:\n{exc}")
            return
        new_filepath = os.path.join(d, os.path.basename(old_filepath))
        
        source_paths = [old_filepath, old_filepath + ".part"]
        source_paths.extend(old_filepath + f".part{i}" for i in range(64))
        moves = [(src, new_filepath + src[len(old_filepath):])
                 for src in source_paths if os.path.exists(src)]
        if any(os.path.lexists(dst) for _, dst in moves):
            QMessageBox.warning(
                self, "File Already Exists",
                "A file or partial download already exists in that folder. "
                "Choose a different folder to avoid overwriting it.",
            )
            return

        moved = []
        try:
            for src, dst in moves:
                shutil.move(src, dst)
                moved.append((src, dst))
        except OSError as e:
            for src, dst in reversed(moved):
                try:
                    shutil.move(dst, src)
                except OSError:
                    logger.exception("Could not roll back moved download file %s", dst)
            logger.warning("Could not move download files: %s", e)
            QMessageBox.warning(self, "Folder Change Failed", f"Could not move the download files:\n{e}")
            return
        
        t.save_dir = d
        self.mgr.db.execute_write("UPDATE tasks SET save_dir = ? WHERE id = ?", (d, tid))
        
        self.status_bar.update_entry("status", text= f"Path updated: {d}")

    def _open_task_folder(self, tid):
        """Open the folder containing the downloaded file."""
        t = self.mgr.tasks.get(tid)
        if not t: return
        folder = t.save_dir
        try:
            filepath = t.filepath
            if os.path.exists(filepath):
                # H9: Use list form to prevent command injection
                if sys.platform == 'win32':
                    subprocess.Popen(['explorer', '/select,', filepath])
                else:
                    subprocess.Popen(['xdg-open', folder])
            elif os.path.isdir(folder):
                if sys.platform == 'win32':
                    os.startfile(folder)
                else:
                    subprocess.Popen(['xdg-open', folder])
            else:
                self.status_bar.update_entry("status", text= "Folder not found")
        except (OSError, ValueError) as exc:
            logger.warning("Could not open download folder %s: %s", folder, exc)
            self.status_bar.update_entry("status", text= f"Could not open folder: {exc}")

    def _set_filter_and_search(self, filter_type, key):
        if filter_type == "status":
            self._active_filter = key
            self._active_category = None
            for k, b in self._side_btns.items():
                b.setObjectName("NavButtonActive" if k == key else "NavButton")
                b.setStyle(b.style())
            for b in self._cat_btns.values():
                b.setObjectName("CategoryButton")
                b.setStyle(b.style())
            self._download_later_button.setVisible(key == "later")
        elif filter_type == "category":
            self._active_category = key
            self._active_filter = None
            for b in self._side_btns.values():
                b.setObjectName("NavButton")
                b.setStyle(b.style())
            for k, b in self._cat_btns.items():
                b.setObjectName("CategoryButton" if k != key else "CategoryButtonActive")
                b.setStyle(b.style())
            self._download_later_button.hide()
        self._on_search()

    def _on_search(self, text=None):
        """Live-filter list items by filename/category/status."""
        text = self._search_box.text().strip().lower()
        date_val = self._date_filter.currentText()
        
        import datetime
        now = datetime.datetime.now().astimezone()

        def task_created_date(task):
            created = getattr(task, "created_at", None)
            try:
                if isinstance(created, (int, float)):
                    return datetime.datetime.fromtimestamp(created).date()
                parsed = datetime.datetime.fromisoformat(str(created).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=datetime.timezone.utc)
                return parsed.astimezone().date()
            except (TypeError, ValueError, OverflowError):
                return None
        
        for tid, card_info in self._cards.items():
            t = self.mgr.tasks.get(tid)
            if not t:
                continue
            
            match = True

            if self._active_filter == "later":
                match = bool(getattr(t, "deferred", False))
            elif getattr(t, "deferred", False):
                match = False
            
            # Text Match
            if text:
                match = match and (text in t.filename.lower() or
                         text in t.url.lower() or
                         text in t.engine.lower())

            # Status Match
            if (match and self._active_filter
                    and self._active_filter not in ("overview", "all", "later")):
                state_map = {
                    "downloading": (TaskState.DOWNLOADING, TaskState.EXTRACTING, TaskState.RESOLVING, TaskState.PREPARING, TaskState.QUEUED, TaskState.RETRYING, TaskState.VERIFYING, TaskState.REFRESHING),
                    "completed": (TaskState.COMPLETE,),
                    "paused": (TaskState.PAUSED,),
                    "failed": (TaskState.ERROR, TaskState.STOPPED, TaskState.VERIFY_FAILED),
                }
                if self._active_filter in state_map:
                    match = (t.state in state_map[self._active_filter])

            # Date Match (created timestamp is stored as UTC by SQLite)
            if match and date_val != "All Time":
                created_date = task_created_date(t)
                today = now.date()
                if date_val == "Today":
                    match = created_date == today
                elif date_val == "Yesterday":
                    match = created_date == today - datetime.timedelta(days=1)
                elif date_val == "This Week":
                    start_of_week = today - datetime.timedelta(days=today.weekday())
                    match = created_date is not None and start_of_week <= created_date <= today
                elif date_val == "This Month":
                    match = (created_date is not None and
                             created_date.year == today.year and
                             created_date.month == today.month)

            # Category Match
            if match and self._active_category and self._active_category != "all_files":
                match = (get_file_category(t.filename) == self._active_category)

            card_info["item"].setHidden(not match)
        self._update_stack_state()

    def _delete_completed(self):
        """Remove all completed downloads from the list."""
        completed_tids = [tid for tid, t_obj in self.mgr.tasks.items()
                          if t_obj.state == TaskState.COMPLETE]
        if not completed_tids:
            self.status_bar.update_entry("status", text= "No completed downloads to remove")
            return
        from PySide6.QtWidgets import QMessageBox
        reply = QMessageBox.question(self, "Clear Completed Contracts",
            f"Remove {len(completed_tids)} completed contract(s) from the list?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply == QMessageBox.Yes:
            for tid in completed_tids:
                self.mgr.remove_task(tid)
                card_info = self._cards.pop(tid, None)
                if card_info:
                    row = self._list.row(card_info["item"])
                    self._list.takeItem(row)
            self._update_stack_state()
            self.status_bar.update_entry("status", text= f"Removed {len(completed_tids)} completed contracts")

    def _re_download(self, tids):
        """Re-download completed files from scratch."""
        from PySide6.QtWidgets import QMessageBox
        reply = QMessageBox.question(self, "Extract Again",
            f"Extract {len(tids)} file(s) again? This will restart the extraction.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        for tid in tids:
            t = self.mgr.tasks.get(tid)
            if not t: continue
            try:
                filepath = t.filepath
            except ValueError as exc:
                QMessageBox.warning(self, "Re-download Failed", f"Could not resolve a safe file path:\n{exc}")
                continue

            files_to_remove = {filepath, filepath + ".part", filepath + ".tmp"}
            files_to_remove.update(filepath + f".part{i}" for i in range(64))
            try:
                for path in files_to_remove:
                    if os.path.exists(path) or os.path.islink(path):
                        os.remove(path)
            except OSError as exc:
                QMessageBox.warning(self, "Re-download Failed", f"Could not clear the previous download:\n{exc}")
                continue
            # Reset state and progress
            t.downloaded = 0
            t.state = TaskState.IDLE
            t._segment_progress.clear()
            t._segment_states.clear()
            t._stop_event.clear()
            t._pause_event.set()
            t._retries = 0
            # Update the card UI
            card_info = self._cards.get(tid)
            if card_info:
                card_info["card"].update_ui(t)
            # Start the download
            self.mgr.start_task(tid)

    def _export_list(self):
        """Export download list to a text file."""
        path, _ = QFileDialog.getSaveFileName(self, "Export Contract List",
            os.path.join(self.mgr.save_dir, "contracts.txt"),
            "Text Files (*.txt);;CSV Files (*.csv)")
        if not path: return
        try:
            with open(path, 'w', encoding='utf-8', newline='') as f:
                if path.endswith('.csv'):
                    # H12: Use csv.writer for proper escaping
                    writer = csv.writer(f)
                    writer.writerow(["ID", "Filename", "URL", "Size", "Status", "Path"])
                    for tid, t in self.mgr.tasks.items():
                        status = t.state.name if t.state else "UNKNOWN"
                        writer.writerow([tid, t.filename, t.url, t.total_size, status, t.save_dir])
                else:
                    f.write(f"# ANIMUSVAULT Contract List  Exported {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n")
                    for tid, t in self.mgr.tasks.items():
                        status = t.state.name if t.state else "UNKNOWN"
                        f.write(f"[{tid}] {t.filename}\n  URL: {t.url}\n  Size: {fmt_size(t.total_size)}  Status: {status}\n  Path: {t.save_dir}\n\n")
            self.status_bar.update_entry("status", text= f"Exported to {path}")
        except Exception as e:
            self.status_bar.update_entry("status", text= f"Export failed: {e}")

    # ---- Filter / Category Logic ----

    # Filter methods unified under _on_search

    def _update_category_counts(self):
        """Update live category counts from tasks."""
        counts = {'all_files': 0, 'videos': 0, 'music': 0, 'documents': 0,
                  'compressed': 0, 'programs': 0, 'others': 0}
        for t in self.mgr.tasks.values():
            if getattr(t, "deferred", False):
                continue
            cat = get_file_category(t.filename)
            counts[cat] = counts.get(cat, 0) + 1
            counts['all_files'] += 1
        for key, btn in self._cat_btns.items():
            old_text = btn.text()
            # Extract icon+name portion (everything before the count)
            base = old_text.split('(')[0].rstrip() if '(' in old_text else old_text.rstrip()
            # Only show count if > 0
            c = counts.get(key, 0)
            btn.setText(f"{base}  ({c})" if c > 0 else base)

    def _persist_speed_history(self):
        graph = getattr(self, "speed_graph", None)
        if graph is None or not graph.peak_speed_kb:
            return
        try:
            self.mgr.db.set_setting("speed_graph_history", graph.export_history())
        except Exception:
            logger.exception("Could not persist the transfer-speed trace")

    def _tick(self):
        # Update Dashboard Cards
        act = self.mgr.get_active_count()
        spd = self.mgr.get_total_speed()
        now = time.monotonic()
        self.card_active.set_value(str(act))
        self.card_speed.set_value(fmt_speed(spd) if spd > 0 else "0 B/s")
        downloading = any(
            task.state == TaskState.DOWNLOADING
            for task in self.mgr.tasks.values()
        )
        if downloading:
            self.speed_graph.add_point(spd / 1024)
            if now - self._speed_history_saved_at >= 3.0:
                self._persist_speed_history()
                self._speed_history_saved_at = now
        else:
            self.speed_graph.set_idle()

        total_dl = sum(t.downloaded for t in self.mgr.tasks.values()
                       if not getattr(t, "deferred", False))
        queued_count = sum(1 for t in self.mgr.tasks.values()
                           if t.state == TaskState.QUEUED and not getattr(t, "deferred", False))
        completed_count = sum(1 for t in self.mgr.tasks.values() if t.state == TaskState.COMPLETE)
        failed_count = sum(1 for t in self.mgr.tasks.values()
                           if t.state in (TaskState.ERROR, TaskState.VERIFY_FAILED))

        self._downloads_count.setText(
            f"{sum(not getattr(task, 'deferred', False) for task in self.mgr.tasks.values())} items in your vault"
        )
        later_count = sum(1 for task in self.mgr.tasks.values() if task.deferred)
        self._side_btns["later"].setText(
            f"  Later ({later_count})" if later_count else "  Later"
        )
        self._download_later_button.setText(
            f"Download {later_count} later item(s)" if later_count else "Download later items"
        )
        
        self.card_completed.set_value(str(completed_count))
        self.card_queued.set_value(str(queued_count))
        self.card_failed.set_value(str(failed_count))
        self.card_total.set_value(fmt_size(total_dl))

        self.status_bar.update_entry(
            "activity", text=f"{act} ACTIVE  ·  {queued_count} QUEUED"
        )
        self.status_bar.update_entry(
            "transfer_speed", text=fmt_speed(spd) if spd > 0 else "0 B/s"
        )

        if now - getattr(self, "_storage_last_update", 0.0) >= 5.0:
            try:
                free = shutil.disk_usage(self.mgr.save_dir).free
                self._storage_info.setText(
                    f"{fmt_size(free)} free in {os.path.basename(os.path.abspath(self.mgr.save_dir)) or self.mgr.save_dir}"
                )
            except OSError:
                self._storage_info.setText(_tr("Storage information unavailable"))
            self._storage_last_update = now
        
        # Update category counts
        self._update_category_counts()
        
        # Rebalance the aggregate cap as active engines/tasks change.
        self.mgr.distribute_speed_limits()
        
        # Shutdown only after a queue that ran in this session fully succeeds.
        # Historical completed tasks must never trigger a shutdown on app launch.
        waiting_states = {TaskState.QUEUED, TaskState.PAUSED}
        has_waiting_tasks = any(task.state in waiting_states for task in self.mgr.tasks.values())
        if self._shutdown_batch_armed and not act and not has_waiting_tasks:
            batch_succeeded = (
                self._shutdown_batch_completed > 0
                and not self._shutdown_batch_failed
            )
            self._shutdown_batch_armed = False
            post_action = str(self.mgr.db.get_setting("post_queue_action", "none") or "none").strip().lower()
            if post_action == "none" and self.mgr.db.get_setting("shutdown_on_complete", False):
                post_action = "shutdown"
            if batch_succeeded and post_action in ("sleep", "hibernate", "shutdown"):
                from PySide6.QtWidgets import QMessageBox
                labels = {
                    "shutdown": ("System Shutdown", "All downloads completed. Shut down the PC in 60 seconds?"),
                    "hibernate": ("System Hibernate", "All downloads completed. Hibernate the PC now?"),
                    "sleep": ("System Sleep", "All downloads completed. Put the PC to sleep now?"),
                }
                dlg_title, dlg_body = labels[post_action]
                reply = QMessageBox.question(
                    self, dlg_title, dlg_body,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply == QMessageBox.Yes:
                    from post_actions import execute_power_action
                    _ok, message = execute_power_action(post_action, delay_seconds=60)
                    self.status_bar.update_entry("status", text=message)

    def _on_quick_paste(self):
        text = (QApplication.clipboard().text() or "").strip()
        if text:
            self._quick_url_input.setText(text)
            self._quick_url_input.setFocus()

    def _on_quick_add_url(self):
        raw = self._quick_url_input.text().strip()
        if not raw:
            return
        from discovery.input import normalize_input
        entries = normalize_input(raw)
        if not entries:
            self.status_bar.update_entry("status", text="No valid URL detected in Quick Add bar.")
            return
        self._quick_url_input.clear()
        self._resolve_and_add(entries, "best", start_immediately=True)
        self.status_bar.update_entry("status", text=f"Extracting {len(entries)} target(s)…")

    def _on_add(self):
        dlg = AddUrlsDialog(self)
        if dlg.exec_() != QDialog.Accepted: return
        # Section 4: pass normalized entries (kind + metalink expansion data)
        entries = getattr(dlg, "entries", None) or dlg.urls
        self._resolve_and_add(entries, dlg.quality, dlg.checksum, dlg.checksum_algo)

    def _on_browse(self):
        d = QFileDialog.getExistingDirectory(self, "Download Folder", self.mgr.save_dir)
        if d:
            self.mgr.save_dir = d
            self.mgr.db.set_setting("save_dir", d)
            self.status_bar.update_entry("status", text= f"Saving to: {d}")

    def _queue_task(self, *args, **kwargs):
        """Add a task in the state consumed by Start All and the scheduler."""
        deferred = bool(kwargs.pop("deferred", False))
        allow_insufficient_space = bool(kwargs.pop("allow_insufficient_space", False))
        cookie_scope_host = str(kwargs.pop("cookie_scope_host", "") or "")
        task_id = self.mgr.add_task(
            *args,
            deferred=deferred,
            allow_insufficient_space=allow_insufficient_space,
            cookie_scope_host=cookie_scope_host,
            **kwargs,
        )
        task = self.mgr.tasks.get(task_id)
        if task is not None:
            task.deferred = deferred
            task.allow_insufficient_space = allow_insufficient_space
            if not deferred:
                task.set_state(TaskState.QUEUED)
        return task_id

    def _download_later_items(self):
        later_tasks = [task for task in self.mgr.tasks.values() if task.deferred]
        if not later_tasks:
            self.status_bar.update_entry("status", text="There are no downloads in Later.")
            return
        started = 0
        groups = {}
        for task in later_tasks:
            key = os.path.normcase(os.path.abspath(task.save_dir))
            groups.setdefault(key, []).append(task)

        for group_tasks in groups.values():
            group_dir = os.path.abspath(group_tasks[0].save_dir)
            group_size = sum(max(0, int(task.total_size or 0)) for task in group_tasks)
            group_label = (
                f"{len(group_tasks)} Later downloads"
                if len(group_tasks) > 1 else group_tasks[0].filename
            )
            space = self._request_space_decision(group_label, group_size, group_dir)
            if space["action"] != "download":
                continue
            target_dir = os.path.abspath(space["save_dir"])
            moved_to_another_folder = (
                os.path.normcase(target_dir) != os.path.normcase(group_dir)
            )
            is_playlist_group = all(
                re.match(r"^\d{2,} - ", task.filename)
                for task in group_tasks
            )
            if moved_to_another_folder and is_playlist_group:
                target_dir = os.path.join(target_dir, os.path.basename(group_dir))

            for task in group_tasks:
                if moved_to_another_folder:
                    task.save_dir = target_dir
                    self.mgr.db.execute_write(
                        "UPDATE tasks SET save_dir = ? WHERE id = ?",
                        (task.save_dir, task.task_id),
                    )
                task.allow_insufficient_space = bool(space["allow_insufficient"])
                self.mgr.db.update_task_metadata(task.task_id, {
                    "deferred": False,
                    "allow_insufficient_space": task.allow_insufficient_space,
                })
                task.deferred = False
                if task.state in (
                    TaskState.IDLE, TaskState.ERROR, TaskState.STOPPED,
                    TaskState.VERIFY_FAILED,
                ):
                    task.set_state(TaskState.QUEUED)
                started += 1
        if not started:
            self.status_bar.update_entry(
                "status", text="Later items remain saved. Resolve the space prompt to start them."
            )
            return
        self.mgr.resume_all()
        self.mgr.start_all(resume_paused_queue=True)
        self._set_filter_and_search("status", "all")
        self.status_bar.update_entry(
            "status", text=f"Started {started} download(s) from Later."
        )

    def _resolve_and_add(
        self,
        urls: list,
        quality: str,
        checksum: str = "",
        checksum_algo: str = "sha256",
        extra_headers: Optional[dict] = None,
        start_immediately: bool = False,
    ):
        def _pick_task_url(res):
            """Pick the right URL for the download engine.
            For yt-dlp we normally hand back the original page URL so yt-dlp
            can do its own extraction.  BUT if the original URL is from a site
            that yt-dlp blocks (e.g. Spotify DRM), the resolver already
            converted it to a YouTube search/URL stored in direct_url."""
            if res.engine == "yt-dlp":
                # If the resolver rewrote a blocked URL, direct_url holds the
                # working YouTube URL; use it instead of the blocked original.
                if res.original_url != res.direct_url and "spotify.com" in res.original_url:
                    return res.direct_url
                return res.original_url
            return res.direct_url

        def _add_discovered(res, headers=None):
            """Add one DiscoveredResource as a download task."""
            fn = res.name or _url_basename(res.url) or "download"
            save = get_auto_save_dir(fn, self.mgr.db)
            space = self._request_space_decision(fn, res.size, save)
            if space["action"] == "cancel":
                return
            self._queue_task(
                res.url, filename=fn, total_size=res.size,
                engine="requests", save_dir=space["save_dir"],
                original_url=res.url, extra_headers=headers,
                deferred=space["action"] == "later",
                allow_insufficient_space=space["allow_insufficient"],
            )

        def _authenticate(page_url, result):
            """Section 9: offer legitimate sign-in when the page/resources
            require it. Returns a headers dict (Cookie/User-Agent) or None.
            Runs in the worker thread; dialogs are marshalled to the GUI."""
            from urllib.parse import urlsplit
            domain = (urlsplit(page_url).hostname or "").removeprefix("www.")
            if not domain:
                return None
            needs_auth = any(r.auth_required for r in result.downloadable) or \
                any("sign-in form" in n.lower() for n in result.notes)
            if not needs_auth:
                return None

            from authentication import SessionStore
            store = SessionStore()
            session = store.get(domain)
            query = {
                "domain": domain, "has_session": session is not None,
                "event": threading.Event(), "choice": None,
                "username": "", "password": "", "remember": False,
            }
            self.auth_query_requested.emit(query)
            if not query["event"].wait(3600):
                return None

            choice = query["choice"]
            if choice == "use_session" and session is not None:
                headers = {"Cookie": session.cookie_header()}
                if session.user_agent:
                    headers["User-Agent"] = session.user_agent
                return headers

            if choice == "open_sign_in":
                from authentication import harvest_browser_session
                self.status_update_requested.emit(
                    f"Waiting for you to sign in to {domain}…")
                session = harvest_browser_session(page_url, domain)
                if session is None:
                    return None
                store.save(session)  # opt-in persistence (encrypted)
                headers = {"Cookie": session.cookie_header()}
                if session.user_agent:
                    headers["User-Agent"] = session.user_agent
                return headers

            if choice == "enter_credentials":
                from authentication import CredentialStore
                cstore = CredentialStore()
                username, password = query.get("username", ""), query.get("password", "")
                if not username or not password:
                    cred = cstore.get(domain)
                    if cred is None:
                        return None
                    username, password = cred.username, cred.password
                    cred.wipe()
                elif query.get("remember"):
                    # opt-in persistence, DPAPI-encrypted
                    cstore.save(domain, username, password)
                if not username or not password:
                    return None
                # credentials are used for HTTP Basic authentication only
                import base64
                token = base64.b64encode(
                    f"{username}:{password}".encode()).decode()
                username = password = None  # drop local copies
                return {"Authorization": f"Basic {token}"}
            return None

        def _sharepoint_auth_headers(page_url, force_prompt=False):
            """Load or obtain a user-authorized SharePoint session."""
            from urllib.parse import urlsplit
            from authentication import BrowserSession, SessionStore, harvest_browser_session

            domain = (urlsplit(page_url).hostname or "").lower()
            supplied = {
                key: value for key, value in (extra_headers or {}).items()
                if isinstance(key, str) and isinstance(value, str)
                and key.lower() in {"cookie", "user-agent", "referer"}
            }
            if supplied.get("Cookie") or supplied.get("cookie"):
                if not any(key.lower() == "referer" for key in supplied):
                    supplied["Referer"] = page_url
                return supplied

            store = SessionStore()
            session = None if force_prompt else store.get(domain)
            if session is not None:
                headers = {"Cookie": session.cookie_header(), "Referer": page_url}
                if session.user_agent:
                    headers["User-Agent"] = session.user_agent
                return headers

            query = {
                "domain": domain, "has_session": store.get(domain) is not None,
                "browser_only": True,
                "event": threading.Event(), "choice": None,
                "username": "", "password": "", "remember": False,
            }
            self.auth_query_requested.emit(query)
            if not query["event"].wait(600):
                return None

            choice = query["choice"]
            if choice == "use_session":
                session = store.get(domain)
            elif choice == "use_default_browser":
                import webbrowser
                waiter = {"event": threading.Event(), "headers": None}
                with self._sharepoint_session_lock:
                    self._sharepoint_session_waiters.setdefault(domain, []).append(waiter)
                try:
                    opened = webbrowser.open(page_url, new=2)
                    if not opened:
                        self.status_update_requested.emit(
                            "Could not open the default browser. Choose the isolated sign-in window and try again."
                        )
                        return None
                    self.status_update_requested.emit(
                        "Sign in in your default browser, then open the ANIMUSVAULT extension and choose 'Send current SharePoint session'."
                    )
                    if not waiter["event"].wait(300):
                        self.status_update_requested.emit(
                            "No SharePoint session arrived. Sign in and use the extension, or retry with the isolated sign-in window."
                        )
                        return None
                    headers = dict(waiter.get("headers") or {})
                    cookie_header = headers.get("Cookie", "")
                    from http.cookies import SimpleCookie
                    cookie_data = SimpleCookie()
                    cookie_data.load(cookie_header)
                    cookies = {name: morsel.value
                               for name, morsel in cookie_data.items()}
                    if not cookies:
                        return None
                    session = BrowserSession(
                        domain, cookies, headers.get("User-Agent", "")
                    )
                finally:
                    with self._sharepoint_session_lock:
                        waiters = self._sharepoint_session_waiters.get(domain, [])
                        if waiter in waiters:
                            waiters.remove(waiter)
                        if not waiters:
                            self._sharepoint_session_waiters.pop(domain, None)
            elif choice in ("use_isolated_browser", "open_sign_in"):
                session = harvest_browser_session(
                    page_url,
                    domain,
                    on_status=lambda message: self.status_update_requested.emit(
                        f"SharePoint: {message}"
                    ),
                )
            else:
                return None

            if session is None:
                return None
            store.save(session)
            headers = {"Cookie": session.cookie_header(), "Referer": page_url}
            if session.user_agent:
                headers["User-Agent"] = session.user_agent
            return headers

        def _inspect_sharepoint_file(sharepoint_file, headers):
            """Probe headers/range only; never buffer the recording in memory.

            Cookies live in a tenant-scoped cookie jar. If SharePoint redirects
            to its file CDN, requests can follow the redirect without forwarding
            the user's session cookie to that different host.
            """
            import re as _re
            import requests
            from http.cookies import SimpleCookie
            from requests.cookies import create_cookie
            from urllib.parse import urljoin, urlsplit
            from downloader import _validate_url

            endpoint = sharepoint_file.download_url
            if not _validate_url(endpoint):
                raise ValueError("The SharePoint download endpoint was rejected as unsafe.")
            session = requests.Session()
            request_headers = {}
            cookie_header = ""
            for key, value in (headers or {}).items():
                if not isinstance(key, str) or not isinstance(value, str):
                    continue
                lowered = key.lower()
                if lowered == "cookie":
                    cookie_header = value
                elif lowered in {"user-agent", "referer"}:
                    request_headers[key] = value
            request_headers.setdefault("Referer", sharepoint_file.source_url)
            cookie_data = SimpleCookie()
            try:
                cookie_data.load(cookie_header)
            except Exception:
                cookie_data = SimpleCookie()
            for name, morsel in cookie_data.items():
                cookie = create_cookie(
                    name=name, value=morsel.value,
                    domain=sharepoint_file.tenant_host, path="/", secure=True,
                )
                cookie.domain_specified = False
                cookie.domain_initial_dot = False
                session.cookies.set_cookie(cookie)

            current_url = endpoint
            response = None
            try:
                for redirect_count in range(6):
                    parsed_current = urlsplit(current_url)
                    if (
                        not _validate_url(current_url)
                        or parsed_current.scheme.lower() != "https"
                        or parsed_current.username is not None
                        or parsed_current.password is not None
                    ):
                        raise ValueError("SharePoint returned an unsafe file redirect.")
                    current_host = (parsed_current.hostname or "").lower()
                    current_headers = dict(request_headers)
                    if current_host != sharepoint_file.tenant_host:
                        current_headers = {
                            key: value for key, value in current_headers.items()
                            if key.lower() != "referer"
                        }
                    current_headers["Range"] = "bytes=0-0"
                    response = session.get(
                        current_url, headers=current_headers, stream=True,
                        allow_redirects=False, timeout=(10, 20),
                    )
                    if response.status_code not in (301, 302, 303, 307, 308):
                        break
                    location = response.headers.get("Location")
                    response.close()
                    response = None
                    if not location or redirect_count >= 5:
                        raise OSError("SharePoint returned too many or invalid redirects.")
                    current_url = urljoin(current_url, location)

                if response is None:
                    raise OSError("SharePoint did not return a file response.")
                if response.status_code in (401, 403):
                    raise PermissionError(
                        "SharePoint did not authorize the file request. Sign in to the account that has access."
                    )
                if response.status_code not in (200, 206):
                    raise OSError(f"SharePoint returned HTTP {response.status_code}.")
                content_type = response.headers.get("Content-Type", "").lower()
                if "text/html" in content_type or "application/json" in content_type:
                    raise PermissionError(
                        "SharePoint returned a sign-in or error page instead of the video."
                    )
                content_range = response.headers.get("Content-Range", "")
                match = _re.search(r"/([0-9]+)$", content_range)
                if match:
                    return int(match.group(1))
                if response.status_code == 200:
                    return int(response.headers.get("Content-Length", 0) or 0)
                return 0
            finally:
                if response is not None:
                    response.close()
                session.close()

        def _merge_saved_session_headers(target_url: str, base_headers: Optional[dict]) -> Optional[dict]:
            """Attach a saved user-authorized SessionStore cookie when none was supplied."""
            merged = dict(base_headers) if base_headers else {}
            has_cookie = any(k.lower() == "cookie" and v for k, v in merged.items())
            if has_cookie:
                return merged or None
            try:
                from urllib.parse import urlsplit
                from authentication import SessionStore
                host = (urlsplit(target_url).hostname or "").lower().rstrip(".")
                if not host:
                    return merged or None
                store = SessionStore()
                candidates = [host]
                if host.startswith("www."):
                    candidates.append(host[4:])
                parts = host.split(".")
                if len(parts) > 2:
                    candidates.append(".".join(parts[-2:]))
                for dom in candidates:
                    sess = store.get(dom)
                    if sess and sess.cookies:
                        merged["Cookie"] = sess.cookie_header()
                        if sess.user_agent and not any(k.lower() == "user-agent" for k in merged):
                            merged["User-Agent"] = sess.user_agent
                        break
            except Exception:
                pass
            return merged or None

        def _parse_cookie_dict(hdrs: Optional[dict]) -> dict:
            cookies = {}
            if not hdrs:
                return cookies
            raw = next((v for k, v in hdrs.items() if k.lower() == "cookie"), "")
            for part in (raw or "").split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    cookies[k.strip()] = v.strip()
            return cookies

        def _run_discovery(page_url, page_headers=None):
            """Section 5: analyze a webpage and let the user pick resources.

            Returns a ResolvedLink if static discovery found nothing but yt-dlp
            successfully extracted media from the page (supporting 1,800+ sites).
            """
            from discovery.engine import DiscoveryEngine
            from downloader import _validate_url
            from link_resolver import LinkResolver
            self.status_update_requested.emit(f"Analyzing page: {redact_url(page_url)}…")
            init_cookies = _parse_cookie_dict(page_headers)
            result = None
            try:
                engine = DiscoveryEngine(url_validator=_validate_url, cookies=init_cookies or None)
                result = engine.analyze(page_url, probe_sizes=True)
            except Exception as e:
                logger.error("Discovery failed for %s: %s", redact_url(page_url), redact_text_urls(str(e)))

            # Section 9: authenticate (only when actually required) and retry
            auth_headers = _authenticate(page_url, result) if result is not None else None
            effective_headers = dict(page_headers or {})
            if auth_headers:
                effective_headers.update(auth_headers)
            if auth_headers is not None:
                try:
                    cookies = _parse_cookie_dict(effective_headers)
                    engine = DiscoveryEngine(url_validator=_validate_url, cookies=cookies)
                    result = engine.analyze(page_url, probe_sizes=True)
                except Exception as e:
                    logger.error("Authenticated discovery failed for %s: %s",
                                 redact_url(page_url), redact_text_urls(str(e)))

            if not result or not result.downloadable:
                # Universal fallback 1: try yt-dlp (supports 1,800+ video/audio sites & embeds)
                try:
                    self.status_update_requested.emit(f"Checking media extractors for {redact_url(page_url)}…")
                    yt_res = LinkResolver(headers=effective_headers or None)._try_ytdlp(page_url)
                    if yt_res is not None:
                        return yt_res
                except Exception as e:
                    logger.debug("yt-dlp fallback failed for %s: %s",
                                 redact_url(page_url), redact_text_urls(str(e)))

                # Universal fallback 2: Playwright network observation for JS-loaded files/streams
                try:
                    self.status_update_requested.emit(f"Scanning rendered page: {redact_url(page_url)}…")
                    cookies = _parse_cookie_dict(effective_headers)
                    engine = DiscoveryEngine(url_validator=_validate_url, cookies=cookies or None)
                    result = engine.analyze(page_url, allow_browser=True, probe_sizes=True)
                except Exception as e:
                    logger.debug("Browser discovery fallback failed for %s: %s",
                                 redact_url(page_url), redact_text_urls(str(e)))

            if not result or not result.downloadable:
                self.status_update_requested.emit(
                    f"No downloadable resources found on {redact_url(page_url)}…"
                )
                return None
            # Ask the user on the GUI thread (blocking this worker until answered)
            query = {"result": result, "event": threading.Event(), "selected": [],
                     "auth_headers": effective_headers or None}
            self.discovery_query_requested.emit(query)
            if not query["event"].wait(600):
                return None
            for res in query["selected"]:
                try:
                    _add_discovered(res, headers=effective_headers or None)
                except Exception as e:
                    logger.error("Error adding discovered resource %s: %s",
                                 redact_url(res.url), redact_text_urls(str(e)))
            if query["selected"]:
                self.status_update_requested.emit(
                    f"Added {len(query['selected'])} resource(s) from page"
                )
            return None

        def worker():
            from link_resolver import LinkResolver
            from discovery.input import InputKind, detect_input_kind
            resolver = LinkResolver(headers=extra_headers)
            for url in urls:
                try:
                    url_str = getattr(url, "url", url)
                    kind = getattr(url, "kind", None) or detect_input_kind(url_str)
                    # Stream viewer links contain the server-relative recording
                    # path in their `id` query. Convert only this known pattern;
                    # the resulting REST request still requires the user's session.
                    from sharepoint import (
                        is_sharepoint_video_url,
                        parse_stream_url,
                        extract_manifest_from_html,
                        extract_manifest_and_name_via_browser,
                    )
                    sharepoint_file = parse_stream_url(url_str)
                    if sharepoint_file is None and is_sharepoint_video_url(url_str):
                        headers = _sharepoint_auth_headers(url_str)
                        if not headers:
                            self.status_update_requested.emit(
                                "SharePoint sign-in was cancelled; no recording was queued."
                            )
                            continue
                        cookie_hdr = next(
                            (v for k, v in (headers or {}).items() if k.lower() == "cookie"), ""
                        )
                        ua = next(
                            (v for k, v in (headers or {}).items() if k.lower() == "user-agent"), ""
                        )
                        manifest_url, sp_name = extract_manifest_and_name_via_browser(
                            url_str, cookie_header=cookie_hdr, user_agent=ua
                        )
                        if not manifest_url:
                            self.status_update_requested.emit(
                                "Could not extract SharePoint video stream. Open it in Chrome and click 'Download current page (with session)'."
                            )
                            continue
                        sp_stem = os.path.splitext(sp_name)[0] or "SharePoint Video"
                        sp_dir = get_auto_save_dir(sp_name, self.mgr.db)
                        tid_sp = self._queue_task(
                            manifest_url,
                            filename=sp_name,
                            total_size=0,
                            engine="yt-dlp",
                            ytdlp_quality="best",
                            ytdlp_output_template=f"{sp_stem}.%(ext)s",
                            save_dir=sp_dir,
                            original_url=url_str,
                            extra_headers=headers,
                        )
                        self.mgr.start_task(tid_sp)
                        self.status_update_requested.emit(f"SharePoint stream started: {sp_name}")
                        continue
                    if sharepoint_file is not None:
                        headers = _sharepoint_auth_headers(url_str)
                        if not headers:
                            self.status_update_requested.emit(
                                "SharePoint sign-in was cancelled; no recording was queued."
                            )
                            continue
                        def _try_sharepoint_view_only_dash(target_url, hdrs, suggested_name):
                            """Fallback for view-only SharePoint recordings via g_fileInfo DASH manifest."""
                            import requests as _req
                            from sharepoint import (
                                extract_manifest_from_html,
                                extract_manifest_via_browser,
                            )
                            cookie_hdr = next(
                                (v for k, v in (hdrs or {}).items() if k.lower() == "cookie"), ""
                            )
                            ua = next(
                                (v for k, v in (hdrs or {}).items() if k.lower() == "user-agent"), ""
                            )
                            manifest_url = None
                            try:
                                req_hdrs = {"Accept": "text/html"}
                                if cookie_hdr:
                                    req_hdrs["Cookie"] = cookie_hdr
                                if ua:
                                    req_hdrs["User-Agent"] = ua
                                from urllib.parse import urljoin
                                from downloader import _validate_url as _sp_validate
                                cur_url = target_url
                                resp = None
                                for _hop in range(6):
                                    if not _sp_validate(cur_url):
                                        resp = None
                                        break
                                    resp = _req.get(
                                        cur_url, headers=req_hdrs, timeout=20,
                                        allow_redirects=False,
                                    )
                                    if resp.status_code in (301, 302, 303, 307, 308):
                                        loc = resp.headers.get("Location")
                                        resp.close()
                                        resp = None
                                        if not loc:
                                            break
                                        cur_url = urljoin(cur_url, loc)
                                        continue
                                    break
                                if resp is not None:
                                    try:
                                        if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", "").lower():
                                            manifest_url = extract_manifest_from_html(resp.text[:500_000])
                                    finally:
                                        resp.close()
                            except Exception:
                                manifest_url = None
                            if not manifest_url:
                                self.status_update_requested.emit(
                                    "Direct download is blocked (view-only). Extracting SharePoint DASH stream…"
                                )
                                manifest_url = extract_manifest_via_browser(
                                    target_url, cookie_header=cookie_hdr, user_agent=ua
                                )
                            if not manifest_url:
                                return None
                            save_dir_vo = get_auto_save_dir(suggested_name, self.mgr.db)
                            base_vo, _ext_vo = os.path.splitext(suggested_name)
                            tid_vo = self._queue_task(
                                manifest_url,
                                filename=suggested_name,
                                total_size=0,
                                engine="yt-dlp",
                                ytdlp_quality="best",
                                ytdlp_output_template=f"{base_vo or 'SharePoint Video'}.%(ext)s",
                                save_dir=save_dir_vo,
                                original_url=target_url,
                                extra_headers=hdrs,
                            )
                            self.mgr.start_task(tid_vo)
                            self.status_update_requested.emit(
                                f"SharePoint view-only stream started: {suggested_name}"
                            )
                            return tid_vo

                        try:
                            try:
                                size = _inspect_sharepoint_file(sharepoint_file, headers)
                            except PermissionError:
                                # First check if the recording is simply view-only (/$value blocked
                                # while the player DASH manifest is still authorized for this session).
                                if _try_sharepoint_view_only_dash(url_str, headers, sharepoint_file.filename):
                                    continue
                                # Otherwise the saved session may be expired — re-prompt login once.
                                from authentication import SessionStore
                                SessionStore().delete(sharepoint_file.tenant_host)
                                headers = _sharepoint_auth_headers(url_str, force_prompt=True)
                                if not headers:
                                    self.status_update_requested.emit(
                                        "SharePoint sign-in was not completed; the recording was not added."
                                    )
                                    continue
                                try:
                                    size = _inspect_sharepoint_file(sharepoint_file, headers)
                                except PermissionError:
                                    if _try_sharepoint_view_only_dash(url_str, headers, sharepoint_file.filename):
                                        continue
                                    raise
                            save_dir = get_auto_save_dir(sharepoint_file.filename, self.mgr.db)
                            space = self._request_space_decision(
                                sharepoint_file.filename, size, save_dir
                            )
                            if space["action"] == "cancel":
                                self.status_update_requested.emit(
                                    "SharePoint recording was not added."
                                )
                                continue
                            task_id = self._queue_task(
                                sharepoint_file.download_url,
                                filename=sharepoint_file.filename,
                                total_size=size,
                                engine="requests",
                                save_dir=space["save_dir"],
                                original_url=sharepoint_file.source_url,
                                extra_headers=headers,
                                cookie_scope_host=sharepoint_file.tenant_host,
                                deferred=space["action"] == "later",
                                allow_insufficient_space=space["allow_insufficient"],
                            )
                            # A SharePoint link is only opened externally to establish
                            # the user's authorized session. Once access is verified,
                            # start the requested recording without making the user
                            # find and press Start All in the queue.
                            if space["action"] == "download":
                                self.mgr.start_task(task_id)
                            self.status_update_requested.emit(
                                (
                                    f"SharePoint download started: {sharepoint_file.filename}"
                                    if space["action"] == "download" else
                                    f"SharePoint recording saved for later: {sharepoint_file.filename}"
                                )
                            )
                        except Exception as exc:
                            logger.warning(
                                "SharePoint file inspection failed for %s: %s",
                                redact_url(url_str), redact_text_urls(str(exc)),
                            )
                            if isinstance(exc, PermissionError):
                                message = (
                                    "SharePoint denied access. Confirm this account can open the recording, "
                                    "then retry with the default-browser extension or isolated sign-in window."
                                )
                            elif isinstance(exc, ValueError):
                                message = "This SharePoint recording link could not be read. Copy the recording page link again and retry."
                            else:
                                message = f"SharePoint could not inspect the recording ({type(exc).__name__}). Check your connection and retry."
                            self.status_update_requested.emit(message)
                        continue

                    # Section 4: normalized InputEntry (metalink expansion etc.)
                    if kind == InputKind.DIRECT_URL and getattr(url, "expected_checksum", ""):
                        fn = url.filename or _url_basename(url_str)
                        save = get_auto_save_dir(fn, self.mgr.db)
                        self._queue_task(
                            url_str, filename=fn, total_size=url.size,
                            engine="requests", save_dir=save,
                            original_url=url_str,
                            expected_checksum=url.expected_checksum,
                            checksum_algo=url.checksum_algo,
                            mirrors=getattr(url, "mirrors", None),
                        )
                        continue

                    req_headers = _merge_saved_session_headers(url_str, extra_headers)
                    url_resolver = LinkResolver(headers=req_headers) if req_headers != extra_headers else resolver

                    # Section 5/6: webpages go to discovery first; if static
                    # discovery finds nothing, _run_discovery falls back to
                    # yt-dlp (1,800+ sites) and Playwright network observation.
                    if kind == InputKind.WEBPAGE_URL:
                        fallback_media = _run_discovery(url_str, page_headers=req_headers)
                        if fallback_media is None:
                            continue
                        result = fallback_media
                        kind = InputKind.PLAYLIST_URL if result.is_playlist else InputKind.MEDIA_URL
                    else:
                        result = url_resolver.resolve(url_str)

                    if kind == InputKind.MEDIA_URL and not result.is_playlist:
                        if result.engine == "yt-dlp" and result.metadata.get("formats"):
                            save = get_auto_save_dir(result.filename or "video.mp4", self.mgr.db)
                            query = {
                                "result": result,
                                "default_quality": self.mgr.db.get_setting("video_default_quality", "ask"),
                                "save_dir": save,
                                "event": threading.Event(),
                                "selection": None,
                            }
                            self.video_selection_requested.emit(query)
                            if not query["event"].wait(600):
                                self.status_update_requested.emit("Video format selection timed out.")
                                continue
                            selection = query["selection"]
                            if not selection:
                                self.status_update_requested.emit("Video was not queued.")
                                continue
                            save = self._request_space_decision(
                                selection["filename"], selection.get("size") or result.size,
                                selection["save_dir"],
                            )
                            if save["action"] == "cancel":
                                self.status_update_requested.emit("Video was not added.")
                                continue
                            task_id = self._queue_task(
                                result.original_url,
                                filename=selection["filename"],
                                total_size=selection.get("size") or result.size,
                                engine="yt-dlp",
                                ytdlp_quality=selection["quality"],
                                ytdlp_format_selector=selection["selector"],
                                ytdlp_output_template=selection["output_template"],
                                ytdlp_audio_format=selection.get("audio_format", ""),
                                ytdlp_subtitles=selection.get("subtitles", ""),
                                ytdlp_embed_metadata=bool(selection.get("embed_metadata", False)),
                                ytdlp_clip_start=selection.get("clip_start"),
                                ytdlp_clip_end=selection.get("clip_end"),
                                ytdlp_exact_cut=bool(selection.get("exact_cut", True)),
                                save_dir=save["save_dir"],
                                original_url=result.original_url,
                                extra_headers=req_headers,
                                deferred=save["action"] == "later",
                                allow_insufficient_space=save["allow_insufficient"],
                            )
                            if start_immediately and save["action"] == "download":
                                self.mgr.start_task(task_id)
                            self.status_update_requested.emit(
                                "Video added to the queue with the selected format."
                            )
                            continue
                        elif result.engine == "yt-dlp":
                            fn = result.filename or "video.mp4"
                            save = get_auto_save_dir(fn, self.mgr.db)
                            space = self._request_space_decision(fn, result.size, save)
                            if space["action"] == "cancel":
                                self.status_update_requested.emit("Video was not added.")
                                continue
                            task_id = self._queue_task(
                                result.original_url,
                                filename=fn,
                                total_size=result.size,
                                engine="yt-dlp",
                                ytdlp_quality=quality,
                                save_dir=space["save_dir"],
                                original_url=result.original_url,
                                extra_headers=req_headers,
                                deferred=space["action"] == "later",
                                allow_insufficient_space=space["allow_insufficient"],
                            )
                            if start_immediately and space["action"] == "download":
                                self.mgr.start_task(task_id)
                            self.status_update_requested.emit("Media added to the queue.")
                            continue
                        elif result.engine not in ("requests", "scraper", "redirect"):
                            self.status_update_requested.emit(
                                "Could not extract media. If this link requires sign-in (e.g. Facebook/Instagram), open it in Chrome and click 'Download current page (with session)' in the extension."
                            )
                            continue
                    if kind == InputKind.PLAYLIST_URL and not result.is_playlist:
                        self.status_update_requested.emit(
                            "Couldn't load this playlist's videos. Check the playlist link and yt-dlp connection."
                        )
                        continue
                    if result.is_playlist:
                        if not result.playlist_items:
                            self.status_update_requested.emit("No videos were found in this playlist.")
                            continue
                        query = {
                            "result": result,
                            "event": threading.Event(),
                            "selected": [],
                        }
                        self.playlist_selection_requested.emit(query)
                        if not query["event"].wait(600):
                            self.status_update_requested.emit("Playlist selection timed out.")
                            continue
                        selected_videos = query["selected"]
                        if not selected_videos:
                            self.status_update_requested.emit("Playlist selection cancelled.")
                            continue

                        from downloader import _sanitize_filename

                        def _playlist_index(video, fallback=1):
                            try:
                                return max(1, int(
                                    (getattr(video, "metadata", {}) or {}).get("playlist_index", fallback)
                                ))
                            except (TypeError, ValueError):
                                return fallback

                        selected_videos = sorted(selected_videos, key=_playlist_index)
                        playlist_title = (
                            result.metadata.get("title") or result.filename or "Playlist"
                        )
                        # Resolve each selected item once so the quality dialog can
                        # compare real format sizes before anything enters the queue.
                        playlist_items = []
                        for fallback_index, video in enumerate(selected_videos, start=1):
                            playlist_index = _playlist_index(video, fallback_index)
                            try:
                                video_result = resolver.resolve(_pick_task_url(video))
                            except Exception as exc:
                                logger.warning(
                                    "Could not inspect playlist item %d: %s",
                                    playlist_index, redact_text_urls(str(exc)),
                                )
                                continue
                            if video_result.engine != "yt-dlp" or not video_result.metadata.get("formats"):
                                self.status_update_requested.emit(
                                    f"Could not inspect formats for playlist item {playlist_index}; it was skipped."
                                )
                                continue
                            playlist_items.append({
                                "index": playlist_index,
                                "video": video,
                                "result": video_result,
                            })
                        if not playlist_items:
                            self.status_update_requested.emit(
                                "No selected playlist videos had inspectable formats."
                            )
                            continue

                        quality_query = {
                            "items": playlist_items,
                            "title": playlist_title,
                            "event": threading.Event(),
                            "selections": [],
                        }
                        self.playlist_quality_requested.emit(quality_query)
                        if not quality_query["event"].wait(600):
                            self.status_update_requested.emit("Playlist quality selection timed out.")
                            continue
                        selections = quality_query["selections"]
                        if not selections:
                            self.status_update_requested.emit("Playlist download cancelled.")
                            continue

                        folder_name = _sanitize_filename(str(playlist_title))
                        if folder_name == "download":
                            folder_name = "Playlist"
                        base_dir = get_auto_save_dir("playlist.mp4", self.mgr.db)
                        estimate = sum(max(0, int(selection.get("size") or 0))
                                       for selection in selections)
                        space = self._request_space_decision(
                            f"{folder_name} · {len(selections)} videos", estimate, base_dir
                        )
                        if space["action"] == "cancel":
                            self.status_update_requested.emit("Playlist was not added.")
                            continue
                        playlist_dir = os.path.join(space["save_dir"], folder_name)
                        try:
                            os.makedirs(playlist_dir, exist_ok=True)
                        except OSError as exc:
                            logger.error("Could not create playlist folder %s: %s",
                                         playlist_dir, exc)
                            self.status_update_requested.emit(
                                f"Could not create playlist folder '{folder_name}'."
                            )
                            continue

                        max_index = max(selection["item"]["index"] for selection in selections)
                        number_width = max(2, len(str(max_index)))
                        added_count = 0
                        for selection in selections:
                            item = selection["item"]
                            video_result = item["result"]
                            prefix = f"{item['index']:0{number_width}d} - "
                            metadata = getattr(item["video"], "metadata", {}) or {}
                            base_filename = os.path.basename(
                                video_result.filename or metadata.get("title") or "Video.mp4"
                            )
                            filename = prefix + base_filename
                            output_template = f"{prefix}%(title)s.%(ext)s"
                            task_id = self._queue_task(
                                video_result.original_url,
                                filename=filename,
                                total_size=selection.get("size") or video_result.size,
                                engine="yt-dlp",
                                ytdlp_quality=selection["quality"],
                                ytdlp_format_selector=selection["choice"]["selector"],
                                save_dir=playlist_dir,
                                original_url=video_result.original_url,
                                ytdlp_output_template=output_template,
                                extra_headers=extra_headers,
                                deferred=space["action"] == "later",
                                allow_insufficient_space=space["allow_insufficient"],
                            )
                            if start_immediately and space["action"] == "download":
                                self.mgr.start_task(task_id)
                            added_count += 1
                        self.status_update_requested.emit(
                            f"Added {added_count} of {len(selections)} videos from '{folder_name}'"
                            + (" to Later" if space["action"] == "later" else " to Contracts")
                        )
                    else:
                        fn = result.filename or result.direct_url or url_str
                        save = get_auto_save_dir(fn, self.mgr.db)
                        task_url = _pick_task_url(result)
                        space = self._request_space_decision(fn, result.size, save)
                        if space["action"] == "cancel":
                            self.status_update_requested.emit("Download was not added.")
                            continue
                        # P0-D: keep the original resource identity for re-resolution
                        self._queue_task(
                            task_url, filename=result.filename,
                            total_size=result.size, engine=result.engine,
                            ytdlp_quality=quality, save_dir=space["save_dir"],
                            original_url=url_str,
                            extra_headers=req_headers,
                            expected_checksum=checksum or None,
                            checksum_algo=checksum_algo,
                            deferred=space["action"] == "later",
                            allow_insufficient_space=space["allow_insufficient"],
                        )
                except Exception as e:
                    logger.error("Resolve failed for %s: %s",
                                 redact_url(url_str), redact_text_urls(str(e)))
                    if kind in (InputKind.MEDIA_URL, InputKind.PLAYLIST_URL):
                        self.status_update_requested.emit(
                            "Could not inspect video or playlist information. No download was queued."
                        )
                    else:
                        self._queue_task(url_str)
        threading.Thread(target=worker, daemon=True).start()

    def _browser_download(self, urls: list):
        # Now handled completely by downloader.py extraction engine
        for url in urls:
            self._queue_task(url)

class TorrentSelectionDialog(QDialog):
    def __init__(self, files, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Select Contract Files')
        self.setMinimumSize(600, 400)
        self.files = files
        self.selected_indices = []
        
        lay = QVBoxLayout(self)
        
        lbl = QLabel('Select which files to include in this torrent contract:')
        lay.addWidget(lbl)
        
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['File', 'Size'])
        self.tree.setColumnWidth(0, 450)
        lay.addWidget(self.tree)
        
        self.items = []
        for i, f in enumerate(self.files):
            # aria2 getFiles returns list of dicts with 'path', 'length', 'index'
            path = f.get('path', f'File {i+1}')
            size = int(f.get('length', 0))
            idx = f.get('index', str(i+1))
            
            # extract filename from path
            import os
            name = os.path.basename(path) or path
            
            item = QTreeWidgetItem([name, fmt_size(size)])
            item.setCheckState(0, Qt.Checked)
            item.setData(0, Qt.UserRole, idx)
            self.tree.addTopLevelItem(item)
            self.items.append(item)
            
        btn_box = QHBoxLayout()
        btn_box.addStretch()
        cancel_btn = QPushButton('Cancel')
        cancel_btn.clicked.connect(self.reject)
        ok_btn = QPushButton('Extract Selected')
        set_fluent_property(ok_btn, "fluentAppearance", "primary")
        ok_btn.clicked.connect(self.accept)
        btn_box.addWidget(cancel_btn)
        btn_box.addWidget(ok_btn)
        
        lay.addLayout(btn_box)

    def get_selected(self):
        selected = []
        for item in self.items:
            if item.checkState(0) == Qt.Checked:
                selected.append(item.data(0, Qt.UserRole))
        return ','.join(selected)

def _show_torrent_dialog(self, tid, files, callback):
    dialog = TorrentSelectionDialog(files, self)
    if dialog.exec_() == QDialog.Accepted:
        selected = dialog.get_selected()
        callback(selected)
    else:
        # User cancelled or closed the window. Proceed with default (all selected).
        callback('')
        
MainWindow._show_torrent_dialog = _show_torrent_dialog



