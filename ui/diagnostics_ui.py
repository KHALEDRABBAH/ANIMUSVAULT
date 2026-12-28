import sys
import threading
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QTextBrowser, 
    QPushButton, QApplication
)
from PySide6.QtCore import Qt
from pyside6_fluent_ui.style import set_fluent_property
from ui.app_brand import APP_NAME

class DiagnosticsDialog(QDialog):
    def __init__(self, mgr, parent=None):
        super().__init__(parent)
        self.mgr = mgr
        self.setWindowTitle(f"{APP_NAME} · Diagnostics")
        self.setMinimumSize(700, 500)
        set_fluent_property(self, "fluentRole", "dialog")
        
        main_lay = QVBoxLayout(self)
        main_lay.setContentsMargins(18, 16, 18, 14)
        main_lay.setSpacing(12)
        
        header = QLabel("SYSTEM DIAGNOSTICS")
        header.setObjectName("DiagnosticsTitle")
        main_lay.addWidget(header)
        
        self.output = QTextBrowser()
        self.output.setObjectName("DiagnosticsOutput")
        main_lay.addWidget(self.output)
        
        btn_lay = QHBoxLayout()
        
        copy_btn = QPushButton("Copy Support Bundle")
        set_fluent_property(copy_btn, "fluentAppearance", "primary")
        copy_btn.clicked.connect(lambda *_: self._copy_bundle())
        btn_lay.addWidget(copy_btn)
        
        btn_lay.addStretch()
        
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(lambda *_: self.accept())
        btn_lay.addWidget(close_btn)
        
        main_lay.addLayout(btn_lay)
        
        self._refresh()

    def _refresh(self):
        import platform
        import os
        
        lines = []
        lines.append("=== SYSTEM INFO ===")
        lines.append(f"OS: {platform.system()} {platform.release()} ({platform.version()})")
        lines.append(f"Python: {sys.version.split(' ')[0]}")
        
        lines.append("\n=== APPLICATION STATE ===")
        lines.append(f"Active Threads: {threading.active_count()}")
        try:
            import psutil
            process = psutil.Process(os.getpid())
            mem = process.memory_info().rss / (1024 * 1024)
            lines.append(f"Memory Usage: {mem:.2f} MB")
        except ImportError:
            lines.append("Memory Usage: Unavailable (psutil is not installed)")
        
        lines.append("\n=== DOWNLOAD MANAGER ===")
        lines.append(f"Total Tasks: {len(self.mgr.tasks)}")
        lines.append(
            f"Concurrent Downloads: {self.mgr.max_parallel} overall / "
            f"{self.mgr.max_parallel_per_host} per source host"
        )
        active_states = {"DOWNLOADING", "PREPARING", "RESOLVING", "EXTRACTING",
                         "RETRYING", "REFRESHING", "VERIFYING"}
        active_tasks = [t for t in self.mgr.tasks.values()
                        if getattr(getattr(t, "state", None), "name", "") in active_states]
        lines.append(f"Active Tasks: {len(active_tasks)}")
        from engine.utils import fmt_speed
        lines.append(f"Current Aggregate Speed: {fmt_speed(self.mgr.get_total_speed())}")
        global_limit = int(getattr(self.mgr, "_global_speed_limit", 0) or 0)
        lines.append("Global Speed Limit: Unlimited" if global_limit <= 0 else
                     f"Global Speed Limit: {global_limit / 1024:.1f} KiB/s")
        lines.append(f"HTTP/yt-dlp Budget: {self.mgr._bandwidth_limiter.limit_bps / 1024:.1f} KiB/s")
        lines.append(f"aria2 Budget: {self.mgr._aria2_speed_budget_bps / 1024:.1f} KiB/s")
        segment_count = sum(
            sum(1 for state in getattr(task, "_segment_states", {}).values() if state == "active")
            for task in active_tasks
        )
        lines.append(f"Active HTTP Segments: {segment_count} (aria2 connection count is not exposed)")
        error_count = sum(1 for task in self.mgr.tasks.values()
                          if getattr(getattr(task, "state", None), "name", "") == "ERROR")
        lines.append(f"Failed Tasks: {error_count}")

        lines.append("\n=== MEDIA TOOLS ===")
        try:
            import yt_dlp
            lines.append(f"yt-dlp: {getattr(yt_dlp.version, '__version__', 'installed')}")
        except Exception as exc:
            lines.append(f"yt-dlp: unavailable ({type(exc).__name__})")
        try:
            from engine.video_formats import find_ffmpeg
            ffmpeg = find_ffmpeg()
            lines.append(f"FFmpeg: {ffmpeg or 'unavailable'}")
        except Exception:
            lines.append("FFmpeg: unavailable")
        import shutil
        lines.append(f"JavaScript runtime: {shutil.which('deno') or shutil.which('node') or 'not found'}")
        try:
            import importlib.util
            lines.append(f"yt-dlp EJS: {'installed' if importlib.util.find_spec('yt_dlp_ejs') else 'not found'}")
        except (ImportError, ValueError):
            lines.append("yt-dlp EJS: unavailable")
        
        lines.append("\n=== DATABASE ===")
        try:
            db_size = os.path.getsize(self.mgr.db.db_path) / 1024
            lines.append(f"Database Size: {db_size:.2f} KB")
        except OSError:
            lines.append("Database Size: Unknown")
            
        self.bundle_text = "\n".join(lines)
        self.output.setText(self.bundle_text)

    def _copy_bundle(self):
        QApplication.clipboard().setText(self.bundle_text)
