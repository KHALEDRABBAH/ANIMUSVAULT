"""ANIMUSVAULT product identity and shared visual tokens."""
from __future__ import annotations

import os
import sys

from pyside6_fluent_ui.tokens import ResolvedTheme, TokenRepository


APP_NAME = "ANIMUSVAULT"
APP_VERSION = "1.0.0"
PRIMARY_TAGLINE = "EXTRACT ANYTHING. LEAVE NO TRACE."
SECONDARY_TAGLINE = "EVERY LINK HAS A TARGET."
BRAND_RED = "#A51F2C"
BRAND_RED_HOVER = "#C02B38"
BRAND_RED_BRIGHT = "#DF5962"

# Legacy directory names are retained only to keep existing user data,
# credentials, settings, and logs in place after upgrading.
LEGACY_WINDOWS_DATA_DIR = "AssacalimiDownloader"
LEGACY_UNIX_DATA_DIR = ".assacalimidownloader"
LEGACY_INSTANCE_LOCK = ".assacalimi.lock"


def resolve_app_data_dir(*, local: bool = False) -> str:
    """Use the new product folder for fresh installs and reuse an existing one."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA" if local else "APPDATA") or os.path.expanduser("~")
        new_path = os.path.join(base, APP_NAME)
        legacy_path = os.path.join(base, LEGACY_WINDOWS_DATA_DIR)
    else:
        base = os.path.expanduser("~")
        new_path = os.path.join(base, ".animusvault")
        legacy_path = os.path.join(base, LEGACY_UNIX_DATA_DIR)
    if os.path.isdir(legacy_path):
        return legacy_path
    if os.path.isdir(new_path):
        return new_path
    return new_path


BRAND_THEME_OVERRIDES = {
    "window_background": "#101114",
    "canvas_background": "#141518",
    "surface_background": "#191A1E",
    "surface_background_hover": "#222328",
    "surface_background_pressed": "#2C2D32",
    "surface_background_selected": "#2A1C20",
    "surface_secondary": "#151619",
    "surface_tertiary": "#1F2024",
    "surface_elevated": "#28292E",
    "surface_disabled": "#18191C",
    "card_background": "#191A1E",
    "card_background_hover": "#232429",
    "card_background_pressed": "#2C2D32",
    "card_background_selected": "#2A1C20",
    "text_primary": "#F3F2EF",
    "text_secondary": "#C4C3C1",
    "text_tertiary": "#A09FA1",
    "text_quaternary": "#75737A",
    "text_disabled": "#626168",
    "link": BRAND_RED_BRIGHT,
    "link_hover": "#FF6870",
    "link_pressed": "#B81E29",
    "border_primary": "#3B3C42",
    "border_hover": "#5A5B62",
    "border_pressed": "#6B252C",
    "border_selected": BRAND_RED,
    "border_subtle": "#303136",
    "border_tertiary": "#26272B",
    "border_disabled": "#26252A",
    "border_accessible": "#AAA7A8",
    "focus_border": "#F3F1ED",
    "focus_inner": "#090A0C",
    "subtle_hover": "#1A1B20",
    "subtle_pressed": "#24252A",
    "subtle_selected": "#25171A",
    "brand_background": BRAND_RED,
    "brand_background_hover": BRAND_RED_HOVER,
    "brand_background_pressed": "#981923",
    "brand_background_selected": "#A61D28",
    "brand_background_subtle": "#211316",
    "brand_background_subtle_hover": "#32171B",
    "brand_background_subtle_pressed": "#1B1113",
    "brand_foreground": BRAND_RED_BRIGHT,
    "brand_foreground_secondary": "#F2757C",
    "brand_border": BRAND_RED_BRIGHT,
    "brand_border_subtle": "#6B252C",
    "selection_strong_background": BRAND_RED,
    "selection_strong_foreground": "#FFFFFF",
    "selection_subtle_background": "#25171A",
    "selection_subtle_foreground": "#F3F1ED",
    "shell_workbench_background": "#101114",
    "shell_window_border_active": "#505157",
    "shell_window_border_inactive": "#34353A",
    "shell_sidebar_background": "#151619",
    "shell_sidebar_border": "#303136",
    "shell_panel_background": "#141518",
    "shell_panel_border": "#303136",
    "shell_title_background_active": "#151619",
    "shell_title_foreground_active": "#F3F1ED",
    "shell_title_background_inactive": "#141518",
    "shell_title_foreground_inactive": "#929096",
    "shell_title_border": "#303136",
    "shell_title_command_background": "#1F2024",
    "shell_title_command_hover": "#2C2D32",
    "shell_title_command_pressed": "#191A1E",
    "shell_title_command_focus": BRAND_RED_BRIGHT,
    "shell_activity_background": "#121316",
    "shell_activity_foreground": "#F3F1ED",
    "shell_activity_foreground_inactive": "#929096",
    "shell_activity_border": "#303136",
    "shell_activity_indicator": BRAND_RED_BRIGHT,
    "shell_activity_indicator_focus": "#F3F1ED",
    "shell_activity_hover": "#1A1B20",
    "shell_activity_pressed": "#24252A",
    "shell_activity_badge_background": BRAND_RED,
    "shell_activity_badge_foreground": "#FFFFFF",
    "shell_status_background": "#1B1C20",
    "shell_status_foreground": "#CAC9C7",
    "shell_status_border": "#3B3C42",
    "shell_status_item_hover": "#2A2B30",
    "shell_status_item_pressed": "#191A1E",
    "shell_status_item_focus": BRAND_RED_BRIGHT,
    "shell_status_warning_background": "#876018",
    "shell_status_warning_foreground": "#FFFFFF",
    "shell_status_danger_background": "#A9202A",
    "shell_status_danger_hover": "#C72B36",
    "shell_status_danger_pressed": "#8F1A23",
    "shell_status_danger_foreground": "#FFFFFF",
    "shell_status_progress_foreground": "#FFFFFF",
}


class AnimusVaultTokenRepository(TokenRepository):
    """Apply the ANIMUSVAULT palette over Fluent's reusable component tokens."""

    def resolve(self, theme: str, *, shell_profile: str | None = "fluent-workbench") -> ResolvedTheme:
        resolved = super().resolve(theme, shell_profile=shell_profile)
        return resolved.with_alias_overrides(BRAND_THEME_OVERRIDES, name=f"animusvault-{theme}")
