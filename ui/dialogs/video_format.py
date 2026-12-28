"""Video format, audio, subtitle, and clip-trim dialog."""

import os
from PySide6.QtCore import (
    QBuffer,
    QIODevice,
    QSize,
    Qt,
    QUrl,
)
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (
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
    QVBoxLayout,
)
from pyside6_fluent_ui.style import set_fluent_property
from ui._shared import _tr


class VideoFormatDialog(QDialog):
    """Choose an actual yt-dlp source format before a video is queued."""

    def __init__(self, result, default_quality="ask", save_dir="", parent=None):
        super().__init__(parent)
        from engine.video_formats import build_video_format_choices, find_ffmpeg, preferred_choice_index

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
        from engine.integrity import redact_url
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

        from engine.video_formats import format_timecode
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

        self.sponsorblock_cb = QCheckBox(_tr("Remove sponsors & self-promo (SponsorBlock)"))
        self.sponsorblock_cb.setEnabled(self._ffmpeg_available)
        form.addWidget(self.sponsorblock_cb, 11, 1)

        from engine.whisper_subs import find_whisper_backend
        _wb = find_whisper_backend()
        self.whisper_srt_cb = QCheckBox(
            _tr("Auto-generate local SRT subtitles (Whisper AI)")
            if _wb else _tr("Auto-generate SRT subtitles (install faster-whisper)")
        )
        self.whisper_srt_cb.setEnabled(_wb is not None)
        form.addWidget(self.whisper_srt_cb, 12, 1)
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
                from engine.video_formats import format_timecode
                self.trim_status_label.setText(
                    f"{_tr('Full video')}: {format_timecode(self._video_duration)}"
                )
            else:
                self.trim_status_label.setText("")
            self.trim_status_label.setStyleSheet("")
            return
        from engine.video_formats import validate_clip_range, format_timecode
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
        from engine.downloader import _sanitize_filename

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
            from engine.video_formats import validate_clip_range, format_timecode_filename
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
            "sponsorblock": self.sponsorblock_cb.isChecked(),
            "whisper_srt": self.whisper_srt_cb.isChecked(),
        }
        self.accept()

    def done(self, result):
        reply = getattr(self, "_thumbnail_reply", None)
        if reply is not None and not reply.isFinished():
            reply.abort()
        super().done(result)


__all__ = ['VideoFormatDialog']
