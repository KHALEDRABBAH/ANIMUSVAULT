"""
Entry point — logging setup, manager init, GUI launch.
"""
from __future__ import annotations
import logging, os, sys
from logging.handlers import RotatingFileHandler
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from engine.downloader import DownloadManager
from ui.gui_fluent import MainWindow
from engine.scheduler import Scheduler
from ui.app_brand import APP_NAME, LEGACY_INSTANCE_LOCK, resolve_app_data_dir


def setup_logging() -> None:
    log_dir = os.path.join(resolve_app_data_dir(), "logs")
        
    os.makedirs(log_dir, exist_ok=True)

    fh = RotatingFileHandler(
        os.path.join(log_dir, "downloader.log"),
        maxBytes=5*1024*1024, backupCount=3, encoding="utf-8",
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.WARNING)
    ch.setFormatter(logging.Formatter("%(levelname)-8s | %(message)s"))

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(fh)
    root.addHandler(ch)


def main() -> None:
    setup_logging()
    logger = logging.getLogger(__name__)
    logger.info("Starting %s", APP_NAME)

    save_dir = resolve_app_data_dir()
    
    os.makedirs(save_dir, exist_ok=True)
    bridge_info_path = os.path.join(save_dir, ".bridge_info")

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "assets", "branding", "animusvault.ico")
    app.setWindowIcon(QIcon(icon_path))
    
    # Use robust file locking instead of QSharedMemory for Single Instance
    # Keep the shared lock name so an older running instance cannot race this one.
    lock_file_path = os.path.join(save_dir, LEGACY_INSTANCE_LOCK)
    lock_fd = open(lock_file_path, "w")
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(lock_fd.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        # File is locked by another instance.
        logger.info("Another instance is running. Forwarding URLs and exiting.")
        if os.path.exists(bridge_info_path):
            try:
                import json, asyncio, websockets
                with open(bridge_info_path, "r") as f:
                    info = json.load(f)
                
                async def send_ipc():
                    from bridge.bridge_protocol import client_handshake
                    async with websockets.connect(f"ws://127.0.0.1:{info['port']}") as ws:
                        auth = await client_handshake(ws, info["token"])
                        for arg in sys.argv[1:]:
                            if arg.startswith("http") or arg.startswith("magnet:") or arg.endswith(".torrent"):
                                await ws.send(json.dumps({"type": "link", "auth": auth, "url": arg}))
                                await ws.recv()
                
                asyncio.run(send_ipc())
                logger.info("Sent URLs to primary instance.")
            except Exception as e:
                logger.warning(f"Failed to forward URLs via IPC: {e}")
        sys.exit(0)
    
    # If we reached here, this is the primary instance. Clean up stale bridge info.
    if os.path.exists(bridge_info_path):
        try:
            os.remove(bridge_info_path)
        except OSError:
            pass

    manager = DownloadManager(save_dir=save_dir)


    from ui.app_brand import AnimusVaultTokenRepository
    from pyside6_fluent_ui.theme import FluentThemeManager, ThemeMode
    from pyside6_fluent_ui.style import render_qss_file
    from pathlib import Path
    
    app_dir = os.path.dirname(os.path.abspath(__file__))
    repo = AnimusVaultTokenRepository.from_skill_root(Path(app_dir) / "pyside6_fluent_ui")
    qss_template = Path(app_dir) / "pyside6_fluent_ui" / "fluent.qss.in"
    saved_theme = manager.db.get_setting("theme_mode", "dark")
    try:
        initial_theme = ThemeMode(saved_theme)
    except (TypeError, ValueError):
        initial_theme = ThemeMode.DARK
    theme_manager = FluentThemeManager(app, repo, qss_template=qss_template, mode=initial_theme)
    brand_qss_path = Path(app_dir) / "assets" / "branding" / "animusvault.qss"

    def apply_brand_stylesheet(*_args) -> None:
        base_qss = app.styleSheet().split("/* ANIMUSVAULT desktop design tokens */", 1)[0].rstrip()
        brand_qss = render_qss_file(brand_qss_path, theme_manager.current_theme)
        app.setStyleSheet(f"{base_qss}\n{brand_qss}")

    theme_manager.themeChanged.connect(apply_brand_stylesheet)
    # Resolve the theme before rendering the brand stylesheet; current_theme
    # is unset until FluentThemeManager.apply() runs.
    theme_manager.apply()

    scheduler = Scheduler(manager)
    scheduler.start()
    
    lang = manager.db.get_setting("language", "English")
    if lang == "Arabic":
        from PySide6.QtCore import Qt
        app.setLayoutDirection(Qt.RightToLeft)


    window = MainWindow(manager, theme_manager, scheduler)
    window.show()

    logger.info("GUI ready — entering event loop")
    exit_code = app.exec()
    
    scheduler.stop()
    scheduler.join(timeout=2.0)
    
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
