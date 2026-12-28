"""Canonical product identity constants and OS app-data path resolution.

Pure standard-library module so lower layers (`engine/`, `bridge/`,
`authentication/`) never import from `ui/`.
"""
from __future__ import annotations

import os
import sys

APP_NAME = "ANIMUSVAULT"
APP_VERSION = "1.3.0"

# Legacy directory names are retained only to keep existing user data,
# credentials, settings, and logs in place after upgrading.
LEGACY_WINDOWS_DATA_DIR = "AssacalimiDownloader"
LEGACY_UNIX_DATA_DIR = ".assacalimidownloader"
LEGACY_INSTANCE_LOCK = ".assacalimi.lock"


def resolve_app_data_dir(*, local: bool = False) -> str:
    """Use the current product folder for fresh installs and reuse a legacy one."""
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


__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "LEGACY_WINDOWS_DATA_DIR",
    "LEGACY_UNIX_DATA_DIR",
    "LEGACY_INSTANCE_LOCK",
    "resolve_app_data_dir",
]
