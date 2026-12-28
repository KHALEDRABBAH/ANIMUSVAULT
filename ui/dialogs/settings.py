"""Application settings dialog."""

import logging
import os
import re
from PySide6.QtCore import Qt, QTime, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)
from engine.downloader import DownloadManager
from pyside6_fluent_ui.style import set_fluent_property
from ui._shared import _tr

logger = logging.getLogger(__name__)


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
        self.extras_update_btn = QPushButton(_tr("Update All Extractors"))
        self.extras_update_btn.setToolTip(_tr("Upgrade yt-dlp, yt-dlp-ejs, gallery-dl, and curl-cffi"))
        self.ytdlp_update_status = QLabel("")
        self.ytdlp_update_status.setStyleSheet("color:#A5A2A3;font-size:11px;")
        self.ytdlp_update_btn.clicked.connect(lambda *_: self._run_ytdlp_update(include_extras=False))
        self.extras_update_btn.clicked.connect(lambda *_: self._run_ytdlp_update(include_extras=True))
        upd_row.addWidget(self.ytdlp_update_btn)
        upd_row.addWidget(self.extras_update_btn)
        upd_row.addWidget(self.ytdlp_update_status, 1)
        lay.addLayout(upd_row)

        # --- Power Integrations (Anti-bot, Debrid, Remote Web UI) ---
        from engine.link_resolver import is_curl_cffi_available
        from engine.gallery import is_gallery_dl_available
        from engine.n_m3u8dl import find_n_m3u8dl
        from engine.whisper_subs import find_whisper_backend
        from engine.debrid import SUPPORTED_PROVIDERS, load_debrid_token

        caps = [
            f"curl_cffi: {'OK' if is_curl_cffi_available() else 'missing'}",
            f"gallery-dl: {'OK' if is_gallery_dl_available() else 'missing'}",
            f"N_m3u8DL-RE: {'OK' if find_n_m3u8dl() else 'missing'}",
            f"Whisper: {find_whisper_backend() or 'missing'}",
        ]
        caps_lbl = QLabel(_tr("Optional engines: ") + "  ·  ".join(caps))
        caps_lbl.setStyleSheet("color:#A5A2A3;font-size:11px;")
        lay.addWidget(caps_lbl)

        pot_row = QHBoxLayout()
        pot_row.addWidget(QLabel(_tr("YouTube PO Token URL (bgutil):")))
        self.pot_url_edit = QLineEdit(str(self.mgr.db.get_setting("ytdlp_pot_url", "") or ""))
        self.pot_url_edit.setPlaceholderText("http://127.0.0.1:4416 (optional)")
        pot_row.addWidget(self.pot_url_edit, 1)
        lay.addLayout(pot_row)

        debrid_row = QHBoxLayout()
        debrid_row.addWidget(QLabel(_tr("Debrid Provider:")))
        self.debrid_provider_cb = QComboBox()
        self.debrid_provider_cb.addItem(_tr("Disabled"), "")
        for prov in SUPPORTED_PROVIDERS:
            self.debrid_provider_cb.addItem(prov.replace("_", " ").title(), prov)
        saved_prov = str(self.mgr.db.get_setting("debrid_provider", "") or "")
        dp_idx = self.debrid_provider_cb.findData(saved_prov)
        self.debrid_provider_cb.setCurrentIndex(dp_idx if dp_idx >= 0 else 0)
        debrid_row.addWidget(self.debrid_provider_cb)
        self.debrid_token_edit = QLineEdit(load_debrid_token(saved_prov) if saved_prov else "")
        self.debrid_token_edit.setEchoMode(QLineEdit.Password)
        self.debrid_token_edit.setPlaceholderText(_tr("API token (DPAPI encrypted)"))
        debrid_row.addWidget(self.debrid_token_edit, 1)
        lay.addLayout(debrid_row)

        remote_row = QHBoxLayout()
        self.remote_api_cb = QCheckBox(_tr("Enable local Remote Web UI / REST API (127.0.0.1)"))
        self.remote_api_cb.setChecked(bool(self.mgr.db.get_setting("remote_api_enabled", False)))
        remote_row.addWidget(self.remote_api_cb, 1)
        remote_row.addWidget(QLabel(_tr("Port:")))
        self.remote_api_port = QSpinBox()
        self.remote_api_port.setRange(1024, 65535)
        self.remote_api_port.setValue(int(self.mgr.db.get_setting("remote_api_port", 9910) or 9910))
        remote_row.addWidget(self.remote_api_port)
        lay.addLayout(remote_row)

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
            
    def _run_ytdlp_update(self, include_extras: bool = False):
        import threading
        from engine.updater import upgrade_ytdlp
        self.ytdlp_update_btn.setEnabled(False)
        self.extras_update_btn.setEnabled(False)
        self.ytdlp_update_status.setText(_tr("Updating extractors…"))
        def _worker():
            ok, msg = upgrade_ytdlp(include_extras=include_extras)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self, lambda: (
                self.ytdlp_update_btn.setEnabled(True),
                self.extras_update_btn.setEnabled(True),
                self.ytdlp_update_status.setText(msg),
            ))
        threading.Thread(target=_worker, daemon=True).start()

    def _register_native_host(self):
        from PySide6.QtWidgets import QMessageBox
        from bridge.native_messaging import register_windows_native_host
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
        self.mgr.db.set_setting("ytdlp_pot_url", self.pot_url_edit.text().strip())
        chosen_debrid = self.debrid_provider_cb.currentData() or ""
        self.mgr.db.set_setting("debrid_provider", chosen_debrid)
        if chosen_debrid:
            from engine.debrid import save_debrid_token
            save_debrid_token(chosen_debrid, self.debrid_token_edit.text().strip())
        self.mgr.db.set_setting("remote_api_enabled", self.remote_api_cb.isChecked())
        self.mgr.db.set_setting("remote_api_port", self.remote_api_port.value())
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


__all__ = ['SettingsDialog']
