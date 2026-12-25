import os

from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QIcon
from utils import fmt_size, fmt_speed, fmt_eta, friendly_state
from integrity import redact_text_urls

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
        self.setObjectName('DownloadCard')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.setMinimumHeight(88)
        main_lay = QHBoxLayout(self)
        main_lay.setContentsMargins(12, 10, 12, 10)
        main_lay.setSpacing(12)

        self.icon_lbl = QLabel()
        self.icon_lbl.setObjectName("FileTypeIcon")
        self.icon_lbl.setProperty("fileType", "other")
        self.icon_lbl.setAlignment(Qt.AlignCenter)
        self.icon_lbl.setFixedSize(46, 46)
        self.set_file_icon(t_obj.filename)
        main_lay.addWidget(self.icon_lbl)

        center_lay = QVBoxLayout()
        center_lay.setContentsMargins(0, 0, 0, 0)
        center_lay.setSpacing(5)
        top_info = QHBoxLayout()
        top_info.setSpacing(10)
        self.name_lbl = QLabel(t_obj.filename)
        self.name_lbl.setObjectName("DownloadTitle")
        self.name_lbl.setMinimumWidth(0)
        self.name_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)

        state_str = t_obj.state.name if hasattr(t_obj.state, "name") else str(t_obj.state)
        self.status_lbl = QLabel(friendly_state(t_obj.state).upper())
        self.status_lbl.setObjectName("DownloadStatus")
        self.status_lbl.setAlignment(Qt.AlignCenter)
        self.status_lbl.setProperty("state", state_str.lower())
        self.status_lbl.setContentsMargins(7, 3, 7, 3)
        top_info.addWidget(self.name_lbl, 1)
        top_info.addStretch()
        top_info.addWidget(self.status_lbl)
        center_lay.addLayout(top_info)

        self.progress = QProgressBar()
        self.progress.setObjectName("DownloadProgress")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        center_lay.addWidget(self.progress)

        bottom_info = QHBoxLayout()
        bottom_info.setSpacing(10)
        self.size_lbl = QLabel('Ready')
        self.speed_lbl = QLabel('—')
        self.eta_lbl = QLabel('—')
        self.conn_lbl = QLabel('— connections')
        for lbl in (self.size_lbl, self.speed_lbl, self.eta_lbl, self.conn_lbl):
            lbl.setObjectName("DownloadMeta")

        bottom_info.addWidget(self.size_lbl)
        bottom_info.addWidget(self.conn_lbl)
        bottom_info.addStretch()
        bottom_info.addWidget(self.speed_lbl)
        bottom_info.addWidget(self.eta_lbl)
        center_lay.addLayout(bottom_info)
        main_lay.addLayout(center_lay, stretch=1)

        self.open_btn = QPushButton()
        self.open_btn.setObjectName("CardAction")
        self.open_btn.setIcon(self._icon("folder.svg"))
        self.open_btn.setIconSize(QSize(18, 18))
        set_fluent_property(self.open_btn, "fluentIconOnly", True)
        self.open_btn.setAccessibleName("Open download folder")
        self.open_btn.setToolTip("Open download folder")
        self.open_btn.clicked.connect(lambda *_: self.open_folder_requested.emit(self.tid))
        main_lay.addWidget(self.open_btn)

        self.details_btn = QPushButton()
        self.details_btn.setObjectName("CardAction")
        self.details_btn.setIcon(self._icon("info.svg"))
        self.details_btn.setIconSize(QSize(18, 18))
        set_fluent_property(self.details_btn, "fluentIconOnly", True)
        self.details_btn.setAccessibleName("Show download details")
        self.details_btn.setToolTip("Show download details")
        self.details_btn.clicked.connect(lambda *_: self.details_requested.emit(self.tid))
        main_lay.addWidget(self.details_btn)

        active_states = {
            'DOWNLOADING', 'EXTRACTING', 'RESOLVING', 'PREPARING',
            'RETRYING', 'VERIFYING', 'REFRESHING',
        }
        self.action_btn = QPushButton()
        self.action_btn.setObjectName("CardAction")
        self.action_btn.setIcon(self._icon("pause.svg" if state_str in active_states else "play.svg"))
        self.action_btn.setIconSize(QSize(17, 17))
        set_fluent_property(self.action_btn, "fluentIconOnly", True)
        self.action_btn.setAccessibleName("Pause download" if state_str in active_states else "Start download")
        self.action_btn.setToolTip(self.action_btn.accessibleName())
        self.action_btn.clicked.connect(lambda *_: self._toggle())
        main_lay.addWidget(self.action_btn)

        self.cancel_btn = QPushButton()
        self.cancel_btn.setObjectName("CardAction")
        self.cancel_btn.setProperty("danger", True)
        self.cancel_btn.setIcon(self._icon("close.svg"))
        self.cancel_btn.setIconSize(QSize(17, 17))
        set_fluent_property(self.cancel_btn, "fluentIconOnly", True)
        self.cancel_btn.setAccessibleName("Remove download")
        self.cancel_btn.setToolTip("Remove download")
        self.cancel_btn.clicked.connect(lambda *_: self.remove_requested.emit(self.tid))
        main_lay.addWidget(self.cancel_btn)
        self.update_ui(t_obj)

    def _icon(self, name):
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", name)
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
        self.icon_lbl.setPixmap(self._icon(icon_name).pixmap(QSize(20, 20)))

    def _toggle(self):
        t = self.mgr.tasks.get(self.tid)
        if not t: return
        state_str = t.state.name if hasattr(t.state, "name") else str(t.state)
        active_states = {
            'DOWNLOADING', 'EXTRACTING', 'RESOLVING', 'PREPARING',
            'RETRYING', 'VERIFYING', 'REFRESHING',
        }
        if state_str in active_states:
            self.mgr.pause_task(self.tid)
        elif state_str in ('PAUSED', 'ERROR', 'STOPPED', 'VERIFY_FAILED'):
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
        # P0-E: show verification result next to the completed state
        if state_str == 'COMPLETE' and getattr(t, 'integrity_status', '') == 'verified':
            status += "  ·  Verified"
        error = redact_text_urls(getattr(t, 'error_message', '') or '')
        if error and state_str in ('ERROR', 'STOPPED', 'VERIFY_FAILED'):
            summary = " ".join(error.splitlines())
            if len(summary) > 72:
                summary = summary[:69].rstrip() + "..."
            status = f"{status}: {summary}"
        self.status_lbl.setText(status.upper())
        self.status_lbl.setProperty("state", state_str.lower())
        self.status_lbl.style().unpolish(self.status_lbl)
        self.status_lbl.style().polish(self.status_lbl)
        self.status_lbl.setToolTip(error)
        self.name_lbl.setToolTip(t.filename)
        tooltip = t.filename
        if error:
            tooltip += f"\n{error}"
        self.setToolTip(tooltip)
        is_deferred = bool(getattr(t, "deferred", False))
        self.action_btn.setEnabled(not is_deferred)
        if is_deferred:
            self.action_btn.setAccessibleName("Start later downloads from the Later section")
            self.action_btn.setToolTip(self.action_btn.accessibleName())
        
        dl = dl if dl is not None else getattr(t, 'downloaded', 0)
        tot = tot if tot is not None else getattr(t, 'total_size', 0)
        
        if tot > 0:
            pct = int((dl / tot) * 100)
            self.progress.setValue(pct)
            self.size_lbl.setText(f"{fmt_size(dl)} / {fmt_size(tot)}")
        else:
            self.progress.setValue(0)
            self.size_lbl.setText(fmt_size(dl))
            
        spd = spd if spd is not None else getattr(t, 'speed', 0)
        self.speed_lbl.setText(fmt_speed(spd))
        
        # Recalculate ETA if we use spd and tot
        if spd > 0 and tot > 0 and tot > dl:
            eta = (tot - dl) / spd
        else:
            eta = getattr(t, 'eta_seconds', 0)

        self.eta_lbl.setText(fmt_eta(eta) if eta > 0 else '--:--')
        
        active_states = {
            'DOWNLOADING', 'EXTRACTING', 'RESOLVING', 'PREPARING',
            'RETRYING', 'VERIFYING', 'REFRESHING',
        }
        if getattr(t, "deferred", False):
            self.size_lbl.setText('Waiting in Later · not downloading')
        elif state_str == 'QUEUED':
            self.size_lbl.setText('Waiting in download queue')
        elif state_str == 'IDLE':
            self.size_lbl.setText('Ready to download')

        # Transfer details only appear while they carry useful information.
        show_live_metrics = state_str in active_states
        for label in (self.conn_lbl, self.speed_lbl, self.eta_lbl):
            label.setVisible(show_live_metrics)

        if state_str == 'DOWNLOADING':
            seg_states = getattr(t, '_segment_states', {})
            active = sum(1 for s in seg_states.values() if s == 'active')
            total = getattr(t, 'num_segments', 1)
            self.conn_lbl.setText(f'{active}/{total} connections')
        elif state_str == 'COMPLETE':
            self.conn_lbl.setText('Transfer complete')
        else:
            self.conn_lbl.setText(f'{getattr(t, "num_segments", 1)} connections')

        if is_deferred:
            self.action_btn.setIcon(self._icon("play.svg"))
            self.action_btn.setAccessibleName("Saved for later; start from the Later section")
            self.action_btn.setToolTip("Saved for later; use Download later items in the Later section")
            self.action_btn.setEnabled(False)
        elif state_str in ('DOWNLOADING', 'EXTRACTING', 'RESOLVING',
                         'PREPARING', 'RETRYING', 'VERIFYING', 'REFRESHING'):
            self.action_btn.setIcon(self._icon("pause.svg"))
            self.action_btn.setAccessibleName("Pause download")
            self.action_btn.setToolTip("Pause download")
        elif state_str == 'COMPLETE':
            self.action_btn.setIcon(self._icon("check.svg"))
            self.action_btn.setAccessibleName("Download complete")
            self.action_btn.setToolTip("Download complete")
            self.action_btn.setEnabled(False)
        else:
            self.action_btn.setIcon(self._icon("play.svg"))
            self.action_btn.setAccessibleName("Start or resume download")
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
