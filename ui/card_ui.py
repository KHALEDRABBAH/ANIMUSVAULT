import os
from urllib.parse import urlsplit

from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QColor, QIcon, QPainter
from engine.utils import fmt_size, fmt_speed, fmt_eta, friendly_state
from engine.integrity import redact_text_urls


def _source_label(url: str, engine: str = "") -> str:
    """Short human-friendly source badge shown on each download card."""
    low = (url or "").lower()
    if low.startswith("magnet:") or low.endswith(".torrent") or engine == "aria2":
        return "Torrent"
    host = (urlsplit(low).hostname or "").replace("www.", "")
    if not host:
        return "Direct"
    mappings = (
        ("youtube.", "YouTube"), ("youtu.be", "YouTube"),
        ("drive.google.", "Drive"), ("docs.google.", "Google Docs"),
        ("drive.usercontent.", "Drive"),
        ("sharepoint.", "SharePoint"), ("svc.ms", "Stream"), ("microsoftstream.", "Stream"),
        ("instagram.", "Instagram"), ("instagr.am", "Instagram"),
        ("facebook.", "Facebook"), ("fb.watch", "Facebook"), ("fb.com", "Facebook"),
        ("tiktok.", "TikTok"),
        ("x.com", "X"), ("twitter.", "X"),
        ("dropbox.", "Dropbox"),
        ("onedrive.", "OneDrive"), ("1drv.ms", "OneDrive"),
        ("github.", "GitHub"), ("githubusercontent.", "GitHub"),
        ("huggingface.", "HuggingFace"),
        ("mediafire.", "MediaFire"), ("pixeldrain.", "Pixeldrain"), ("gofile.", "Gofile"),
        ("reddit.", "Reddit"), ("redd.it", "Reddit"),
        ("vimeo.", "Vimeo"), ("twitch.", "Twitch"), ("soundcloud.", "SoundCloud"),
    )
    for token, label in mappings:
        if token in host:
            return label
    return host.split(".")[0].capitalize()[:14]


class _MiniSegmentStrip(QWidget):
    """Subtle segmented transfer indicator bar showing live chunk activity."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self._states: list[str] = []

    def set_states(self, states: list[str]) -> None:
        self._states = list(states)
        self.update()

    def paintEvent(self, _event) -> None:
        if not self._states:
            return
        painter = QPainter(self)
        w = max(1, self.width())
        n = len(self._states)
        gap = 2
        seg_w = max(2.0, (w - gap * (n - 1)) / n)
        palette = {
            "done": QColor("#3FB950"),
            "active": QColor("#F05668"),
            "error": QColor("#F85149"),
            "idle": QColor("#252A38"),
        }
        x = 0.0
        for state in self._states:
            painter.fillRect(int(x), 0, max(1, int(seg_w)), self.height(), palette.get(state, palette["idle"]))
            x += seg_w + gap


class DownloadCard(QWidget):
    remove_requested = Signal(str)
    details_requested = Signal(str)
    open_folder_requested = Signal(str)
    retry_requested = Signal(str)

    def __init__(self, tid, t_obj, mgr, parent=None):
        super().__init__(parent)
        from pyside6_fluent_ui.style import set_fluent_property
        set_fluent_property(self, "fluentRole", "card")
        self.tid = tid
        self.mgr = mgr
        self.setObjectName("DownloadCard")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.setMinimumWidth(0)
        self.setMinimumHeight(76)
        self.setMaximumHeight(86)
        main_lay = QHBoxLayout(self)
        main_lay.setContentsMargins(12, 9, 10, 9)
        main_lay.setSpacing(12)

        self.icon_lbl = QLabel()
        self.icon_lbl.setObjectName("FileTypeIcon")
        self.icon_lbl.setProperty("fileType", "other")
        self.icon_lbl.setAlignment(Qt.AlignCenter)
        self.icon_lbl.setFixedSize(42, 42)
        self.set_file_icon(t_obj.filename)
        main_lay.addWidget(self.icon_lbl)

        center_lay = QVBoxLayout()
        center_lay.setContentsMargins(0, 0, 0, 0)
        center_lay.setSpacing(5)
        top_info = QHBoxLayout()
        top_info.setSpacing(8)
        self.name_lbl = QLabel(t_obj.filename)
        self.name_lbl.setObjectName("DownloadTitle")
        self.name_lbl.setMinimumWidth(0)
        self.name_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.source_lbl = QLabel(_source_label(getattr(t_obj, "original_url", "") or getattr(t_obj, "url", ""), getattr(t_obj, "engine", "")))
        self.source_lbl.setObjectName("SourceBadge")
        self.source_lbl.setAlignment(Qt.AlignCenter)

        state_str = t_obj.state.name if hasattr(t_obj.state, "name") else str(t_obj.state)
        self.status_lbl = QLabel(friendly_state(t_obj.state).upper())
        self.status_lbl.setObjectName("DownloadStatus")
        self.status_lbl.setAlignment(Qt.AlignCenter)
        self.status_lbl.setProperty("state", state_str.lower())
        top_info.addWidget(self.name_lbl, 1)
        top_info.addWidget(self.source_lbl, 0)
        top_info.addWidget(self.status_lbl, 0)
        center_lay.addLayout(top_info)

        progress_row = QHBoxLayout()
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.setSpacing(8)
        self.progress = QProgressBar()
        self.progress.setObjectName("DownloadProgress")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.setProperty("state", state_str.lower())
        self.pct_lbl = QLabel("0%")
        self.pct_lbl.setObjectName("DownloadPercent")
        self.pct_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.pct_lbl, 0)
        center_lay.addLayout(progress_row)

        self.segment_strip = _MiniSegmentStrip()
        self.segment_strip.hide()
        center_lay.addWidget(self.segment_strip)

        bottom_info = QHBoxLayout()
        bottom_info.setSpacing(12)
        self.size_lbl = QLabel("Ready")
        self.speed_lbl = QLabel("—")
        self.eta_lbl = QLabel("—")
        self.conn_lbl = QLabel("—")
        for lbl in (self.size_lbl, self.speed_lbl, self.eta_lbl, self.conn_lbl):
            lbl.setObjectName("DownloadMeta")

        bottom_info.addWidget(self.size_lbl)
        bottom_info.addWidget(self.conn_lbl)
        bottom_info.addStretch()
        bottom_info.addWidget(self.speed_lbl)
        bottom_info.addWidget(self.eta_lbl)
        center_lay.addLayout(bottom_info)
        main_lay.addLayout(center_lay, stretch=1)

        actions_lay = QHBoxLayout()
        actions_lay.setContentsMargins(2, 0, 0, 0)
        actions_lay.setSpacing(2)

        self.open_btn = QPushButton()
        self.open_btn.setObjectName("CardAction")
        self.open_btn.setIcon(self._icon("folder.svg"))
        self.open_btn.setIconSize(QSize(16, 16))
        self.open_btn.setCursor(Qt.PointingHandCursor)
        set_fluent_property(self.open_btn, "fluentIconOnly", True)
        self.open_btn.setAccessibleName("Open download folder")
        self.open_btn.setToolTip("Open download folder")
        self.open_btn.clicked.connect(lambda *_: self.open_folder_requested.emit(self.tid))
        actions_lay.addWidget(self.open_btn)

        self.details_btn = QPushButton()
        self.details_btn.setObjectName("CardAction")
        self.details_btn.setIcon(self._icon("info.svg"))
        self.details_btn.setIconSize(QSize(16, 16))
        self.details_btn.setCursor(Qt.PointingHandCursor)
        set_fluent_property(self.details_btn, "fluentIconOnly", True)
        self.details_btn.setAccessibleName("Show download details")
        self.details_btn.setToolTip("Show download details")
        self.details_btn.clicked.connect(lambda *_: self.details_requested.emit(self.tid))
        actions_lay.addWidget(self.details_btn)

        active_states = {
            "DOWNLOADING", "EXTRACTING", "RESOLVING", "PREPARING",
            "RETRYING", "VERIFYING", "REFRESHING",
        }
        self.action_btn = QPushButton()
        self.action_btn.setObjectName("CardAction")
        self.action_btn.setIcon(self._icon("pause.svg" if state_str in active_states else "play.svg"))
        self.action_btn.setIconSize(QSize(15, 15))
        self.action_btn.setCursor(Qt.PointingHandCursor)
        set_fluent_property(self.action_btn, "fluentIconOnly", True)
        self.action_btn.setAccessibleName("Pause download" if state_str in active_states else "Start download")
        self.action_btn.setToolTip(self.action_btn.accessibleName())
        self.action_btn.clicked.connect(lambda *_: self._toggle())
        actions_lay.addWidget(self.action_btn)

        self.cancel_btn = QPushButton()
        self.cancel_btn.setObjectName("CardAction")
        self.cancel_btn.setProperty("danger", True)
        self.cancel_btn.setIcon(self._icon("close.svg"))
        self.cancel_btn.setIconSize(QSize(15, 15))
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        set_fluent_property(self.cancel_btn, "fluentIconOnly", True)
        self.cancel_btn.setAccessibleName("Remove download")
        self.cancel_btn.setToolTip("Remove download")
        self.cancel_btn.clicked.connect(lambda *_: self.remove_requested.emit(self.tid))
        actions_lay.addWidget(self.cancel_btn)

        main_lay.addLayout(actions_lay)
        self.update_ui(t_obj)

    def _icon(self, name):
        icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icons", name)
        return QIcon(icon_path)

    def set_file_icon(self, filename):
        name = (filename or "").lower()
        ext = name.rsplit(".", 1)[-1] if "." in name else ""
        icon_name = "folder.svg"
        file_type = "other"
        if ext in ("mp4", "mkv", "avi", "mov", "webm", "wmv", "flv", "ts"):
            icon_name = "video.svg"
            file_type = "video"
        elif ext in ("mp3", "wav", "flac", "m4a", "aac", "ogg", "wma"):
            icon_name = "music.svg"
            file_type = "music"
        elif ext in ("pdf", "doc", "docx", "txt", "epub", "pptx", "xlsx", "csv", "rtf"):
            icon_name = "document.svg"
            file_type = "document"
        elif ext in ("zip", "rar", "7z", "tar", "gz", "bz2", "xz"):
            icon_name = "archive.svg"
            file_type = "archive"
        elif ext in ("exe", "msi", "bin", "sh", "dmg", "deb", "rpm", "apk"):
            icon_name = "program.svg"
            file_type = "program"
        self.icon_lbl.setProperty("fileType", file_type)
        self.icon_lbl.style().unpolish(self.icon_lbl)
        self.icon_lbl.style().polish(self.icon_lbl)
        self.icon_lbl.setPixmap(self._icon(icon_name).pixmap(QSize(19, 19)))

    def _toggle(self):
        t = self.mgr.tasks.get(self.tid)
        if not t:
            return
        state_str = t.state.name if hasattr(t.state, "name") else str(t.state)
        active_states = {
            "DOWNLOADING", "EXTRACTING", "RESOLVING", "PREPARING",
            "RETRYING", "VERIFYING", "REFRESHING",
        }
        if state_str in active_states:
            self.mgr.pause_task(self.tid)
        elif state_str in ("PAUSED", "ERROR", "STOPPED", "VERIFY_FAILED"):
            self.retry_requested.emit(self.tid)
        else:
            self.mgr.start_task(self.tid)

    def update_ui(self, t, dl=None, tot=None, spd=None):
        self.name_lbl.setText(t.filename)
        state_str = t.state.name if hasattr(t.state, "name") else str(t.state)
        status = friendly_state(t.state)
        if getattr(t, "deferred", False):
            status = "Saved for later"
            state_str = "DEFERRED"
        elif state_str == "QUEUED":
            priority = getattr(t, "priority", 0)
            if priority == 2:
                status += " · Urgent"
            elif priority == 1:
                status += " · High"
        if state_str == "COMPLETE" and getattr(t, "integrity_status", "") == "verified":
            status += " · Verified"
        error = redact_text_urls(getattr(t, "error_message", "") or "")
        if error and state_str in ("ERROR", "STOPPED", "VERIFY_FAILED"):
            summary = " ".join(error.splitlines())
            if len(summary) > 48:
                summary = summary[:45].rstrip() + "…"
            status = f"{status}: {summary}"

        self.status_lbl.setText(status.upper())
        self.status_lbl.setProperty("state", state_str.lower())
        self.status_lbl.style().unpolish(self.status_lbl)
        self.status_lbl.style().polish(self.status_lbl)
        self.status_lbl.setToolTip(error)

        self.progress.setProperty("state", state_str.lower())
        self.progress.style().unpolish(self.progress)
        self.progress.style().polish(self.progress)

        self.name_lbl.setToolTip(t.filename)
        tooltip = t.filename + (f"\n{error}" if error else "")
        self.setToolTip(tooltip)

        is_deferred = bool(getattr(t, "deferred", False))
        dl = dl if dl is not None else getattr(t, "downloaded", 0)
        tot = tot if tot is not None else getattr(t, "total_size", 0)

        if tot > 0:
            pct = max(0, min(100, int((dl / tot) * 100)))
            self.progress.setValue(pct)
            self.pct_lbl.setText(f"{pct}%")
            self.size_lbl.setText(f"{fmt_size(dl)} / {fmt_size(tot)}")
        else:
            self.progress.setValue(100 if state_str == "COMPLETE" else 0)
            self.pct_lbl.setText("100%" if state_str == "COMPLETE" else "—")
            self.size_lbl.setText(fmt_size(dl))

        spd = spd if spd is not None else getattr(t, "speed", 0)
        self.speed_lbl.setText(fmt_speed(spd) if spd > 0 else "")
        if spd > 0 and tot > 0 and tot > dl:
            eta = (tot - dl) / spd
        else:
            eta = getattr(t, "eta_seconds", 0)
        self.eta_lbl.setText(f"ETA {fmt_eta(eta)}" if eta > 0 else "")

        active_states = {
            "DOWNLOADING", "EXTRACTING", "RESOLVING", "PREPARING",
            "RETRYING", "VERIFYING", "REFRESHING",
        }
        if getattr(t, "deferred", False):
            self.size_lbl.setText("Waiting in Later · not downloading")
        elif state_str == "QUEUED":
            self.size_lbl.setText("Waiting in download queue")
        elif state_str == "IDLE":
            self.size_lbl.setText("Ready to download")

        show_live_metrics = state_str in active_states
        for label in (self.conn_lbl, self.speed_lbl, self.eta_lbl):
            label.setVisible(show_live_metrics)

        seg_states = getattr(t, "_segment_states", {}) or {}
        if state_str == "DOWNLOADING" and seg_states:
            ordered = [seg_states[k] for k in sorted(seg_states.keys())]
            self.segment_strip.set_states(ordered)
            self.segment_strip.show()
            active = sum(1 for s in ordered if s == "active")
            self.conn_lbl.setText(f"{active}/{len(ordered)} streams")
        else:
            self.segment_strip.hide()
            if state_str == "COMPLETE":
                self.conn_lbl.setText("Complete")
            else:
                self.conn_lbl.setText(f"{getattr(t, 'num_segments', 1)} streams")

        if is_deferred:
            self.action_btn.setIcon(self._icon("play.svg"))
            self.action_btn.setToolTip("Saved for later; use Download later items in the Later section")
            self.action_btn.setEnabled(False)
        elif state_str in active_states:
            self.action_btn.setIcon(self._icon("pause.svg"))
            self.action_btn.setToolTip("Pause download")
            self.action_btn.setEnabled(True)
        elif state_str == "COMPLETE":
            self.action_btn.setIcon(self._icon("check.svg"))
            self.action_btn.setToolTip("Download complete")
            self.action_btn.setEnabled(False)
        else:
            self.action_btn.setIcon(self._icon("play.svg"))
            self.action_btn.setToolTip("Start or resume download")
            self.action_btn.setEnabled(True)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        event.ignore()

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        event.ignore()

    def contextMenuEvent(self, event):
        super().contextMenuEvent(event)
        event.ignore()
