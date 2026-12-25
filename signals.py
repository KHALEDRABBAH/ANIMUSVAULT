from PySide6.QtCore import QObject, Signal

class DownloadSignals(QObject):
    progress = Signal(str, int, int, int)
    segments_updated = Signal(str, list)
    state_changed = Signal(str, object)
    completed = Signal(object)
    error = Signal(str, str)
    filename_resolved = Signal(str, str)
    size_resolved = Signal(str, int)
    torrent_files_ready = Signal(str, list, object)

class ManagerSignals(QObject):
    task_added = Signal(str)
    queue_finished = Signal()
