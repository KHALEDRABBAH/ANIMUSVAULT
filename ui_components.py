import os, re, urllib.parse, requests, math, time, shutil, html
import logging
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QSize, Property, QPropertyAnimation, QTime, QUrl, QBuffer, QIODevice
from PySide6.QtGui import QIcon, QPainter, QColor, QFont, QPixmap, QImageReader, QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QToolBar,
    QListWidget, QListWidgetItem, QProgressBar,
    QLabel, QDialog, QTextEdit, QPushButton, QCheckBox,
    QFileDialog, QMenu, QAbstractItemView, QStatusBar, QApplication,
    QComboBox, QSpinBox, QDoubleSpinBox, QStackedWidget, QFrame, QGridLayout,
    QTableWidgetItem, QTableWidget, QHeaderView, QScrollArea, QTimeEdit, QLineEdit, QSizePolicy,
    QRadioButton
)
from pyside6_fluent_ui.style import set_fluent_property
from downloader import DownloadManager, DatabaseManager, TaskState
from translations import get_translator, LiveTranslator
from utils import fmt_size

_tr = LiveTranslator(lambda: DatabaseManager().get_setting('language', 'English'))
logger = logging.getLogger(__name__)

class ProbeThread(QThread):
    finished = Signal(dict)
    def __init__(self, url, headers):
        super().__init__()
        self.url = url
        self.headers = headers
    def run(self):
        try:
            from downloader import _validate_url
            from urllib.parse import urljoin
            cur_url = self.url
            r = None
            for _ in range(6):
                if not _validate_url(cur_url):
                    self.finished.emit({"size": 0, "name": "", "url": self.url})
                    return
                r = requests.head(cur_url, headers=self.headers, allow_redirects=False, timeout=5)
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("Location")
                    r.close()
                    if not loc:
                        return
                    cur_url = urljoin(cur_url, loc)
                    continue
                break
            if r is None:
                return
            if r.status_code == 405:
                r = requests.get(cur_url, headers=self.headers, stream=True, allow_redirects=False, timeout=5)
                r.close()
            
            size = int(r.headers.get('Content-Length', 0))
            name = ""
            cd = r.headers.get('Content-Disposition', '')
            if 'filename=' in cd:
                name = cd.split('filename=')[-1].strip('\"\'')
            else:
                name = os.path.basename(urllib.parse.urlparse(r.url).path)
            
            self.finished.emit({"size": size, "name": name, "url": r.url})
        except Exception as e:
            self.finished.emit({"size": 0, "name": os.path.basename(urllib.parse.urlparse(self.url).path), "url": self.url})

class InterceptDialog(QDialog):
    def __init__(self, url, headers, default_dir, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Target Intercepted · ANIMUSVAULT")
        self.setMinimumWidth(500)
        self.url = url
        self.headers = headers
        self.save_dir = default_dir
        self.action = "CANCEL" # NOW, LATER, CANCEL
        self.file_name = os.path.basename(urllib.parse.urlparse(url).path) or "download"
        self._build()
        
        self.probe = ProbeThread(url, headers)
        self.probe.finished.connect(self._on_probe)
        self.probe.start()

    def _build(self):
        lay = QVBoxLayout(self)
        
        self.lbl_name = QLabel(f"<b>File:</b> Probing...")
        self.lbl_size = QLabel(f"<b>Size:</b> Probing...")
        self.lbl_url = QLabel(f"<b>URL:</b> {self.url[:60]}...")
        
        lay.addWidget(self.lbl_name)
        lay.addWidget(self.lbl_size)
        lay.addWidget(self.lbl_url)
        
        h = QHBoxLayout()
        h.addWidget(QLabel("Save to:"))
        self.path_edit = QLineEdit(self.save_dir)
        h.addWidget(self.path_edit)
        btn_brws = QPushButton("Browse")
        btn_brws.clicked.connect(lambda *_: self._browse())
        h.addWidget(btn_brws)
        lay.addLayout(h)
        
        btns = QGridLayout()
        btn_now = QPushButton("Extract Now")
        btn_now.clicked.connect(lambda *_: self._now())
        btn_later = QPushButton("Add to Contracts")
        btn_later.clicked.connect(lambda *_: self._later())
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        
        btns.addWidget(btn_now)
        btns.addWidget(btn_later)
        btns.addWidget(btn_cancel)
        lay.addLayout(btns)
        
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Select Directory", self.save_dir)
        if d:
            self.save_dir = d
            self.path_edit.setText(d)
            
    def _on_probe(self, info):
        self.file_name = info['name'] or self.file_name
        size_mb = info['size'] / (1024*1024)
        self.lbl_name.setText(f"<b>File:</b> {self.file_name}")
        self.lbl_size.setText(f"<b>Size:</b> {size_mb:.2f} MB")
        
    def _now(self):
        save_dir = self._validated_save_dir()
        if save_dir is None:
            return
        self.action = "NOW"
        self.save_dir = save_dir
        self.accept()
        
    def _later(self):
        save_dir = self._validated_save_dir()
        if save_dir is None:
            return
        self.action = "LATER"
        self.save_dir = save_dir
        self.accept()

    def _validated_save_dir(self):
        from PySide6.QtWidgets import QMessageBox
        path = os.path.abspath(os.path.expanduser(self.path_edit.text().strip()))
        if not os.path.isdir(path):
            QMessageBox.warning(
                self, "Invalid Download Folder",
                f"Choose an existing folder before adding this download:\n{path}",
            )
            self.path_edit.setFocus()
            return None
        return path

class AddUrlsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New Extraction · ANIMUSVAULT")
        self.setMinimumSize(650, 560)
        self.urls, self.cloudflare_mode, self.quality = [], False, "best"
        self.checksum, self.checksum_algo = "", "sha256"
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.setContentsMargins(20,20,20,20)
        top = QHBoxLayout()
        lbl = QLabel("TARGETS · Paste links, one per line:")
        lbl.setStyleSheet(f"font-size:11px;font-weight:600;color:{"#A5A2A3"};text-transform:uppercase;")
        top.addWidget(lbl)
        top.addStretch()
        clip_btn = QPushButton(" Paste")
        clip_btn.clicked.connect(lambda *_: self._paste_clipboard())
        top.addWidget(clip_btn)
        load_btn = QPushButton(" Load File / Torrent")
        load_btn.clicked.connect(lambda *_: self._load_file())
        top.addWidget(load_btn)
        lay.addLayout(top)
        self._text = QTextEdit()
        self._text.setPlaceholderText(
            "Paste a video, image, audio, playlist, document, or file link here…\n"
            "https://youtube.com/watch?v=…")
        self._text.setMinimumHeight(200)
        self._text.textChanged.connect(self._update_preview)
        lay.addWidget(self._text)
        opts = QHBoxLayout()
        self._cf = QCheckBox(" Cloudflare/CAPTCHA mode")
        opts.addWidget(self._cf)
        opts.addStretch()
        opts.addWidget(QLabel("ARSENAL · Format / quality:"))
        self._qual = QComboBox()
        self._qual.addItems(["best",_tr("1080p"),_tr("720p"),"480p",_tr("Audio Only")])
        opts.addWidget(self._qual)
        lay.addLayout(opts)
        self._info = QLabel("Paste a link to see what ANIMUSVAULT detected.")
        self._info.setWordWrap(True)
        self._info.setStyleSheet("font-size:11px;")
        lay.addWidget(self._info)

        # P0-E: optional expected checksum (applies when a single URL is added)
        chk_row = QHBoxLayout()
        chk_row.addWidget(QLabel("Expected checksum (optional):"))
        self._checksum_edit = QLineEdit()
        self._checksum_edit.setPlaceholderText("Leave empty to skip verification")
        chk_row.addWidget(self._checksum_edit, stretch=1)
        self._checksum_algo = QComboBox()
        self._checksum_algo.addItems(["SHA-256", "SHA-1", "MD5"])
        chk_row.addWidget(self._checksum_algo)
        lay.addLayout(chk_row)

        btns = QHBoxLayout()
        btns.addStretch()
        c = QPushButton(_tr("Cancel")); c.clicked.connect(self.reject); btns.addWidget(c)
        self.add_button = QPushButton(" Add to Queue")
        set_fluent_property(self.add_button, "fluentAppearance", "primary")
        self.add_button.clicked.connect(lambda *_: self._accept())
        btns.addWidget(self.add_button)
        lay.addLayout(btns)
        self._update_preview()

    def _update_preview(self):
        """Show detected targets as soon as the user pastes or edits a link."""
        from discovery.input import InputKind, normalize_input

        entries = normalize_input(self._text.toPlainText())
        self.add_button.setEnabled(bool(entries))
        if not entries:
            self._info.setText("No supported link detected yet. Paste a video, playlist, or file URL.")
            self._info.setStyleSheet("color: #A5A2A3; font-size:11px;")
            return

        if len(entries) == 1 and entries[0].kind == InputKind.MEDIA_URL:
            from sharepoint import is_sharepoint_video_url
            single_url = entries[0].url
            if is_sharepoint_video_url(single_url):
                self._info.setText(
                    "SharePoint / Stream video detected · ready to extract with your browser session."
                )
            elif "youtube." in single_url.lower() or "youtu.be" in single_url.lower():
                self._info.setText("YouTube video detected · ready to add to the download queue.")
            else:
                self._info.setText(
                    "Video / audio link detected · ready to inspect formats and download."
                )
        elif len(entries) == 1 and entries[0].kind == InputKind.PLAYLIST_URL:
            self._info.setText(
                "Playlist detected · add it to open the video picker with the original order."
            )
        else:
            labels = {
                InputKind.DIRECT_URL: "direct file",
                InputKind.WEBPAGE_URL: "web page",
                InputKind.MEDIA_URL: "video/audio target",
                InputKind.PLAYLIST_URL: "playlist",
                InputKind.MAGNET: "magnet link",
                InputKind.TORRENT_FILE: "torrent file",
                InputKind.METALINK_FILE: "Metalink file",
                InputKind.LOCAL_FILE: "local file",
            }
            kinds = {}
            for entry in entries:
                label = labels.get(entry.kind, entry.kind.replace("_", " "))
                kinds[label] = kinds.get(label, 0) + 1
            summary = " · ".join(f"{count} {label}" for label, count in kinds.items())
            self._info.setText(f"Detected: {summary} · ready to add to the download queue.")
        self._info.setStyleSheet("color: #F2757C; font-size:11px;")

    def _paste_clipboard(self):
        cb = QApplication.clipboard()
        if cb: self._text.setPlainText(cb.text())

    def _load_file(self):
        p, _ = QFileDialog.getOpenFileName(
            self,
            "Load URL List, Torrent, or Metalink",
            "",
            "Supported lists and containers (*.txt *.csv *.list *.torrent *.metalink *.meta4)",
        )
        if not p: return

        from PySide6.QtWidgets import QMessageBox

        try:
            file_size = os.path.getsize(p)
        except OSError as exc:
            QMessageBox.warning(self, "Could Not Read File", f"Could not inspect the selected file:\n{exc}")
            return
        max_import_bytes = 5 * 1024 * 1024
        if file_size > max_import_bytes:
            QMessageBox.warning(
                self,
                "File Is Too Large",
                "URL lists and local download containers are limited to 5 MiB.",
            )
            return

        suffix = os.path.splitext(p)[1].lower()
        if suffix in (".torrent", ".metalink", ".meta4"):
            # QUrl handles spaces and non-ASCII Windows paths correctly.
            file_url = QUrl.fromLocalFile(os.path.abspath(p)).toString()
            curr = self._text.toPlainText()
            self._text.setPlainText((curr + "\n" + file_url).strip())
            self._info.setText(f"Loaded {suffix[1:].upper()} file: {os.path.basename(p)}")
            return

        if suffix not in (".txt", ".csv", ".list"):
            QMessageBox.warning(
                self,
                "Unsupported File Type",
                "Choose a .txt, .csv, or .list URL file, a .torrent, or a Metalink file.",
            )
            return

        try:
            with open(p, "rb") as f:
                raw_content = f.read(max_import_bytes + 1)
        except OSError as exc:
            QMessageBox.warning(self, "Could Not Read File", f"Could not read the selected file:\n{exc}")
            return
        if len(raw_content) > max_import_bytes:
            QMessageBox.warning(self, "File Is Too Large", "The URL list is limited to 5 MiB.")
            return
        content = raw_content.decode("utf-8-sig", errors="replace")
        self._text.setPlainText(content)
        from discovery.input import normalize_input
        entries = normalize_input(content)
        self._info.setText(
            f"Loaded {len(entries)} supported target(s) from {os.path.basename(p)}"
            if entries else f"No supported links found in {os.path.basename(p)}"
        )
        if any("datanodes.to" in entry.url for entry in entries):
            self._cf.setChecked(True)
            self._info.setText(
                f"Loaded {len(entries)} target(s) · datanodes.to detected, CF mode ON"
            )

    def _accept(self):
        from discovery.input import normalize_input
        raw = self._text.toPlainText()
        # Section 4: normalize the whole pasted blob — URLs embedded in
        # arbitrary text, magnets and metalink files all get detected.
        self.entries = normalize_input(raw)
        self.urls = [e.url for e in self.entries]
        self.cloudflare_mode = self._cf.isChecked()
        qmap = {"best":"best",_tr("1080p"):"1080",_tr("720p"):"720","480p":"480",_tr("Audio Only"):"audio"}
        self.quality = qmap.get(self._qual.currentText(), "best")
        algo_map = {"SHA-256": "sha256", "SHA-1": "sha1", "MD5": "md5"}
        self.checksum_algo = algo_map.get(self._checksum_algo.currentText(), "sha256")
        self.checksum = self._checksum_edit.text().strip()
        warnings = []
        if self.checksum and len(self.urls) != 1:
            warnings.append("Checksum applies to a single URL only — it was ignored.")
            self.checksum = ""
        elif self.checksum:
            from integrity import normalize_checksum
            try:
                self.checksum = normalize_checksum(self.checksum, self.checksum_algo)
            except ValueError as exc:
                self._info.setText(f"Invalid checksum: {exc}")
                self._checksum_edit.setFocus()
                return
        if not self.cloudflare_mode and any("datanodes.to" in u for u in self.urls):
            self.cloudflare_mode = True
        if self.urls:
            # show the user what was detected
            kinds = {}
            for e in self.entries:
                kinds[e.kind] = kinds.get(e.kind, 0) + 1
            kind_labels = {
                "direct_url": "direct files", "webpage_url": "web pages",
                "media_url": "YouTube/video/audio targets", "playlist_url": "playlists",
                "magnet": "magnet links", "torrent_file": "torrent files",
                "metalink_file": "Metalink files", "local_file": "local files",
            }
            summary = " · ".join(
                f"{n} {kind_labels.get(k, k.replace('_', ' '))}"
                for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
            if warnings:
                summary += " — " + " ".join(warnings)
            self._info.setText(f"Detected: {summary} · added to the download queue.")
            self.accept()
        else:
            self._info.setText("No valid URLs found. Enter a URL or supported link and try again.")


class DuplicateDialog(QDialog):
    """P0-F: non-destructive duplicate decision. Never deletes the existing file."""

    DECISIONS = ("use_existing", "download_anyway", "rename", "cancel")

    def __init__(self, filepath, expected_size, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("File Already Exists"))
        self.setMinimumWidth(520)
        self.decision = "cancel"
        self.custom_name = None

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        name = os.path.basename(filepath)
        existing_size = os.path.getsize(filepath) if os.path.exists(filepath) else 0
        heading = (
            _tr("A file with the same name and size already exists.")
            if expected_size > 0 and existing_size == expected_size
            else _tr("A file with this name already exists.")
        )
        info = QLabel(
            f"<b>{html.escape(heading)}</b><br>"
            f"{_tr('Existing file')}: {html.escape(name)}<br>"
            f"{_tr('Size')}: {fmt_size(existing_size)}"
        )
        if expected_size > 0:
            info.setText(info.text() + f"<br>{_tr('Incoming size')}: {fmt_size(expected_size)}")
        info.setWordWrap(True)
        lay.addWidget(info)

        self.filepath = filepath
        self.path_label = QLabel()
        local_link = html.escape(QUrl.fromLocalFile(filepath).toString(), quote=True)
        self.path_label.setText(f'<a href="{local_link}">{html.escape(filepath)}</a>')
        self.path_label.setOpenExternalLinks(False)
        self.path_label.linkActivated.connect(lambda *_: self._open_existing_file())
        self.path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        self.path_label.setWordWrap(True)
        self.path_label.setObjectName("DuplicateFilePath")
        lay.addWidget(self.path_label)

        open_row = QHBoxLayout()
        self.open_existing = QPushButton(_tr("Open file to check it"))
        self.open_existing.setObjectName("DuplicateOpenFile")
        self.open_existing.clicked.connect(self._open_existing_file)
        open_row.addWidget(self.open_existing)
        open_row.addStretch(1)
        lay.addLayout(open_row)

        btns = QHBoxLayout()
        b_use = QPushButton(_tr("Use Existing"))
        b_use.clicked.connect(lambda: self._decide("use_existing"))
        b_anyway = QPushButton(_tr("Repair · Download Again"))
        b_anyway.clicked.connect(lambda: self._decide("download_anyway"))
        b_rename = QPushButton(_tr("Keep Both · Rename New File"))
        b_rename.clicked.connect(lambda *_: self._choose_name())
        b_cancel = QPushButton(_tr("Cancel"))
        b_cancel.clicked.connect(self.reject)
        for index, b in enumerate((b_use, b_anyway, b_rename, b_cancel)):
            b.setMinimumHeight(36)
            btns.addWidget(b, index // 2, index % 2)
        lay.addLayout(btns)

        note = QLabel(_tr(
            "The existing file is preserved. Repair downloads a fresh copy and keeps the old one as a .stale backup."
        ))
        note.setStyleSheet("color:#A5A2A3;font-size:11px;")
        note.setWordWrap(True)
        lay.addWidget(note)

    def _open_existing_file(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(self.filepath)):
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, _tr("Could not open file"), self.filepath)

    def _decide(self, decision):
        self.decision = decision
        self.accept()

    def _choose_name(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Choose Another Name", "New filename:")
        if ok and name.strip():
            self.custom_name = name.strip()
            self.decision = "rename"
            self.accept()


class DiscoveryDialog(QDialog):
    """Section 8: page-content selection UI. The user explicitly chooses
    what gets downloaded — nothing is silently fetched."""

    def __init__(self, discovery_result, parent=None):
        super().__init__(parent)
        from discovery.models import ResourceKind
        self._RK = ResourceKind
        self.result = discovery_result
        self.selected = []          # list[DiscoveredResource] chosen by the user
        self.setWindowTitle("Target Intel · Extractable Content")
        self.setMinimumSize(760, 540)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(10)

        downloadable = discovery_result.downloadable
        header = QLabel(f"<b>{discovery_result.page_title or discovery_result.page_url}</b>")
        header.setWordWrap(True)
        lay.addWidget(header)
        extra = len(discovery_result.resources) - len(downloadable)
        sub = QLabel(f"{len(downloadable)} extractable resources found"
                     + (f" · {extra} page links/embeds" if extra > 0 else ""))
        sub.setStyleSheet(f"color:{"#A5A2A3"};font-size:12px;")
        lay.addWidget(sub)

        # ---- filter bar ----
        filters = QHBoxLayout()
        b_all = QPushButton(_tr("Select All")); b_all.clicked.connect(lambda: self._set_all(True))
        b_none = QPushButton(_tr("Select None")); b_none.clicked.connect(lambda: self._set_all(False))
        filters.addWidget(b_all)
        filters.addWidget(b_none)
        for kind, label in ((ResourceKind.VIDEO, _tr("Videos")), (ResourceKind.AUDIO, _tr("Audio")),
                            (ResourceKind.DOCUMENT, _tr("Documents")), (ResourceKind.IMAGE, _tr("Images")),
                            (ResourceKind.ARCHIVE, _tr("Archives"))):
            if any(r.kind is kind for r in downloadable):
                b = QPushButton(label)
                b.clicked.connect(lambda _, k=kind: self._select_kind(k))
                filters.addWidget(b)
        filters.addStretch()
        lay.addLayout(filters)

        # ---- search filter (section 7) ----
        from PySide6.QtWidgets import QLineEdit as _QLE
        self._search = _QLE()
        self._search.setPlaceholderText("Filter targets by name, type, or domain…")
        self._search.textChanged.connect(self._apply_filter)
        lay.addWidget(self._search)

        # ---- resource list ----
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem
        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Name", "Type", "Size", "Source", "Found via"])
        self._tree.setRootIsDecorated(False)
        self._tree.setAlternatingRowColors(True)
        self._tree.setColumnWidth(0, 320)
        self._tree.itemSelectionChanged.connect(self._show_details)
        lay.addWidget(self._tree, 1)

        self._items = []
        for res in discovery_result.resources:
            if not res.kind.selectable and res.kind is not ResourceKind.WEBPAGE:
                continue
            size_str = fmt_size(res.size) if res.size else "—"
            type_str = res.kind.value.replace("_", " ").title()
            info = res.discovery_method
            if res.auth_required:
                info += " · login required"
            item = QTreeWidgetItem([res.name, type_str, size_str, res.source_domain, info])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            # webpages/embeds are visible but never pre-selected
            item.setCheckState(0, Qt.Checked if res.kind.selectable else Qt.Unchecked)
            item.setData(0, Qt.UserRole, res)
            self._tree.addTopLevelItem(item)
            self._items.append(item)
        if not self._items:
            note = QLabel("No extractable resources were detected on this target.")
            note.setStyleSheet(f"color:{"#A5A2A3"};")
            lay.insertWidget(3, note)

        # ---- details pane (why it was classified) ----
        self._details = QLabel("")
        self._details.setWordWrap(True)
        self._details.setStyleSheet(
            f"color:{"#A5A2A3"};font-size:11px;background-color:{"#121316"};"
            "border-radius:6px;padding:8px;")
        self._details.setMinimumHeight(52)
        lay.addWidget(self._details)

        # ---- buttons ----
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton(_tr("Cancel")); cancel.clicked.connect(self.reject)
        download = QPushButton(" Extract Selected")
        set_fluent_property(download, "fluentAppearance", "primary")
        download.clicked.connect(self._accept_selection)
        btns.addWidget(cancel)
        btns.addWidget(download)
        lay.addLayout(btns)

    def _set_all(self, checked: bool):
        state = Qt.Checked if checked else Qt.Unchecked
        for item in self._items:
            res = item.data(0, Qt.UserRole)
            if res.kind.selectable:
                item.setCheckState(0, state)

    def _apply_filter(self, text: str):
        """Hide rows that don't match the search text (name/type/domain)."""
        t = (text or "").strip().lower()
        for item in self._items:
            if not t:
                item.setHidden(False)
                continue
            res = item.data(0, Qt.UserRole)
            haystack = " ".join([res.name, res.kind.value,
                                  res.source_domain]).lower()
            item.setHidden(t not in haystack)

    def _select_kind(self, kind):
        for item in self._items:
            res = item.data(0, Qt.UserRole)
            if res.kind.selectable:
                item.setCheckState(0, Qt.Checked if res.kind is kind else Qt.Unchecked)

    def _show_details(self):
        items = self._tree.selectedItems()
        if not items:
            self._details.setText("")
            return
        res = items[0].data(0, Qt.UserRole)
        conf = res.confidence.value if hasattr(res.confidence, "value") else str(res.confidence)
        lines = [
            f"<b>{res.name}</b> — {res.url}",
            f"Classified as <b>{res.kind.value}</b> (confidence: {conf}; {res.detail or 'no details'}).",
            f"Discovered via: {res.discovery_method or 'unknown'} · Domain: {res.source_domain}",
        ]
        if res.auth_required:
            lines.append("Authentication appears to be required for this resource.")
        if not res.directly_downloadable:
            lines.append("This may not be directly downloadable in its current form.")
        if res.formats:
            lines.append("Alternate formats/URLs: " + ", ".join(l for l, _ in res.formats))
        self._details.setText("<br>".join(lines))

    def _accept_selection(self):
        self.selected = []
        for item in self._items:
            if item.checkState(0) == Qt.Checked:
                res = item.data(0, Qt.UserRole)
                if res.kind.selectable:
                    self.selected.append(res)
        if self.selected:
            self.accept()
        else:
            self.reject()


class PlaylistSelectionDialog(QDialog):
    """Let users choose playlist videos while showing their original positions."""

    def __init__(self, playlist, parent=None):
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

        super().__init__(parent)
        self.playlist = playlist
        self.selected = []
        self._rows = []
        self.setWindowTitle("Playlist · Select Videos")
        self.setMinimumSize(720, 540)
        self.resize(860, 640)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        title = QLabel(playlist.metadata.get("title") or playlist.filename or "Playlist")
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setStyleSheet("font-size:18px;font-weight:700;color:#F3F2EF;")
        title.setWordWrap(True)
        layout.addWidget(title)

        subtitle = QLabel(
            f"{len(playlist.playlist_items)} videos · Original playlist order is kept in the filenames."
        )
        subtitle.setStyleSheet("font-size:11px;color:#A09FA1;")
        layout.addWidget(subtitle)

        controls = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search playlist videos…")
        self.search.textChanged.connect(self._filter_rows)
        controls.addWidget(self.search, 1)

        select_all = QPushButton("Select All")
        select_all.clicked.connect(lambda: self._set_all(True))
        select_none = QPushButton("Select None")
        select_none.clicked.connect(lambda: self._set_all(False))
        controls.addWidget(select_all)
        controls.addWidget(select_none)
        layout.addLayout(controls)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["#", "Video", "Duration"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, 64)
        self.tree.setColumnWidth(1, 590)
        self.tree.setColumnWidth(2, 90)
        self.tree.setStyleSheet(
            "QTreeWidget { border:1px solid #35363D; border-radius:8px; }"
            "QTreeWidget::item { min-height:30px; padding:3px; }"
            "QHeaderView::section { padding:7px; border:0; border-bottom:1px solid #35363D; }"
        )
        for video in playlist.playlist_items:
            metadata = getattr(video, "metadata", {}) or {}
            try:
                index = max(1, int(metadata.get("playlist_index", len(self._rows) + 1)))
            except (TypeError, ValueError):
                index = len(self._rows) + 1
            name = metadata.get("title") or os.path.splitext(video.filename or "Video")[0]
            duration = self._format_duration(metadata.get("duration"))
            row = QTreeWidgetItem([f"{index:02d}", str(name), duration])
            row.setFlags(row.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            row.setCheckState(0, Qt.Unchecked)
            row.setData(0, Qt.UserRole, video)
            row.setData(0, Qt.UserRole + 1, index)
            self.tree.addTopLevelItem(row)
            self._rows.append(row)
        self.tree.itemChanged.connect(self._update_selection_count)
        layout.addWidget(self.tree, 1)

        footer = QHBoxLayout()
        self.selection_label = QLabel("0 videos selected")
        self.selection_label.setStyleSheet("font-size:11px;color:#A09FA1;")
        footer.addWidget(self.selection_label)
        footer.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.download_button = QPushButton("Add Selected to Contracts")
        set_fluent_property(self.download_button, "fluentAppearance", "primary")
        self.download_button.setEnabled(False)
        self.download_button.clicked.connect(self._accept_selection)
        footer.addWidget(cancel)
        footer.addWidget(self.download_button)
        layout.addLayout(footer)

    @staticmethod
    def _format_duration(seconds):
        try:
            total = max(0, int(float(seconds)))
        except (TypeError, ValueError):
            return "—"
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"

    def _set_all(self, checked):
        state = Qt.Checked if checked else Qt.Unchecked
        for row in self._rows:
            row.setCheckState(0, state)

    def _filter_rows(self, text):
        query = (text or "").strip().casefold()
        for row in self._rows:
            row.setHidden(bool(query) and query not in f"{row.text(0)} {row.text(1)}".casefold())

    def _update_selection_count(self, *_args):
        count = sum(row.checkState(0) == Qt.Checked for row in self._rows)
        self.selection_label.setText(f"{count} of {len(self._rows)} videos selected")
        self.download_button.setEnabled(count > 0)

    def _accept_selection(self):
        self.selected = [
            row.data(0, Qt.UserRole)
            for row in self._rows
            if row.checkState(0) == Qt.Checked
        ]
        self.selected.sort(key=self._playlist_index)
        if self.selected:
            self.accept()

    @staticmethod
    def _playlist_index(video):
        try:
            return max(1, int((getattr(video, "metadata", {}) or {}).get("playlist_index", 1)))
        except (TypeError, ValueError):
            return 1


class PlaylistQualityDialog(QDialog):
    """Choose one shared playlist quality or a format for every video."""

    QUALITY_CAPS = (2160, 1440, 1080, 720, 480, 360, 240)

    def __init__(self, items, playlist_title="Playlist", parent=None):
        from video_formats import build_video_format_choices, find_ffmpeg

        super().__init__(parent)
        self.items = list(items)
        self.selections = []
        ffmpeg_available = find_ffmpeg() is not None
        for item in self.items:
            item["choices"] = build_video_format_choices(
                (getattr(item["result"], "metadata", {}) or {}).get("formats") or [],
                ffmpeg_available=ffmpeg_available,
            )

        self.setWindowTitle(_tr("Playlist · Quality and Size"))
        self.setMinimumSize(780, 570)
        self.resize(920, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)

        heading = QLabel(str(playlist_title))
        heading.setObjectName("DialogHeading")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        intro = QLabel(_tr(
            "Choose one quality for the whole playlist, or set a separate quality for each selected video."
        ))
        intro.setWordWrap(True)
        intro.setObjectName("DialogSubheading")
        layout.addWidget(intro)

        self.same_quality = QRadioButton(_tr("Same quality for every video"))
        self.per_video_quality = QRadioButton(_tr("Choose quality separately for each video"))
        self.same_quality.setChecked(True)
        layout.addWidget(self.same_quality)

        self.shared_combo = QComboBox()
        self.shared_combo.setObjectName("PlaylistSharedQuality")
        self.shared_details = QLabel()
        self.shared_details.setWordWrap(True)
        self.shared_details.setObjectName("VideoFormatDetails")
        self._shared_choices = self._build_shared_choices()
        for shared in self._shared_choices:
            self.shared_combo.addItem(shared["label"], shared)
        shared_box = QVBoxLayout()
        shared_box.setContentsMargins(24, 0, 0, 4)
        shared_box.addWidget(self.shared_combo)
        shared_box.addWidget(self.shared_details)
        layout.addLayout(shared_box)

        layout.addWidget(self.per_video_quality)
        self.per_video_table = QTableWidget(len(self.items), 4)
        self.per_video_table.setObjectName("PlaylistQualityTable")
        self.per_video_table.setHorizontalHeaderLabels(
            [_tr("#"), _tr("Video"), _tr("Quality"), _tr("Estimated size")]
        )
        self.per_video_table.verticalHeader().setVisible(False)
        self.per_video_table.setAlternatingRowColors(True)
        self.per_video_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.per_video_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.per_video_table.setColumnWidth(0, 48)
        self.per_video_table.setColumnWidth(1, 300)
        self.per_video_table.setColumnWidth(2, 260)
        self.per_video_table.horizontalHeader().setStretchLastSection(True)
        self._row_combos = []
        for row_index, item in enumerate(self.items):
            video = item["result"]
            title = (getattr(video, "metadata", {}) or {}).get("title") or video.filename
            index_item = QTableWidgetItem(str(item["index"]))
            index_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            title_item = QTableWidgetItem(str(title or _tr("Video")))
            title_item.setToolTip(str(title or ""))
            self.per_video_table.setItem(row_index, 0, index_item)
            self.per_video_table.setItem(row_index, 1, title_item)

            combo = QComboBox()
            combo.setObjectName("PlaylistVideoQuality")
            for choice in item["choices"]:
                combo.addItem(choice["label"], choice)
                combo.setItemData(combo.count() - 1, choice.get("details", ""), Qt.ItemDataRole.ToolTipRole)
            combo.currentIndexChanged.connect(self._update_estimates)
            self._row_combos.append(combo)
            self.per_video_table.setCellWidget(row_index, 2, combo)
            size_cell = QTableWidgetItem()
            size_cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.per_video_table.setItem(row_index, 3, size_cell)
        layout.addWidget(self.per_video_table, 1)

        self.total_estimate = QLabel()
        self.total_estimate.setObjectName("PlaylistTotalEstimate")
        layout.addWidget(self.total_estimate)
        self.same_quality.toggled.connect(self._update_mode)
        self.per_video_quality.toggled.connect(self._update_mode)
        self.shared_combo.currentIndexChanged.connect(self._update_estimates)
        self._update_mode()
        self._update_estimates()

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = QPushButton(_tr("Cancel"))
        cancel.clicked.connect(self.reject)
        accept = QPushButton(_tr("Add selected videos to queue"))
        accept.setObjectName("PlaylistQualityAccept")
        set_fluent_property(accept, "fluentAppearance", "primary")
        accept.clicked.connect(self._accept_selection)
        footer.addWidget(cancel)
        footer.addWidget(accept)
        layout.addLayout(footer)

    @staticmethod
    def _choice_size(item, choice):
        try:
            size = max(0, int(choice.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
        if not size and choice.get("label") == "Best available":
            try:
                size = max(0, int(getattr(item["result"], "size", 0) or 0))
            except (TypeError, ValueError):
                size = 0
        return size

    def _build_shared_choices(self):
        if not self.items:
            return []
        best_formats = [item["choices"][0] for item in self.items]
        best_sizes = [self._choice_size(item, choice) for item, choice in zip(self.items, best_formats)]
        shared = [{
            "label": _tr("Best available · mixed resolutions · {size}").format(
                size=self._estimate_label(best_sizes)
            ),
            "formats": best_formats,
            "sizes": best_sizes,
        }]
        seen_signatures = {tuple(choice.get("selector", "") for choice in best_formats)}
        available_caps = set(self.QUALITY_CAPS)
        for item in self.items:
            available_caps.update(
                int(choice.get("height") or 0)
                for choice in item["choices"]
                if int(choice.get("height") or 0) > 0
            )
        for cap in sorted(available_caps, reverse=True):
            selected = []
            sizes = []
            for item in self.items:
                candidates = [
                    choice for choice in item["choices"]
                    if int(choice.get("height") or 0) > 0
                    and int(choice.get("height") or 0) <= cap
                ]
                if not candidates:
                    break
                choice = max(candidates, key=lambda row: (row.get("height", 0), row.get("fps", 0)))
                selected.append(choice)
                sizes.append(self._choice_size(item, choice))
            if len(selected) == len(self.items):
                signature = tuple(choice.get("selector", "") for choice in selected)
                if signature in seen_signatures:
                    continue
                seen_signatures.add(signature)
                effective_cap = max(int(choice.get("height") or 0) for choice in selected)
                shared.append({
                    "label": _tr("Up to {height}p · {size}").format(
                        height=effective_cap, size=self._estimate_label(sizes)
                    ),
                    "formats": selected,
                    "sizes": sizes,
                })
        return shared

    @staticmethod
    def _estimate_label(sizes):
        known = [size for size in sizes if size > 0]
        unknown = len(sizes) - len(known)
        if not known:
            return _tr("Size unknown")
        estimate = fmt_size(sum(known))
        return f"~{estimate}" + (f" + {unknown} {_tr('unknown')}" if unknown else "")

    def _update_mode(self, *_args):
        shared = self.same_quality.isChecked()
        self.shared_combo.setVisible(shared)
        self.shared_details.setVisible(shared)
        self.per_video_table.setVisible(not shared)
        self._update_estimates()

    def _update_estimates(self, *_args):
        row_sizes = []
        for row, (item, combo) in enumerate(zip(self.items, self._row_combos)):
            choice = combo.currentData()
            size = self._choice_size(item, choice) if isinstance(choice, dict) else 0
            row_sizes.append(size)
            cell = self.per_video_table.item(row, 3)
            cell.setText(f"~{fmt_size(size)}" if size else _tr("Unknown"))

        if self.same_quality.isChecked():
            shared = self.shared_combo.currentData()
            sizes = shared.get("sizes", []) if isinstance(shared, dict) else []
            self.shared_details.setText(_tr("Estimated playlist size: {size}").format(
                size=self._estimate_label(sizes)
            ))
            self.total_estimate.setText(self.shared_details.text())
        else:
            total = self._estimate_label(row_sizes)
            self.total_estimate.setText(
                _tr("Estimated total for {count} videos: {size}").format(
                    count=len(row_sizes), size=total
                )
            )

    @staticmethod
    def _quality_name(choice):
        if choice.get("audio_only"):
            return "audio"
        return str(choice.get("height") or "best")

    def _accept_selection(self):
        self.selections = []
        shared = self.shared_combo.currentData() if self.same_quality.isChecked() else None
        for index, item in enumerate(self.items):
            choice = shared["formats"][index] if shared else self._row_combos[index].currentData()
            if not isinstance(choice, dict):
                continue
            self.selections.append({
                "item": item,
                "choice": dict(choice),
                "quality": self._quality_name(choice),
                "size": self._choice_size(item, choice),
            })
        if self.selections:
            self.accept()


class DiskSpaceDialog(QDialog):
    """Ask before a known download size exceeds the selected volume's free space."""

    def __init__(self, filename, size_bytes, free_bytes, save_dir, parent=None):
        super().__init__(parent)
        self.setWindowTitle(_tr("Not enough free space"))
        self.setMinimumWidth(520)
        self.selection = {"action": "cancel", "save_dir": save_dir, "allow_insufficient": False}
        self.size_bytes = max(0, int(size_bytes or 0))
        self.filename = str(filename or _tr("Download"))
        self.save_dir = os.path.abspath(save_dir)
        self.free_bytes = max(0, int(free_bytes or 0))

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        heading = QLabel(_tr("This download is larger than the available space"))
        heading.setObjectName("DialogHeading")
        layout.addWidget(heading)
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        self.path_label = QLabel()
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setWordWrap(True)
        self.path_label.setObjectName("DiskSpacePath")
        layout.addWidget(self.path_label)
        self._update_space_text(self.filename)

        buttons = QGridLayout()
        browse = QPushButton(_tr("Choose another folder"))
        browse.clicked.connect(self._browse)
        continue_anyway = QPushButton(_tr("Download anyway"))
        continue_anyway.clicked.connect(self._continue_anyway)
        later = QPushButton(_tr("Add to Later"))
        later.clicked.connect(self._add_to_later)
        cancel = QPushButton(_tr("Cancel"))
        cancel.clicked.connect(self.reject)
        for row, button in enumerate((browse, continue_anyway, later, cancel)):
            button.setMinimumHeight(36)
            buttons.addWidget(button, row // 2, row % 2)
        layout.addLayout(buttons)

    def _update_space_text(self, filename):
        self.info.setText(
            f"<b>{html.escape(filename)}</b><br>"
            f"{_tr('Estimated size')}: {fmt_size(self.size_bytes)}<br>"
            f"{_tr('Available')}: {fmt_size(self.free_bytes)}"
        )
        self.path_label.setText(self.save_dir)

    def _browse(self):
        directory = QFileDialog.getExistingDirectory(
            self, _tr("Choose a download folder"), self.save_dir
        )
        if not directory:
            return
        self.save_dir = os.path.abspath(directory)
        try:
            self.free_bytes = shutil.disk_usage(self.save_dir).free
        except OSError:
            self.free_bytes = 0
        self._update_space_text(self.filename)
        if self.free_bytes >= self.size_bytes:
            self.selection = {"action": "download", "save_dir": self.save_dir,
                              "allow_insufficient": False}
            self.accept()

    def _continue_anyway(self):
        self.selection = {"action": "download", "save_dir": self.save_dir,
                          "allow_insufficient": True}
        self.accept()

    def _add_to_later(self):
        self.selection = {"action": "later", "save_dir": self.save_dir,
                          "allow_insufficient": False}
        self.accept()


class VideoFormatDialog(QDialog):
    """Choose an actual yt-dlp source format before a video is queued."""

    def __init__(self, result, default_quality="ask", save_dir="", parent=None):
        super().__init__(parent)
        from video_formats import build_video_format_choices, find_ffmpeg, preferred_choice_index

        self.resolved_result = result
        self.save_dir = save_dir
        self.selection = None
        metadata = getattr(result, "metadata", {}) or {}
        self._choices = build_video_format_choices(
            metadata.get("formats") or [], ffmpeg_available=find_ffmpeg() is not None
        )
        self.setWindowTitle(_tr("Choose Video Format · ANIMUSVAULT"))
        self.setMinimumSize(680, 600)
        self.resize(760, 700)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)

        heading = QLabel(_tr("Choose a format"))
        heading.setObjectName("DialogHeading")
        layout.addWidget(heading)

        preview = QFrame()
        preview.setObjectName("VideoPreviewCard")
        preview_layout = QHBoxLayout(preview)
        preview_layout.setContentsMargins(12, 12, 14, 12)
        preview_layout.setSpacing(14)
        self.thumbnail = QLabel(_tr("VIDEO PREVIEW"))
        self.thumbnail.setObjectName("VideoThumbnail")
        self.thumbnail.setAlignment(Qt.AlignCenter)
        self.thumbnail.setFixedSize(176, 99)
        preview_layout.addWidget(self.thumbnail, 0, Qt.AlignTop)

        info_layout = QVBoxLayout()
        info_layout.setSpacing(5)
        self.title_label = QLabel(str(metadata.get("title") or result.filename or _tr("Video")))
        self.title_label.setObjectName("VideoTitle")
        self.title_label.setWordWrap(True)
        info_layout.addWidget(self.title_label)
        uploader = str(metadata.get("channel") or metadata.get("uploader") or _tr("Unknown channel"))
        self.channel_label = QLabel(uploader)
        self.channel_label.setObjectName("VideoMetadata")
        info_layout.addWidget(self.channel_label)
        duration = self._format_duration(metadata.get("duration"))
        self.duration_label = QLabel(f"{_tr('Duration')}: {duration}")
        self.duration_label.setObjectName("VideoMetadata")
        info_layout.addWidget(self.duration_label)
        from integrity import redact_url
        self.source_label = QLabel(redact_url(result.original_url))
        self.source_label.setObjectName("VideoSource")
        self.source_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.source_label.setWordWrap(True)
        info_layout.addWidget(self.source_label)
        info_layout.addStretch(1)
        preview_layout.addLayout(info_layout, 1)
        layout.addWidget(preview)

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(9)
        form.addWidget(QLabel(_tr("Available source formats")), 0, 0)
        self.format_combo = QComboBox()
        self.format_combo.setObjectName("VideoFormatCombo")
        for choice in self._choices:
            self.format_combo.addItem(choice["label"], choice)
        form.addWidget(self.format_combo, 0, 1)

        self.format_details = QLabel()
        self.format_details.setObjectName("VideoFormatDetails")
        self.format_details.setWordWrap(True)
        form.addWidget(self.format_details, 1, 1)

        form.addWidget(QLabel(_tr("Save folder")), 2, 0)
        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit(save_dir)
        self.folder_edit.setReadOnly(True)
        self.folder_edit.setToolTip(save_dir)
        folder_row.addWidget(self.folder_edit, 1)
        browse = QPushButton(_tr("Browse"))
        browse.clicked.connect(self._browse_folder)
        folder_row.addWidget(browse)
        form.addLayout(folder_row, 2, 1)

        form.addWidget(QLabel(_tr("Custom filename (optional)")), 3, 0)
        self.filename_edit = QLineEdit()
        self.filename_edit.setPlaceholderText(_tr("Use the video title"))
        self.filename_edit.setMaxLength(160)
        form.addWidget(self.filename_edit, 3, 1)

        form.addWidget(QLabel(_tr("Convert audio (optional)")), 4, 0)
        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItem(_tr("Keep original format"), "")
        self.audio_format_combo.addItem("MP3 (320 kbps)", "mp3")
        self.audio_format_combo.addItem("M4A (AAC)", "m4a")
        self.audio_format_combo.addItem("FLAC (Lossless)", "flac")
        form.addWidget(self.audio_format_combo, 4, 1)

        form.addWidget(QLabel(_tr("Subtitles")), 5, 0)
        self.subtitles_combo = QComboBox()
        self.subtitles_combo.addItem(_tr("None"), "")
        self.subtitles_combo.addItem(_tr("Arabic + English (embed)"), "ar,en")
        self.subtitles_combo.addItem(_tr("All available"), "all")
        form.addWidget(self.subtitles_combo, 5, 1)

        self.embed_metadata_cb = QCheckBox(_tr("Embed thumbnail & metadata tags (requires FFmpeg)"))
        form.addWidget(self.embed_metadata_cb, 6, 1)

        from video_formats import format_timecode
        self._video_duration = None
        try:
            raw_dur = float(metadata.get("duration") or 0)
            if raw_dur > 0:
                self._video_duration = raw_dur
        except (TypeError, ValueError):
            self._video_duration = None
        self._ffmpeg_available = find_ffmpeg() is not None

        self.trim_enabled_cb = QCheckBox(_tr("Download only a section (requires FFmpeg)"))
        self.trim_enabled_cb.setEnabled(self._ffmpeg_available)
        self.trim_enabled_cb.toggled.connect(self._update_trim_controls)
        form.addWidget(QLabel(_tr("Trim video")), 7, 0)
        form.addWidget(self.trim_enabled_cb, 7, 1)

        trim_row = QHBoxLayout()
        trim_row.setSpacing(8)
        self.clip_start_edit = QLineEdit()
        self.clip_start_edit.setPlaceholderText("00:00")
        self.clip_start_edit.setMaxLength(12)
        self.clip_start_edit.textChanged.connect(self._update_trim_controls)
        self.clip_end_edit = QLineEdit()
        self.clip_end_edit.setPlaceholderText(
            format_timecode(self._video_duration) if self._video_duration else "MM:SS or HH:MM:SS"
        )
        self.clip_end_edit.setMaxLength(12)
        self.clip_end_edit.textChanged.connect(self._update_trim_controls)
        trim_row.addWidget(QLabel(_tr("From")))
        trim_row.addWidget(self.clip_start_edit, 1)
        trim_row.addWidget(QLabel(_tr("To")))
        trim_row.addWidget(self.clip_end_edit, 1)
        form.addLayout(trim_row, 8, 1)

        self.exact_cut_cb = QCheckBox(_tr("Frame-accurate cut (re-encodes around cut points)"))
        self.exact_cut_cb.setChecked(True)
        form.addWidget(self.exact_cut_cb, 9, 1)

        self.trim_status_label = QLabel()
        self.trim_status_label.setObjectName("VideoFormatHint")
        self.trim_status_label.setWordWrap(True)
        form.addWidget(self.trim_status_label, 10, 1)
        layout.addLayout(form)

        self._hint = QLabel()
        self._hint.setObjectName("VideoFormatHint")
        self._hint.setWordWrap(True)
        layout.addWidget(self._hint)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = QPushButton(_tr("Cancel"))
        cancel.clicked.connect(self.reject)
        self.download_button = QPushButton(_tr("Add to queue"))
        self.download_button.setObjectName("VideoDownloadButton")
        set_fluent_property(self.download_button, "fluentAppearance", "primary")
        self.download_button.clicked.connect(self._accept_selection)
        footer.addWidget(cancel)
        footer.addWidget(self.download_button)
        layout.addLayout(footer)

        index = preferred_choice_index(self._choices, str(default_quality or "ask"))
        self.format_combo.setCurrentIndex(index)
        self.format_combo.currentIndexChanged.connect(self._update_choice)
        self._update_choice()
        self._update_trim_controls()
        self._load_thumbnail(str(metadata.get("thumbnail") or ""))

    @staticmethod
    def _format_duration(seconds):
        try:
            total = max(0, int(float(seconds)))
        except (TypeError, ValueError):
            return "—"
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"

    def _load_thumbnail(self, url):
        from urllib.parse import urlsplit
        try:
            parsed = urlsplit(url)
            if parsed.scheme.lower() != "https" or not parsed.hostname:
                return
        except ValueError:
            return
        self._thumbnail_manager = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        self._thumbnail_reply = self._thumbnail_manager.get(request)
        self._thumbnail_reply.downloadProgress.connect(self._limit_thumbnail_size)
        self._thumbnail_reply.finished.connect(self._thumbnail_loaded)

    def _limit_thumbnail_size(self, received, _total):
        if received > 2 * 1024 * 1024 and getattr(self, "_thumbnail_reply", None):
            self._thumbnail_reply.abort()

    def _thumbnail_loaded(self):
        reply = getattr(self, "_thumbnail_reply", None)
        self._thumbnail_reply = None
        if reply is None:
            return
        try:
            if reply.error() or reply.bytesAvailable() > 2 * 1024 * 1024:
                return
            data = bytes(reply.readAll())
        finally:
            reply.deleteLater()
        if not data or len(data) > 2 * 1024 * 1024:
            return
        buffer = QBuffer(self)
        buffer.setData(data)
        if not buffer.open(QIODevice.ReadOnly):
            buffer.deleteLater()
            return
        reader = QImageReader(buffer)
        size = reader.size()
        if not size.isValid() or size.width() <= 0 or size.height() <= 0 or size.width() * size.height() > 16_000_000:
            buffer.close()
            buffer.deleteLater()
            return
        reader.setScaledSize(QSize(352, 198))
        image = reader.read()
        buffer.close()
        buffer.deleteLater()
        if not image.isNull():
            pixmap = QPixmap.fromImage(image).scaled(
                self.thumbnail.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            self.thumbnail.setPixmap(pixmap)
            self.thumbnail.setText("")

    def _update_choice(self, *_args):
        choice = self.format_combo.currentData()
        self.download_button.setEnabled(isinstance(choice, dict) and bool(self.folder_edit.text().strip()))
        self.format_details.setText(choice["details"] if isinstance(choice, dict) else _tr("Choose a format to continue."))

    def _update_trim_controls(self, *_args):
        enabled = self._ffmpeg_available and self.trim_enabled_cb.isChecked()
        self.clip_start_edit.setEnabled(enabled)
        self.clip_end_edit.setEnabled(enabled)
        self.exact_cut_cb.setEnabled(enabled)
        if not self._ffmpeg_available:
            self.trim_status_label.setText(_tr("Install FFmpeg to enable video trimming."))
            self.trim_status_label.setStyleSheet("")
            return
        if not enabled:
            if self._video_duration:
                from video_formats import format_timecode
                self.trim_status_label.setText(
                    f"{_tr('Full video')}: {format_timecode(self._video_duration)}"
                )
            else:
                self.trim_status_label.setText("")
            self.trim_status_label.setStyleSheet("")
            return
        from video_formats import validate_clip_range, format_timecode
        start, end, err = validate_clip_range(
            self.clip_start_edit.text(),
            self.clip_end_edit.text(),
            duration=self._video_duration,
        )
        if err:
            self.trim_status_label.setText(err)
            self.trim_status_label.setStyleSheet("color: #FF8892;")
            return
        eff_start = start if start is not None else 0.0
        eff_end = end if end is not None else self._video_duration
        if eff_end is not None:
            self.trim_status_label.setText(
                f"{_tr('Selected clip')}: {format_timecode(eff_start)} → {format_timecode(eff_end)} "
                f"({format_timecode(eff_end - eff_start)})"
            )
        else:
            self.trim_status_label.setText(
                f"{_tr('Selected clip')}: {format_timecode(eff_start)} → {_tr('end')}"
            )
        self.trim_status_label.setStyleSheet("color: #6EE7A0;")

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, _tr("Select Download Folder"), self.folder_edit.text())
        if folder:
            self.save_dir = folder
            self.folder_edit.setText(folder)
            self.folder_edit.setToolTip(folder)
            self._update_choice()

    def _accept_selection(self):
        from PySide6.QtWidgets import QMessageBox
        from downloader import _sanitize_filename

        choice = self.format_combo.currentData()
        folder = os.path.abspath(os.path.expanduser(self.folder_edit.text().strip()))
        if not isinstance(choice, dict):
            return
        if not os.path.isdir(folder):
            QMessageBox.warning(self, _tr("Invalid Download Folder"), _tr("Choose an existing folder."))
            return
        custom_name = self.filename_edit.text().strip()
        output_template = None
        filename = self.resolved_result.filename
        if custom_name:
            if any(char in custom_name for char in '/\\:<>|"*?%') or custom_name in (".", ".."):
                QMessageBox.warning(self, _tr("Invalid Filename"), _tr("Use a filename without path separators or format tokens."))
                self.filename_edit.setFocus()
                return
            custom_name = _sanitize_filename(custom_name)
            if not custom_name or len(custom_name) > 160:
                QMessageBox.warning(self, _tr("Invalid Filename"), _tr("Enter a shorter valid filename."))
                self.filename_edit.setFocus()
                return
            output_template = f"{custom_name}.%(ext)s"
            extension = choice.get("ext") or "mp4"
            filename = f"{custom_name}.{extension}"

        clip_start = None
        clip_end = None
        exact_cut = True
        if self.trim_enabled_cb.isChecked():
            from video_formats import validate_clip_range, format_timecode_filename
            clip_start, clip_end, trim_err = validate_clip_range(
                self.clip_start_edit.text(),
                self.clip_end_edit.text(),
                duration=self._video_duration,
            )
            if trim_err:
                QMessageBox.warning(self, _tr("Invalid Trim Range"), trim_err)
                return
            exact_cut = self.exact_cut_cb.isChecked()
            s_tag = format_timecode_filename(clip_start if clip_start is not None else 0.0)
            e_tag = format_timecode_filename(clip_end) if clip_end is not None else "end"
            clip_suffix = f" [{s_tag}_to_{e_tag}]"
            stem, ext_part = os.path.splitext(filename)
            ext_final = ext_part or f".{choice.get('ext') or 'mp4'}"
            filename = f"{stem}{clip_suffix}{ext_final}"
            if output_template:
                tpl_stem = output_template.replace(".%(ext)s", "")
                output_template = f"{tpl_stem}{clip_suffix}.%(ext)s"
            else:
                output_template = f"%(title)s{clip_suffix}.%(ext)s"

        self.selection = {
            "selector": choice["selector"],
            "quality": "audio" if choice["audio_only"] else str(choice["height"] or "best"),
            "choice": dict(choice),
            "size": 0 if (clip_start is not None or clip_end is not None) else int(
                choice.get("size") or getattr(self.resolved_result, "size", 0) or 0
            ),
            "save_dir": folder,
            "filename": filename,
            "output_template": output_template,
            "audio_format": self.audio_format_combo.currentData() or "",
            "subtitles": self.subtitles_combo.currentData() or "",
            "embed_metadata": self.embed_metadata_cb.isChecked(),
            "clip_start": clip_start,
            "clip_end": clip_end,
            "exact_cut": exact_cut,
        }
        self.accept()

    def done(self, result):
        reply = getattr(self, "_thumbnail_reply", None)
        if reply is not None and not reply.isFinished():
            reply.abort()
        super().done(result)


class AuthPromptDialog(QDialog):
    """Section 9: authentication choice for a protected resource.

    Three legitimate workflows — no bypassing, no plaintext storage."""

    OPEN_SIGN_IN = "open_sign_in"        # legacy: isolated browser, user logs in
    USE_DEFAULT_BROWSER = "use_default_browser"
    USE_ISOLATED_BROWSER = "use_isolated_browser"
    USE_SESSION = "use_session"          # reuse a previously captured session
    ENTER_CREDENTIALS = "enter_credentials"  # secure dialog -> DPAPI store
    CANCELLED = "cancelled"

    def __init__(self, domain: str, has_saved_session: bool, parent=None, browser_only=False):
        super().__init__(parent)
        self.choice = AuthPromptDialog.CANCELLED
        self.username = ""
        self.password = ""
        self.remember = False

        self.setWindowTitle(
            _tr("SharePoint Sign-In") if browser_only else _tr("Sign-In Required")
        )
        self.setMinimumWidth(460)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        title = QLabel(
            f"{_tr('Sign in to your organization account for')} <b>{html.escape(domain)}</b>"
            if browser_only else f"Authentication required for <b>{html.escape(domain)}</b>"
        )
        title.setWordWrap(True)
        lay.addWidget(title)
        note = QLabel(
            _tr("Default browser: after signing in, open the ANIMUSVAULT extension and click 'Send current SharePoint session'. The isolated window returns the session automatically. Your organization's SSO and MFA are supported.")
            if browser_only else
            "Choose how you want to sign in. Your credentials are never "
            "stored in plain text and never appear in logs."
        )
        note.setStyleSheet(f"color:{"#A5A2A3"};font-size:11px;")
        note.setWordWrap(True)
        lay.addWidget(note)

        btns = QVBoxLayout()
        btns.setSpacing(8)

        if browser_only:
            b_default = QPushButton("  " + _tr("Open in Default Browser"))
            b_default.setToolTip(
                "Sign in in your usual browser, then open the ANIMUSVAULT extension "
                "and choose 'Send current SharePoint session'."
            )
            b_default.clicked.connect(
                lambda: self._choose(AuthPromptDialog.USE_DEFAULT_BROWSER)
            )
            btns.addWidget(b_default)

            b_isolated = QPushButton("  " + _tr("Open Isolated Sign-In Window"))
            b_isolated.setToolTip(
                "Opens a separate sign-in window. ANIMUSVAULT captures the session "
                "after you sign in; the browser closes when finished."
            )
            b_isolated.clicked.connect(
                lambda: self._choose(AuthPromptDialog.USE_ISOLATED_BROWSER)
            )
            btns.addWidget(b_isolated)
        else:
            b_browser = QPushButton("  " + _tr("Open Sign-In Page"))
            b_browser.setToolTip("A browser window opens; you sign in yourself and the "
                                 "session is captured. Most secure option.")
            b_browser.clicked.connect(lambda: self._choose(AuthPromptDialog.OPEN_SIGN_IN))
            btns.addWidget(b_browser)

        if has_saved_session:
            b_session = QPushButton(" " + _tr("Use Existing Browser Session"))
            b_session.setToolTip("Reuse the session you previously signed in with.")
            b_session.clicked.connect(lambda: self._choose(AuthPromptDialog.USE_SESSION))
            btns.addWidget(b_session)

        if not browser_only:
            b_creds = QPushButton("  " + _tr("Enter Credentials"))
            b_creds.setToolTip("Provide username/password; they are encrypted with "
                               "Windows DPAPI if you choose to remember them.")
            b_creds.clicked.connect(self._show_credential_form)
            btns.addWidget(b_creds)

        lay.addLayout(btns)

        # credential form (hidden until requested)
        self._form = QFrame()
        self._form.setVisible(False)
        flay = QGridLayout(self._form)
        flay.addWidget(QLabel("Username:"), 0, 0)
        self._user_edit = QLineEdit()
        flay.addWidget(self._user_edit, 0, 1)
        flay.addWidget(QLabel("Password:"), 1, 0)
        self._pass_edit = QLineEdit()
        self._pass_edit.setEchoMode(QLineEdit.Password)
        flay.addWidget(self._pass_edit, 1, 1)
        self._remember_cb = QCheckBox("Remember (encrypted with Windows DPAPI)")
        flay.addWidget(self._remember_cb, 2, 0, 1, 2)
        b_ok = QPushButton("  Continue")
        set_fluent_property(b_ok, "fluentAppearance", "primary")
        b_ok.clicked.connect(self._submit_credentials)
        flay.addWidget(b_ok, 3, 0, 1, 2)
        if not browser_only:
            lay.addWidget(self._form)

        cancel = QPushButton(_tr("Cancel"))
        cancel.clicked.connect(self.reject)
        lay.addWidget(cancel)

    def _choose(self, choice: str):
        self.choice = choice
        self.accept()

    def _show_credential_form(self):
        self._form.setVisible(True)
        self._user_edit.setFocus()

    def _submit_credentials(self):
        if not self._user_edit.text().strip() or not self._pass_edit.text():
            return
        self.username = self._user_edit.text().strip()
        self.password = self._pass_edit.text()
        self.remember = self._remember_cb.isChecked()
        # wipe the widgets immediately — the strings above are the only copy
        self._pass_edit.clear()
        self.choice = AuthPromptDialog.ENTER_CREDENTIALS
        self.accept()


class SegmentMapWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(6)
        self.setMaximumHeight(6)
        self.segments = []
        self._colors = {
            'idle': QColor("#090A0C"),
            'active': QColor("#E23843"),
            'done': QColor("#3FB950"),
            'error': QColor("#F04A54")
        }

    def set_segments(self, states: list[str]):
        self.segments = states
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        
        w = self.width()
        h = self.height()
        
        if not self.segments:
            painter.fillRect(0, 0, w, h, QColor("#121316"))
            return

        n = len(self.segments)
        gap = 1
        usable_w = w - (gap * (n - 1))
        block_w = usable_w / n
        
        x = 0.0
        for state in self.segments:
            color = self._colors.get(state, self._colors['idle'])
            painter.fillRect(int(x), 0, int(block_w), h, color)
            x += block_w + gap


class SettingsDialog(QDialog):
    def __init__(self, manager: DownloadManager, parent=None, scheduler=None,
                 theme_manager=None, on_token_rotated=None):
        super().__init__(parent)
        self.mgr = manager
        self.scheduler = scheduler
        self.theme_manager = theme_manager
        self._on_token_rotated = on_token_rotated
        self.setWindowTitle(_tr("Settings"))
        self.setMinimumWidth(560)
        self.setMinimumHeight(380)

        # All sections live inside a scroll area so the dialog never grows
        # beyond the screen and can always be shrunk back down.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        content = QWidget()
        lay = QVBoxLayout(content)
        lay.setSpacing(16)
        lay.setContentsMargins(24, 24, 24, 12)

        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        # Cap the dialog to ~80% of the available screen area
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.setMaximumHeight(int(avail.height() * 0.8))
            self.setMaximumWidth(max(760, int(avail.width() * 0.5)))
        self.resize(640, 640)
        
        def section_label(text):
            lbl = QLabel(text)
            lbl.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {"#DF5962"}; text-transform: uppercase; letter-spacing: 1px; padding-top: 8px;")
            return lbl
        
        def separator():
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setStyleSheet(f"background-color: {"#303136"}; max-height: 1px;")
            return line
        
        # --- GENERAL ---
        if self.theme_manager is not None:
            lay.addWidget(section_label("  General"))
            theme_row = QHBoxLayout()
            theme_row.addWidget(QLabel(_tr("Appearance:")))
            self.theme_combo = QComboBox()
            for label, value in (("Dark", "dark"), ("Light", "light"), ("System", "system")):
                self.theme_combo.addItem(_tr(label), value)
            saved_theme = self.mgr.db.get_setting("theme_mode", "dark")
            theme_index = self.theme_combo.findData(saved_theme)
            self.theme_combo.setCurrentIndex(theme_index if theme_index >= 0 else 0)
            theme_row.addWidget(self.theme_combo)
            theme_row.addStretch(1)
            lay.addLayout(theme_row)
            lay.addWidget(separator())

        # --- DOWNLOAD SETTINGS ---
        lay.addWidget(section_label("  Extraction Settings"))
        
        self.enable_par_cb = QCheckBox("Enable Multiple Downloads at Once")
        self.enable_par_cb.setChecked(self.mgr.db.get_setting("parallel", True))
        self.enable_par_cb.setToolTip("Allow downloading more than one file at the same time.")
        lay.addWidget(self.enable_par_cb)

        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel(_tr("Performance profile:")))
        self.performance_profile = QComboBox()
        for label, value in (
            ("Maximum throughput", "maximum"),
            ("Balanced", "balanced"),
            ("Custom", "custom"),
        ):
            self.performance_profile.addItem(_tr(label), value)
        saved_profile = str(self.mgr.db.get_setting("performance_mode", "custom"))
        profile_index = self.performance_profile.findData(saved_profile)
        self.performance_profile.setCurrentIndex(profile_index if profile_index >= 0 else 2)
        profile_row.addWidget(self.performance_profile, 1)
        lay.addLayout(profile_row)
        self.performance_description = QLabel()
        self.performance_description.setWordWrap(True)
        self.performance_description.setStyleSheet("color: #A5A2A3; font-size: 11px;")
        lay.addWidget(self.performance_description)

        h1 = QHBoxLayout()
        lbl1 = QLabel(_tr("Concurrent Downloads:"))
        lbl1.setToolTip("How many files can be downloaded simultaneously.")
        h1.addWidget(lbl1)
        self.max_par = QSpinBox()
        self.max_par.setRange(1, 16)
        self.max_par.setValue(self.mgr.db.get_setting("max_parallel", 3))
        h1.addWidget(self.max_par)
        lay.addLayout(h1)

        host_row = QHBoxLayout()
        host_label = QLabel(_tr("Concurrent downloads per site:"))
        host_label.setToolTip(_tr(
            "Limits simultaneous files from the same source host. It does not limit the connections used by one file."
        ))
        host_row.addWidget(host_label)
        self.max_host_par = QSpinBox()
        self.max_host_par.setRange(1, 16)
        self.max_host_par.setValue(self.mgr.max_parallel_per_host)
        self.max_host_par.setToolTip(host_label.toolTip())
        host_row.addWidget(self.max_host_par)
        host_row.addStretch(1)
        lay.addLayout(host_row)
        
        h2 = QHBoxLayout()
        lbl2 = QLabel(_tr("Connections per download:"))
        lbl2.setToolTip("How many parts of the file are downloaded at the same time. Higher values can increase speed on some servers.")
        h2.addWidget(lbl2)
        self.def_seg = QSpinBox()
        self.def_seg.setRange(1, 16)
        self.def_seg.setValue(self.mgr.db.get_setting("num_segments", 8))
        h2.addWidget(self.def_seg)
        lay.addLayout(h2)

        self.segmented_cb = QCheckBox(_tr("Use segmented downloads when the server supports byte ranges"))
        self.segmented_cb.setChecked(bool(self.mgr.db.get_setting("segmented_enabled", True)))
        lay.addWidget(self.segmented_cb)

        retry_row = QHBoxLayout()
        retry_row.addWidget(QLabel(_tr("Retry attempts:")))
        self.retry_spin = QSpinBox()
        self.retry_spin.setRange(0, 10)
        self.retry_spin.setValue(self.mgr.db.get_setting("max_retries", 3))
        retry_row.addWidget(self.retry_spin)
        retry_row.addWidget(QLabel(_tr("Connect timeout (s):")))
        self.connect_timeout_spin = QSpinBox()
        self.connect_timeout_spin.setRange(2, 120)
        self.connect_timeout_spin.setValue(self.mgr.db.get_setting("connect_timeout_seconds", 10))
        retry_row.addWidget(self.connect_timeout_spin)
        retry_row.addWidget(QLabel(_tr("Read timeout (s):")))
        self.read_timeout_spin = QSpinBox()
        self.read_timeout_spin.setRange(5, 300)
        self.read_timeout_spin.setValue(self.mgr.db.get_setting("read_timeout_seconds", 30))
        retry_row.addWidget(self.read_timeout_spin)
        lay.addLayout(retry_row)
        retry_note = QLabel(_tr("The read timeout is the maximum time a connection can go without receiving data."))
        retry_note.setWordWrap(True)
        retry_note.setStyleSheet("color: #A5A2A3; font-size: 11px;")
        lay.addWidget(retry_note)

        self.performance_profile.currentIndexChanged.connect(self._update_performance_profile)
        self._update_performance_profile()
        
        lay.addWidget(separator())
        
        # --- BROWSER INTEGRATION ---
        lay.addWidget(section_label("  Browser Bridge"))
        h_token = QHBoxLayout()
        h_token.addWidget(QLabel(_tr("Extension Auth Token:")))
        self.token_edit = QLineEdit()
        self.token_edit.setReadOnly(True)
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setText(self.mgr.db.get_setting("auth_token", ""))
        self.token_edit.setStyleSheet("background-color: #151619; color: #A09FA1; padding: 6px 8px; border: 1px solid #3B3C42; border-radius: 7px;")
        h_token.addWidget(self.token_edit)
        
        btn_copy = QPushButton("Copy")
        btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.token_edit.text()))
        h_token.addWidget(btn_copy)

        btn_show = QPushButton("Show")
        def _toggle_token_visibility():
            hidden = self.token_edit.echoMode() == QLineEdit.Password
            self.token_edit.setEchoMode(
                QLineEdit.Normal if hidden else QLineEdit.Password)
            btn_show.setText("Hide" if hidden else "Show")
        btn_show.clicked.connect(_toggle_token_visibility)
        h_token.addWidget(btn_show)

        if self._on_token_rotated is not None:
            btn_rotate = QPushButton("Rotate")
            btn_rotate.setToolTip(
                "Generate a new bridge token. The browser extension will "
                "stop connecting until the new token is pasted into it.")
            def _rotate_token():
                from PySide6.QtWidgets import QMessageBox
                answer = QMessageBox.question(
                    self, "Rotate bridge token",
                    "Generate a new bridge token? The old token stops "
                    "working immediately, and the browser extension will "
                    "need the new token pasted into it.")
                if answer != QMessageBox.Yes:
                    return
                new_token = self._on_token_rotated()
                self.token_edit.setText(new_token)
                QMessageBox.information(
                    self, "Bridge token rotated",
                    "Copy the new token into the browser extension popup.")
            btn_rotate.clicked.connect(_rotate_token)
            h_token.addWidget(btn_rotate)
        lay.addLayout(h_token)

        self.clipboard_watch_cb = QCheckBox(_tr("Detect copied download links"))
        self.clipboard_watch_cb.setChecked(
            self.mgr.db.get_setting("watch_clipboard_links", False)
        )
        self.clipboard_watch_cb.setToolTip(
            _tr("Show a small in-app prompt when you copy a supported link.")
        )
        lay.addWidget(self.clipboard_watch_cb)
        clipboard_note = QLabel(
            _tr("When enabled, copied links can be added to the queue from the dashboard. "
                "Nothing downloads until you start the queue.")
        )
        clipboard_note.setWordWrap(True)
        clipboard_note.setStyleSheet("color: #A5A2A3; font-size: 11px; padding-left: 22px;")
        lay.addWidget(clipboard_note)
        
        lay.addWidget(separator())
        
        # --- SPEED SETTINGS ---
        lay.addWidget(section_label("  Speed & Bandwidth"))
        
        h_speed = QHBoxLayout()
        h_speed.addWidget(QLabel(_tr("Global download cap (KiB/s):")))
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 1000000)
        self.speed_spin.setSpecialValueText("Unlimited")
        self.speed_spin.setValue(self.mgr.db.get_setting("global_speed_kb", 0))
        h_speed.addWidget(self.speed_spin)
        lay.addLayout(h_speed)
        speed_note = QLabel(_tr(
            "0 means unlimited. 1 KiB/s = 1024 bytes/s. This one shared cap covers active downloads, including yt-dlp and aria2."
        ))
        speed_note.setWordWrap(True)
        speed_note.setStyleSheet("color: #A5A2A3; font-size: 11px;")
        lay.addWidget(speed_note)

        lay.addWidget(separator())

        # --- VIDEO DEFAULT ---
        lay.addWidget(section_label("  Video"))
        video_pref_row = QHBoxLayout()
        video_pref_row.addWidget(QLabel(_tr("Preferred video quality:")))
        self.video_quality_pref = QComboBox()
        video_preferences = [
            ("Ask me every time", "ask"),
            ("Best available", "best"),
            ("Highest up to 4K", "up_to_2160"),
            ("Highest up to 2K", "up_to_1440"),
            ("Highest up to 1080p", "up_to_1080"),
            ("Highest up to 720p", "up_to_720"),
            ("Highest up to 480p", "up_to_480"),
            ("Highest up to 360p", "up_to_360"),
            ("Highest up to 240p", "up_to_240"),
            ("Highest up to 144p", "up_to_144"),
            ("Lowest available", "lowest"),
            ("Audio only", "audio"),
            ("Custom maximum resolution", "custom"),
        ]
        for label, value in video_preferences:
            self.video_quality_pref.addItem(_tr(label), value)
        saved_video_pref = str(self.mgr.db.get_setting("video_default_quality", "ask"))
        custom_match = re.fullmatch(r"up_to_(\d{2,5})", saved_video_pref)
        if custom_match and saved_video_pref not in {value for _, value in video_preferences}:
            self.video_quality_pref.setCurrentIndex(self.video_quality_pref.findData("custom"))
            custom_resolution = int(custom_match.group(1))
        else:
            index = self.video_quality_pref.findData(saved_video_pref)
            self.video_quality_pref.setCurrentIndex(index if index >= 0 else 0)
            custom_resolution = int(custom_match.group(1)) if custom_match else 1080
        video_pref_row.addWidget(self.video_quality_pref, 1)
        lay.addLayout(video_pref_row)
        custom_resolution_row = QHBoxLayout()
        custom_resolution_row.addWidget(QLabel(_tr("Custom maximum (p):")))
        self.video_custom_resolution = QSpinBox()
        self.video_custom_resolution.setRange(144, 4320)
        self.video_custom_resolution.setSingleStep(144)
        self.video_custom_resolution.setSuffix("p")
        self.video_custom_resolution.setValue(max(144, min(custom_resolution, 4320)))
        custom_resolution_row.addWidget(self.video_custom_resolution)
        custom_resolution_row.addStretch(1)
        lay.addLayout(custom_resolution_row)
        self.video_quality_pref.currentIndexChanged.connect(self._update_video_quality_controls)
        self._update_video_quality_controls()
        video_pref_note = QLabel(_tr(
            "The format chooser still appears before each video. This preference only preselects a matching available source format."
        ))
        video_pref_note.setWordWrap(True)
        video_pref_note.setStyleSheet("color: #A5A2A3; font-size: 11px;")
        lay.addWidget(video_pref_note)
        
        lay.addWidget(separator())
        
        # --- AUTOMATION ---
        lay.addWidget(section_label("  Automation"))
        
        self.sched_cb = QCheckBox("Enable Contract Scheduler")
        sched_cfg = self.mgr.db.get_setting("scheduler", {})
        if not isinstance(sched_cfg, dict):
            sched_cfg = {}
        self.sched_cb.setChecked(sched_cfg.get("enabled", False))
        lay.addWidget(self.sched_cb)

        schedule_row = QHBoxLayout()
        schedule_row.addWidget(QLabel(_tr("Allow downloads between:")))
        self.sched_start_time = QTimeEdit()
        self.sched_start_time.setDisplayFormat("HH:mm")
        saved_start = QTime.fromString(str(sched_cfg.get("start_time", "00:00")), "HH:mm")
        self.sched_start_time.setTime(saved_start if saved_start.isValid() else QTime(0, 0))
        schedule_row.addWidget(self.sched_start_time)
        schedule_row.addWidget(QLabel(_tr("and")))
        self.sched_stop_time = QTimeEdit()
        self.sched_stop_time.setDisplayFormat("HH:mm")
        saved_stop = QTime.fromString(str(sched_cfg.get("stop_time", "23:59")), "HH:mm")
        self.sched_stop_time.setTime(saved_stop if saved_stop.isValid() else QTime(23, 59))
        schedule_row.addWidget(self.sched_stop_time)
        lay.addLayout(schedule_row)
        
        self.sound_cb = QCheckBox(_tr("Play sound when download finishes"))
        self.sound_cb.setChecked(self.mgr.db.get_setting("play_sound", True))
        lay.addWidget(self.sound_cb)
        
        # Unified into post_action_combo under POWER TOOLS & AUTOMATION below;
        # keep a legacy attribute alias only for callers referencing shutdown_cb.
        self.shutdown_cb = None
        
        lay.addWidget(separator())
        
        # --- FILE PATHS ---
        lay.addWidget(section_label("  Category Directories"))
        
        self.use_cat_cb = QCheckBox(_tr("Use custom directories based on file type"))
        self.use_cat_cb.setChecked(self.mgr.db.get_setting("use_category_dirs", False))
        lay.addWidget(self.use_cat_cb)
        
        self.cat_paths = {}
        cats = [("videos", "Videos"), ("music", "Music"), ("documents", "Documents"),
                ("compressed", "Compressed"), ("programs", "Programs"), ("others", "Others")]
        grid = QGridLayout()
        grid.setSpacing(6)
        for i, (key, lbl) in enumerate(cats):
            grid.addWidget(QLabel(f"{lbl}:"), i, 0)
            le = QLineEdit()
            default = self.mgr.db.get_setting(f"dir_{key}", "")
            le.setText(default)
            le.setPlaceholderText("Default system folder")
            self.cat_paths[key] = le
            grid.addWidget(le, i, 1)
            btn = QPushButton("")
            btn.setFixedWidth(36)
            btn.setToolTip(f"Browse {lbl} folder")
            btn.clicked.connect(lambda _, k=key, l=le: self._browse_cat(k, l))
            grid.addWidget(btn, i, 2)
        lay.addLayout(grid)
        
        lay.addWidget(separator())
        
        # --- LANGUAGE ---
        lay.addWidget(section_label("  Language"))
        h_lang = QHBoxLayout()
        h_lang.addWidget(QLabel(_tr("Interface Language:")))
        self.lang_cb = QComboBox()
        self.lang_cb.addItems(["English", "Arabic", "French", "Spanish", "Russian", "Chinese"])
        saved_language = self.mgr.db.get_setting("language", "English")
        self.lang_cb.setCurrentText(saved_language if saved_language in
                                    [self.lang_cb.itemText(i) for i in range(self.lang_cb.count())]
                                    else "English")
        h_lang.addWidget(self.lang_cb)
        lay.addLayout(h_lang)

        lay.addWidget(separator())

        # --- BANDWIDTH SCHEDULE (P0-G) ---
        if self.scheduler is not None:
            lay.addWidget(section_label("  Bandwidth Schedule"))
            self.bw_enable_cb = QCheckBox(_tr("Enable time-based speed limits"))
            bw_cfg = self.scheduler.bandwidth_config()
            self.bw_enable_cb.setChecked(bw_cfg.get("enabled", False))
            lay.addWidget(self.bw_enable_cb)

            configured_rules = bw_cfg.get("rules") or []
            rules = [rule for rule in configured_rules if isinstance(rule, dict)] \
                if isinstance(configured_rules, list) else []
            while len(rules) < 3:
                rules.append({"start": "00:00", "end": "00:00", "limit_kb": 0})
            grid_bw = QGridLayout()
            grid_bw.setHorizontalSpacing(8)
            grid_bw.addWidget(QLabel("From"), 0, 0)
            grid_bw.addWidget(QLabel("To"), 0, 1)
            grid_bw.addWidget(QLabel("Speed limit (KiB/s)"), 0, 2)
            self._bw_rows = []
            for i, rule in enumerate(rules[:3], start=1):
                t_start = QTimeEdit()
                t_start.setDisplayFormat("HH:mm")
                start_time = QTime.fromString(str(rule.get("start", "00:00")), "HH:mm")
                t_start.setTime(start_time if start_time.isValid() else QTime(0, 0))
                t_end = QTimeEdit()
                t_end.setDisplayFormat("HH:mm")
                end_time = QTime.fromString(str(rule.get("end", "00:00")), "HH:mm")
                t_end.setTime(end_time if end_time.isValid() else QTime(0, 0))
                spin = QSpinBox()
                spin.setRange(0, 1000000)
                spin.setSpecialValueText("Unlimited")
                try:
                    limit_kb = int(rule.get("limit_kb", 0) or 0)
                except (TypeError, ValueError):
                    limit_kb = 0
                spin.setValue(max(0, min(limit_kb, 1000000)))
                grid_bw.addWidget(t_start, i, 0)
                grid_bw.addWidget(t_end, i, 1)
                grid_bw.addWidget(spin, i, 2)
                self._bw_rows.append((t_start, t_end, spin))
            lay.addLayout(grid_bw)
            bw_note = QLabel("The first matching rule applies. Outside all rules the global limit is used. "
                             "Windows that cross midnight (e.g. 22:00 → 06:00) are supported.")
            bw_note.setStyleSheet(f"color:{"#A5A2A3"};font-size:11px;")
            bw_note.setWordWrap(True)
            lay.addWidget(bw_note)

        # --- POWER TOOLS & AUTOMATION ---
        power_hdr = QLabel(_tr("POWER TOOLS & AUTOMATION"))
        power_hdr.setStyleSheet("font-weight:bold;color:#DF5962;margin-top:12px;letter-spacing:0.8px;")
        lay.addWidget(power_hdr)

        self.auto_extract_cb = QCheckBox(_tr("Auto-extract archives after download (ZIP, TAR, RAR, 7z, multi-part)"))
        self.auto_extract_cb.setChecked(bool(self.mgr.db.get_setting("auto_extract_enabled", False)))
        lay.addWidget(self.auto_extract_cb)

        self.auto_extract_del_cb = QCheckBox(_tr("Delete archive files after successful extraction"))
        self.auto_extract_del_cb.setChecked(bool(self.mgr.db.get_setting("auto_extract_delete", False)))
        lay.addWidget(self.auto_extract_del_cb)

        pwd_row = QHBoxLayout()
        pwd_row.addWidget(QLabel(_tr("Archive passwords:")))
        from authentication.credentials import load_archive_passwords
        _saved_pwds = load_archive_passwords() or str(self.mgr.db.get_setting("archive_passwords", "") or "")
        self.archive_pwds_edit = QLineEdit(_saved_pwds)
        self.archive_pwds_edit.setEchoMode(QLineEdit.Password)
        self.archive_pwds_edit.setPlaceholderText(_tr("Optional, comma-separated"))
        pwd_row.addWidget(self.archive_pwds_edit, 1)
        lay.addLayout(pwd_row)

        self.defender_scan_cb = QCheckBox(_tr("Scan completed downloads with Windows Defender"))
        self.defender_scan_cb.setChecked(bool(self.mgr.db.get_setting("defender_scan_enabled", False)))
        lay.addWidget(self.defender_scan_cb)

        post_row = QHBoxLayout()
        post_row.addWidget(QLabel(_tr("When queue finishes:")))
        self.post_action_combo = QComboBox()
        self.post_action_combo.addItem(_tr("Do nothing"), "none")
        self.post_action_combo.addItem(_tr("Sleep PC"), "sleep")
        self.post_action_combo.addItem(_tr("Hibernate PC"), "hibernate")
        self.post_action_combo.addItem(_tr("Shut down PC (60s warning)"), "shutdown")
        saved_post = str(self.mgr.db.get_setting("post_queue_action", "none") or "none").strip().lower()
        if saved_post == "none" and self.mgr.db.get_setting("shutdown_on_complete", False):
            saved_post = "shutdown"
        idx_post = self.post_action_combo.findData(saved_post)
        self.post_action_combo.setCurrentIndex(idx_post if idx_post >= 0 else 0)
        post_row.addWidget(self.post_action_combo, 1)
        lay.addLayout(post_row)

        upd_row = QHBoxLayout()
        self.ytdlp_update_btn = QPushButton(_tr("Update yt-dlp Now"))
        self.ytdlp_update_status = QLabel("")
        self.ytdlp_update_status.setStyleSheet("color:#A5A2A3;font-size:11px;")
        self.ytdlp_update_btn.clicked.connect(self._run_ytdlp_update)
        upd_row.addWidget(self.ytdlp_update_btn)
        upd_row.addWidget(self.ytdlp_update_status, 1)
        lay.addLayout(upd_row)

        native_row = QHBoxLayout()
        self.native_ext_id = QLineEdit(str(self.mgr.db.get_setting("chrome_extension_id", "") or ""))
        self.native_ext_id.setPlaceholderText(_tr("Chrome/Edge Extension ID (for auto-launch without token)"))
        self.native_reg_btn = QPushButton(_tr("Register Native Host"))
        self.native_reg_btn.clicked.connect(self._register_native_host)
        native_row.addWidget(self.native_ext_id, 1)
        native_row.addWidget(self.native_reg_btn)
        lay.addLayout(native_row)

        lay.addStretch()

        # --- BUTTONS (fixed footer, always visible outside the scroll area) ---
        btns = QHBoxLayout()
        btns.setContentsMargins(24, 12, 24, 16)
        btns.addStretch()
        cancel = QPushButton(_tr("Cancel")); cancel.clicked.connect(self.reject)
        save = QPushButton(_tr("  Save Settings")); set_fluent_property(save, "fluentAppearance", "primary"); save.clicked.connect(lambda *_: self.save())
        btns.addWidget(cancel)
        btns.addWidget(save)
        outer.addLayout(btns)
        
    def _browse_cat(self, key, lineedit):
        from PySide6.QtWidgets import QFileDialog
        d = QFileDialog.getExistingDirectory(self, f"Select {key.capitalize()} Folder", lineedit.text() or self.mgr.save_dir)
        if d:
            lineedit.setText(d)

    def _update_video_quality_controls(self, *_args):
        if hasattr(self, "video_custom_resolution"):
            self.video_custom_resolution.setEnabled(self.video_quality_pref.currentData() == "custom")

    def _update_performance_profile(self, *_args):
        profile = self.performance_profile.currentData()
        descriptions = {
            "maximum": _tr("Uses up to 6 downloads overall and per site, with up to 16 connections per file."),
            "balanced": _tr("Uses up to 3 downloads overall and per site, with up to 4 connections per file."),
            "custom": _tr("Set overall downloads, per-site downloads, and connections per file independently."),
        }
        self.performance_description.setText(descriptions.get(profile, descriptions["custom"]))
        custom = profile == "custom"
        self.enable_par_cb.setEnabled(custom)
        self.max_par.setEnabled(custom)
        self.max_host_par.setEnabled(custom)
        self.def_seg.setEnabled(custom)
        self.segmented_cb.setEnabled(custom)
        if not custom:
            parallel, max_parallel, segments, max_host_parallel = (
                (True, 6, 16, 6) if profile == "maximum" else (True, 3, 4, 3)
            )
            self.enable_par_cb.setChecked(parallel)
            self.max_par.setValue(max_parallel)
            self.max_host_par.setValue(max_host_parallel)
            self.def_seg.setValue(segments)
            self.segmented_cb.setChecked(True)
            
    def _run_ytdlp_update(self):
        import threading
        from updater import upgrade_ytdlp
        self.ytdlp_update_btn.setEnabled(False)
        self.ytdlp_update_status.setText(_tr("Updating yt-dlp…"))
        def _worker():
            ok, msg = upgrade_ytdlp()
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, lambda: (
                self.ytdlp_update_btn.setEnabled(True),
                self.ytdlp_update_status.setText(msg),
            ))
        threading.Thread(target=_worker, daemon=True).start()

    def _register_native_host(self):
        from PySide6.QtWidgets import QMessageBox
        from native_messaging import register_windows_native_host
        ext_id = self.native_ext_id.text().strip()
        ok, msg = register_windows_native_host([ext_id])
        if ok:
            self.mgr.db.set_setting("chrome_extension_id", ext_id)
            QMessageBox.information(self, _tr("Native Host Registered"), msg)
        else:
            QMessageBox.warning(self, _tr("Registration Failed"), msg)

    def save(self):
        from PySide6.QtWidgets import QMessageBox

        category_paths = {}
        for key, lineedit in self.cat_paths.items():
            raw_path = lineedit.text().strip()
            if not raw_path:
                category_paths[key] = ""
                continue
            path = os.path.abspath(os.path.expanduser(raw_path))
            if self.use_cat_cb.isChecked() and not os.path.isdir(path):
                QMessageBox.warning(
                    self, _tr("Invalid Download Folder"),
                    f"The {key} folder does not exist or is not a directory:\n{path}",
                )
                lineedit.setFocus()
                return
            category_paths[key] = path

        lang_changed = (self.lang_cb.currentText() != self.mgr.db.get_setting("language", "English"))
        
        self.mgr.db.set_setting("parallel", self.enable_par_cb.isChecked())
        self.mgr.db.set_setting("max_parallel", self.max_par.value())
        self.mgr.db.set_setting("max_parallel_per_host", self.max_host_par.value())
        self.mgr.db.set_setting("num_segments", self.def_seg.value())
        self.mgr.db.set_setting("segmented_enabled", self.segmented_cb.isChecked())
        self.mgr.db.set_setting("max_retries", self.retry_spin.value())
        self.mgr.db.set_setting("connect_timeout_seconds", self.connect_timeout_spin.value())
        self.mgr.db.set_setting("read_timeout_seconds", self.read_timeout_spin.value())
        self.mgr.db.set_setting("performance_mode", self.performance_profile.currentData() or "custom")
        chosen_post = self.post_action_combo.currentData() or "none"
        self.mgr.db.set_setting("post_queue_action", chosen_post)
        # Keep legacy flag cleared so the single post_queue_action setting is canonical.
        self.mgr.db.set_setting("shutdown_on_complete", False)
        self.mgr.db.set_setting("auto_extract_enabled", self.auto_extract_cb.isChecked())
        self.mgr.db.set_setting("auto_extract_delete", self.auto_extract_del_cb.isChecked())
        from authentication.credentials import save_archive_passwords
        if save_archive_passwords(self.archive_pwds_edit.text().strip()):
            self.mgr.db.set_setting("archive_passwords", "")
        self.mgr.db.set_setting("defender_scan_enabled", self.defender_scan_cb.isChecked())
        self.mgr.db.set_setting("chrome_extension_id", self.native_ext_id.text().strip())
        self.mgr.db.set_setting("global_speed_kb", self.speed_spin.value())
        self.mgr.db.set_setting("language", self.lang_cb.currentText())
        self.mgr.db.set_setting("play_sound", self.sound_cb.isChecked())
        self.mgr.db.set_setting("watch_clipboard_links", self.clipboard_watch_cb.isChecked())
        video_preference = self.video_quality_pref.currentData()
        if video_preference == "custom":
            video_preference = f"up_to_{self.video_custom_resolution.value()}"
        self.mgr.db.set_setting("video_default_quality", video_preference or "ask")
        if self.theme_manager is not None and hasattr(self, "theme_combo"):
            theme_mode = self.theme_combo.currentData()
            self.mgr.db.set_setting("theme_mode", theme_mode)
            try:
                self.theme_manager.set_mode(theme_mode)
            except (TypeError, ValueError):
                logger.exception("Invalid theme mode selected: %r", theme_mode)
        self.mgr.db.set_setting("use_category_dirs", self.use_cat_cb.isChecked())
        for key, path in category_paths.items():
            self.mgr.db.set_setting(f"dir_{key}", path)
        
        start_time = self.sched_start_time.time().toString("HH:mm")
        stop_time = self.sched_stop_time.time().toString("HH:mm")
        if self.scheduler is not None:
            self.scheduler.save_config(self.sched_cb.isChecked(), start_time, stop_time)
        else:
            self.mgr.db.set_setting("scheduler", {
                "enabled": self.sched_cb.isChecked(),
                "start_time": start_time,
                "stop_time": stop_time,
            })

        # P0-G: persist time-based bandwidth rules and apply them immediately
        if self.scheduler is not None and hasattr(self, "_bw_rows"):
            rules = []
            for t_start, t_end, spin in self._bw_rows:
                rules.append({
                    "start": t_start.time().toString("HH:mm"),
                    "end": t_end.time().toString("HH:mm"),
                    "limit_kb": spin.value(),
                })
            self.scheduler.save_bandwidth_config(self.bw_enable_cb.isChecked(), rules)

        self.mgr.parallel = self.enable_par_cb.isChecked()
        self.mgr.max_parallel = self.max_par.value()
        self.mgr.max_parallel_per_host = self.max_host_par.value()
        self.mgr.num_segments = self.def_seg.value()
        self.mgr.segmented_enabled = self.segmented_cb.isChecked()
        self.mgr.max_retries = self.retry_spin.value()
        self.mgr.connect_timeout = self.connect_timeout_spin.value()
        self.mgr.read_timeout = self.read_timeout_spin.value()
        for task in self.mgr.tasks.values():
            task.segmented_enabled = self.segmented_cb.isChecked()
            task.max_retries = self.retry_spin.value()
            task.request_timeout = (
                self.connect_timeout_spin.value(), self.read_timeout_spin.value()
            )
        
        self.mgr.set_global_speed_limit(self.speed_spin.value() * 1024, "auto")
        
        if lang_changed:
            QMessageBox.information(self, _tr("Language Changed"), _tr("Please restart the application to apply the language change."))
            
        self.accept()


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


from pyside6_fluent_ui.workbench import FluentWorkbenchWindow
from pyside6_fluent_ui.title_bar import TitleBarMode
from pyside6_fluent_ui.style import set_fluent_property


