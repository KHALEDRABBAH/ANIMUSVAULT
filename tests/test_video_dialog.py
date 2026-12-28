from engine.link_resolver import ResolvedLink
from ui.ui_components import SettingsDialog, VideoFormatDialog
from engine.downloader import DownloadManager
from PySide6.QtWidgets import QDialog


def test_video_format_dialog_queues_the_exact_selected_source(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr("engine.video_formats.find_ffmpeg", lambda: str(tmp_path / "ffmpeg.exe"))
    result = ResolvedLink(
        original_url="https://video.example/watch/abc",
        direct_url="https://video.example/watch/abc",
        filename="Demo.webm",
        engine="yt-dlp",
        metadata={
            "title": "Demo",
            "channel": "Example channel",
            "duration": 65,
            "formats": [
                {"format_id": "137", "ext": "mp4", "height": 1080,
                 "vcodec": "avc1", "acodec": "none"},
                {"format_id": "22", "ext": "mp4", "height": 720,
                 "vcodec": "avc1", "acodec": "mp4a"},
                {"format_id": "140", "ext": "m4a", "vcodec": "none",
                 "acodec": "mp4a", "abr": 128},
            ],
        },
    )
    dialog = VideoFormatDialog(result, default_quality="ask", save_dir=str(tmp_path))

    assert dialog.format_combo.currentIndex() == -1
    dialog.format_combo.setCurrentIndex(1)
    dialog._accept_selection()

    assert dialog.selection["selector"] == "137+bestaudio"
    assert dialog.selection["save_dir"] == str(tmp_path)
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_settings_persist_balanced_profile_and_runtime_limits(qapp):
    manager = DownloadManager()
    dialog = SettingsDialog(manager)
    dialog.performance_profile.setCurrentIndex(dialog.performance_profile.findData("balanced"))

    assert dialog.max_par.value() == 3
    assert dialog.def_seg.value() == 4
    assert dialog.segmented_cb.isChecked()
    dialog.retry_spin.setValue(5)
    dialog.connect_timeout_spin.setValue(12)
    dialog.read_timeout_spin.setValue(40)
    dialog.save()

    assert manager.db.get_setting("performance_mode") == "balanced"
    assert manager.db.get_setting("max_parallel") == 3
    assert manager.db.get_setting("num_segments") == 4
    assert manager.db.get_setting("max_retries") == 5
    assert manager.db.get_setting("connect_timeout_seconds") == 12
    assert manager.db.get_setting("read_timeout_seconds") == 40
    assert manager.max_retries == 5
    assert manager.connect_timeout == 12
    assert manager.read_timeout == 40
