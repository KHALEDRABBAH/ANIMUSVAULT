"""Torrent file selection dialog."""

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout
from pyside6_fluent_ui.style import set_fluent_property
from engine.utils import fmt_size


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


def show_torrent_dialog(self, tid, files, callback):
    dialog = TorrentSelectionDialog(files, self)
    if dialog.exec_() == QDialog.Accepted:
        selected = dialog.get_selected()
        callback(selected)
    else:
        # User cancelled or closed the window. Proceed with default (all selected).
        callback('')


__all__ = ["TorrentSelectionDialog", "show_torrent_dialog"]
