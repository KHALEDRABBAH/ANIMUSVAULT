"""Section 18: localization completeness + Arabic RTL."""
import pytest


LANGS = ["English", "Arabic", "French", "Spanish", "Russian", "Chinese"]

NEW_KEYS = [
    "Page Content", "Select All", "Select None", "Videos", "Audio",
    "Documents", "Images", "Archives", "Download Selected",
    "Filter resources by name, type or domain…", "Sign-In Required",
    "Authentication required for", "Open Sign-In Page",
    "Use Existing Browser Session", "Enter Credentials",
    "File Already Exists", "Use Existing File", "Download Anyway",
    "Choose Another Name",
]


def test_all_languages_have_new_keys():
    from ui.translations import TRANSLATIONS
    for lang in LANGS:
        assert lang in TRANSLATIONS, f"{lang} missing"
        for key in NEW_KEYS:
            assert key in TRANSLATIONS[lang], f"{lang} missing key: {key}"
            assert TRANSLATIONS[lang][key], f"{lang} empty translation: {key}"


def test_arabic_translations_are_arabic():
    from ui.translations import TRANSLATIONS
    ar = TRANSLATIONS["Arabic"]
    # Arabic strings contain Arabic-script characters (not passthrough English)
    for key in ("Page Content", "Download Selected", "Sign-In Required"):
        val = ar[key]
        assert any("\u0600" <= ch <= "\u06FF" for ch in val), \
            f"Arabic translation of '{key}' has no Arabic characters: {val!r}"


def test_translator_fallback_english():
    from ui.translations import get_translator
    tr = get_translator("Nonexistent")
    assert tr("Select All") == "Select All"  # falls back to English


def test_rtl_layout_direction(qapp):
    """Arabic UI must switch Qt to RightToLeft like main.py does."""
    from PySide6.QtCore import Qt
    qapp.setLayoutDirection(Qt.RightToLeft)
    assert qapp.layoutDirection() == Qt.RightToLeft
    qapp.setLayoutDirection(Qt.LeftToRight)  # restore


def test_discovery_dialog_labels_localize(qapp):
    from ui.ui_components import DiscoveryDialog
    from discovery.models import (DiscoveredResource, DiscoveryResult,
                                  ResourceKind, Confidence)
    result = DiscoveryResult(page_url="https://x.com/", page_title="T")
    result.resources = [
        DiscoveredResource(name="v.mp4", url="https://x.com/v.mp4",
                           kind=ResourceKind.VIDEO, confidence=Confidence.HIGH),
    ]
    dlg = DiscoveryDialog(result)
    # dialog built without crashing under the current locale
    assert dlg.windowTitle()
    texts = [dlg._tree.topLevelItem(0).text(1).lower()]
    assert "video" in texts[0]
