"""Offscreen smoke tests for Evolution UI dialogs (including Arabic RTL direction)."""
from __future__ import annotations

from PySide6.QtCore import Qt

from engine.database import DatabaseManager
from engine.plugins import PluginRegistry
from ui.dialogs.automation_studio import AutomationStudioDialog
from ui.dialogs.library_browser import LibraryBrowserDialog
from ui.dialogs.plugin_manager import PluginManagerDialog
from ui.dialogs.resource_inspector import ResourceInspectorDialog


def test_evolution_dialogs_instantiate_and_support_rtl(qapp, tmp_path):
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "ui.db"))
        preg = PluginRegistry(plugins_dir=str(tmp_path / "plugins"))

        d_insp = ResourceInspectorDialog()
        d_lib = LibraryBrowserDialog(db=db)
        d_auto = AutomationStudioDialog(db=db)
        d_plug = PluginManagerDialog(registry=preg)

        for dlg in (d_insp, d_lib, d_auto, d_plug):
            dlg.setLayoutDirection(Qt.RightToLeft)
            assert dlg.layoutDirection() == Qt.RightToLeft
            dlg.close()
    finally:
        DatabaseManager.reset_instance()
