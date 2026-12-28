"""Playlist selection and quality configuration dialogs."""

import os
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)
from pyside6_fluent_ui.style import set_fluent_property
from ui._shared import _tr
from engine.utils import fmt_size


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
        from engine.video_formats import build_video_format_choices, find_ffmpeg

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


__all__ = ['PlaylistSelectionDialog', 'PlaylistQualityDialog']
