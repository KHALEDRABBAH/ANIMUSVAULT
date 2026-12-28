
import sys, os
print('A')
try:
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    from ui.gui_fluent import MainWindow
    from engine.downloader import DownloadManager
    from engine.scheduler import Scheduler
    from pyside6_fluent_ui.tokens import TokenRepository
    from pyside6_fluent_ui.theme import FluentThemeManager, ThemeMode
    from pathlib import Path
    app_dir = os.path.dirname(os.path.abspath('main.py'))
    repo = TokenRepository.from_skill_root(Path(app_dir) / 'pyside6_fluent_ui')
    qss_template = Path(app_dir) / 'pyside6_fluent_ui' / 'fluent.qss.in'
    print('B')
    theme_manager = FluentThemeManager(app, repo, qss_template=qss_template, mode=ThemeMode.SYSTEM)
    mgr = DownloadManager()
    sched = Scheduler(mgr)
    print('C')
    win = MainWindow(mgr, theme_manager, sched)
    print('MainWindow initialized successfully.')
except Exception as e:
    import traceback
    traceback.print_exc()

