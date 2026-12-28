"""ANIMUSVAULT product identity and shared visual tokens."""
from __future__ import annotations

import os
import sys

from pyside6_fluent_ui.tokens import ResolvedTheme, TokenRepository


APP_NAME = "ANIMUSVAULT"
APP_VERSION = "1.0.0"
PRIMARY_TAGLINE = "EXTRACT ANYTHING. LEAVE NO TRACE."
SECONDARY_TAGLINE = "EVERY LINK HAS A TARGET."
BRAND_RED = "#C82337"
BRAND_RED_HOVER = "#E03146"
BRAND_RED_BRIGHT = "#F05668"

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
    "window_background": "#0B0C10",
    "canvas_background": "#0E1015",
    "surface_background": "#13151C",
    "surface_background_hover": "#1A1D27",
    "surface_background_pressed": "#222633",
    "surface_background_selected": "#241419",
    "surface_secondary": "#0F1117",
    "surface_tertiary": "#171A23",
    "surface_elevated": "#1F2330",
    "surface_disabled": "#12141A",
    "card_background": "#13161E",
    "card_background_hover": "#191D28",
    "card_background_pressed": "#212634",
    "card_background_selected": "#26151B",
    "text_primary": "#F5F6F8",
    "text_secondary": "#B9BECA",
    "text_tertiary": "#8B92A3",
    "text_quaternary": "#636A7B",
    "text_disabled": "#525866",
    "link": BRAND_RED_BRIGHT,
    "link_hover": "#FF7585",
    "link_pressed": "#B51E30",
    "border_primary": "#262B38",
    "border_hover": "#3A4154",
    "border_pressed": "#6E2330",
    "border_selected": BRAND_RED,
    "border_subtle": "#1E222E",
    "border_tertiary": "#181B24",
    "border_disabled": "#1A1D26",
    "border_accessible": "#9BA3B4",
    "focus_border": "#F5F6F8",
    "focus_inner": "#08090C",
    "subtle_hover": "#161922",
    "subtle_pressed": "#1E222E",
    "subtle_selected": "#241419",
    "brand_background": BRAND_RED,
    "brand_background_hover": BRAND_RED_HOVER,
    "brand_background_pressed": "#A51B2C",
    "brand_background_selected": "#BA2032",
    "brand_background_subtle": "#221217",
    "brand_background_subtle_hover": "#331720",
    "brand_background_subtle_pressed": "#1B0F13",
    "brand_foreground": BRAND_RED_BRIGHT,
    "brand_foreground_secondary": "#F87E8C",
    "brand_border": BRAND_RED_BRIGHT,
    "brand_border_subtle": "#5A212B",
    "selection_strong_background": BRAND_RED,
    "selection_strong_foreground": "#FFFFFF",
    "selection_subtle_background": "#241419",
    "selection_subtle_foreground": "#F5F6F8",
    "shell_workbench_background": "#0B0C10",
    "shell_window_border_active": "#383F52",
    "shell_window_border_inactive": "#232734",
    "shell_sidebar_background": "#0F1117",
    "shell_sidebar_border": "#1E222E",
    "shell_panel_background": "#0B0C10",
    "shell_panel_border": "#1E222E",
    "shell_title_background_active": "#0E1016",
    "shell_title_foreground_active": "#F5F6F8",
    "shell_title_background_inactive": "#0B0C10",
    "shell_title_foreground_inactive": "#7B8294",
    "shell_title_border": "#1E222E",
    "shell_title_command_background": "#171A23",
    "shell_title_command_hover": "#232836",
    "shell_title_command_pressed": "#13151C",
    "shell_title_command_focus": BRAND_RED_BRIGHT,
    "shell_activity_background": "#0D0F14",
    "shell_activity_foreground": "#F5F6F8",
    "shell_activity_foreground_inactive": "#7B8294",
    "shell_activity_border": "#1E222E",
    "shell_activity_indicator": BRAND_RED_BRIGHT,
    "shell_activity_indicator_focus": "#F5F6F8",
    "shell_activity_hover": "#161922",
    "shell_activity_pressed": "#1E222E",
    "shell_activity_badge_background": BRAND_RED,
    "shell_activity_badge_foreground": "#FFFFFF",
    "shell_status_background": "#0E1016",
    "shell_status_foreground": "#B9BECA",
    "shell_status_border": "#1E222E",
    "shell_status_item_hover": "#1A1D27",
    "shell_status_item_pressed": "#13151C",
    "shell_status_item_focus": BRAND_RED_BRIGHT,
    "shell_status_warning_background": "#8A6216",
    "shell_status_warning_foreground": "#FFFFFF",
    "shell_status_danger_background": "#B52030",
    "shell_status_danger_hover": "#D12B3D",
    "shell_status_danger_pressed": "#961A27",
    "shell_status_danger_foreground": "#FFFFFF",
    "shell_status_progress_foreground": "#FFFFFF",
}


class AnimusVaultTokenRepository(TokenRepository):
    """Apply the ANIMUSVAULT palette over Fluent's reusable component tokens."""

    def resolve(self, theme: str, *, shell_profile: str | None = "fluent-workbench") -> ResolvedTheme:
        resolved = super().resolve(theme, shell_profile=shell_profile)
        return resolved.with_alias_overrides(BRAND_THEME_OVERRIDES, name=f"animusvault-{theme}")
