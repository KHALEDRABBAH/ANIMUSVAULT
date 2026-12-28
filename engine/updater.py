"""In-app yt-dlp version checker and safe updater."""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

PYPI_YTDLP_URL = "https://pypi.org/pypi/yt-dlp/json"


@dataclass(frozen=True)
class UpdateCheckResult:
    installed: str
    latest: str
    update_available: bool
    error: str = ""


def get_installed_ytdlp_version() -> str:
    try:
        import yt_dlp
        return str(getattr(yt_dlp.version, "__version__", "unknown"))
    except Exception:
        return "not installed"


def _parse_version_tuple(version: str) -> tuple[int, ...]:
    parts = []
    for chunk in str(version or "").strip().split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if digits:
            parts.append(int(digits))
    return tuple(parts)


def is_newer_version(latest: str, installed: str) -> bool:
    lat = _parse_version_tuple(latest)
    cur = _parse_version_tuple(installed)
    if not lat or not cur:
        return bool(lat and latest != installed)
    return lat > cur


def check_ytdlp_update(timeout: int = 10, fetcher=None) -> UpdateCheckResult:
    installed = get_installed_ytdlp_version()
    try:
        if fetcher is not None:
            raw = fetcher(PYPI_YTDLP_URL)
        else:
            req = urllib.request.Request(
                PYPI_YTDLP_URL,
                headers={"User-Agent": "ANIMUSVAULT-Updater/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        data = json.loads(raw)
        latest = str((data.get("info") or {}).get("version") or "").strip()
        if not latest:
            return UpdateCheckResult(installed, "", False, error="PyPI response missing version.")
        return UpdateCheckResult(
            installed=installed,
            latest=latest,
            update_available=is_newer_version(latest, installed),
        )
    except Exception as exc:
        logger.warning("[UPDATER] Could not check yt-dlp update: %s", exc)
        return UpdateCheckResult(installed, "", False, error=str(exc))


def build_ytdlp_upgrade_command(
    python_executable: Optional[str] = None,
    *,
    include_extras: bool = False,
) -> list[str]:
    exe = python_executable or sys.executable
    pkgs = ["yt-dlp", "yt-dlp-ejs"]
    if include_extras:
        pkgs.extend(["gallery-dl", "curl-cffi"])
    return [exe, "-m", "pip", "install", "--upgrade", "--quiet", *pkgs]


def upgrade_ytdlp(timeout: int = 180, *, include_extras: bool = False) -> tuple[bool, str]:
    """Upgrade yt-dlp (and optional media extractors) in the current Python environment."""
    if getattr(sys, "frozen", False):
        return False, "Self-updating pip packages is disabled in the frozen executable build."
    cmd = build_ytdlp_upgrade_command(include_extras=include_extras)
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            creationflags=creationflags,
        )
        if res.returncode == 0:
            label = "yt-dlp + extractors" if include_extras else "yt-dlp"
            return True, f"{label} updated successfully. Restart ANIMUSVAULT to load the new version."
        err = (res.stderr or res.stdout or "").strip().splitlines()
        return False, err[-1] if err else f"pip exited with code {res.returncode}"
    except Exception as exc:
        return False, str(exc)
