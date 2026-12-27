"""Shared helpers for UI dialogs and widgets."""

from downloader import DatabaseManager
from translations import LiveTranslator

_tr = LiveTranslator(lambda: DatabaseManager().get_setting("language", "English"))
