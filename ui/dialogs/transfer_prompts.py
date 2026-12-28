"""Add, intercept, duplicate, and disk-space dialogs."""

import html
import os
import shutil
import urllib.parse
import requests
from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)
from pyside6_fluent_ui.style import set_fluent_property
from ui._shared import _tr
from engine.utils import fmt_size


class ProbeThread(QThread):
    finished = Signal(dict)
    def __init__(self, url, headers):
        super().__init__()
        self.url = url
        self.headers = headers
    def run(self):
        try:
            from engine.downloader import _validate_url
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
            from engine.sharepoint import is_sharepoint_video_url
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
            from engine.integrity import normalize_checksum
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


__all__ = ['ProbeThread', 'InterceptDialog', 'AddUrlsDialog', 'DuplicateDialog', 'DiskSpaceDialog']
