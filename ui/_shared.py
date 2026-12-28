"""Shared helpers for UI dialogs and widgets."""

from engine.downloader import DatabaseManager
from ui.translations import LiveTranslator

_tr = LiveTranslator(lambda: DatabaseManager().get_setting("language", "English"))
