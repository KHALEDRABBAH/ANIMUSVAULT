# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_data_files

media_datas = []
media_datas += collect_data_files('imageio_ffmpeg', includes=['binaries/*.exe'])
media_datas += collect_data_files('yt_dlp_ejs', includes=['yt/solver/*.js'])

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('assets/branding', 'assets/branding'),
        ('assets/icons', 'assets/icons'),
        ('pyside6_fluent_ui', 'pyside6_fluent_ui'),
        ('browser_extension', 'browser_extension'),
        ('bridge/native_host.py', '.'),
        *media_datas,
    ],
    hiddenimports=[
        'imageio_ffmpeg', 'yt_dlp_ejs', 'requests', 'yt_dlp',
        'authentication.storage',
        'bridge.bridge_protocol', 'bridge.cli', 'bridge.extension_bridge',
        'bridge.ipc_client',
        'bridge.native_messaging', 'bridge.rest_api', 'bridge.mcp_server',
        'discovery.resource_graph',
        'engine.adapters', 'engine.adapters.base', 'engine.adapters.registry',
        'engine.adapters.http_adapter', 'engine.adapters.ytdlp_adapter',
        'engine.adapters.aria2_adapter', 'engine.adapters.stream_adapter',
        'engine.adapters.gallery_adapter',
        'engine.archive_extractor', 'engine.aria2_engine',
        'engine.batch_patterns', 'engine.browser_handler', 'engine.database',
        'engine.debrid', 'engine.download_manager', 'engine.downloader',
        'engine.feeds', 'engine.gallery', 'engine.integrity', 'engine.library',
        'engine.link_resolver', 'engine.media_processor', 'engine.n_m3u8dl',
        'engine.paths', 'engine.plugins', 'engine.post_actions',
        'engine.protocols', 'engine.router', 'engine.scheduler',
        'engine.sharepoint', 'engine.signals', 'engine.site_handlers',
        'engine.state_machine', 'engine.transfer_core',
        'engine.updater', 'engine.utils', 'engine.video_formats',
        'engine.whisper_subs', 'engine.workflows',
        'ui.app_brand', 'ui.app_helpers', 'ui.card_ui',
        'ui.diagnostics_ui', 'ui.gui_fluent', 'ui.help_center_ui',
        'ui.translations', 'ui.ui_components', 'ui._shared',
        'ui.components.drop_basket', 'ui.components.metric_card',
        'ui.components.segment_map', 'ui.components.speed_graph',
        'ui.dialogs.command_palette', 'ui.dialogs.link_grabber',
        'ui.dialogs.resource_inspector', 'ui.dialogs.library_browser',
        'ui.dialogs.automation_studio', 'ui.dialogs.plugin_manager',
        'ui.dialogs.transfer_prompts', 'ui.dialogs.discovery',
        'ui.dialogs.playlist', 'ui.dialogs.video_format',
        'ui.dialogs.settings', 'ui.dialogs.torrent_selection',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PyQt5', 'PyQt6', 'PySide2', 'tkinter', '_tkinter',
        'matplotlib', 'pandas', 'scipy', 'openpyxl',
        'IPython', 'jupyter', 'notebook', 'zmq', 'pytest',
        'torch', 'tensorflow', 'cv2',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ANIMUSVAULT',
    icon='assets/branding/animusvault.ico',
    version='installer/version_info.txt',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ANIMUSVAULT',
)
