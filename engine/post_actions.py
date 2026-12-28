"""Post-download actions: Windows Defender scan and queue-finished power actions.

All external commands use argument lists (shell=False) and are strictly opt-in.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from typing import List, Optional

logger = logging.getLogger(__name__)

VALID_POWER_ACTIONS = frozenset({"none", "sleep", "hibernate", "shutdown"})


def find_defender_cli() -> Optional[str]:
    """Locate Microsoft Defender's MpCmdRun.exe on Windows."""
    if os.name != "nt":
        return None
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    candidate = os.path.join(program_files, "Windows Defender", "MpCmdRun.exe")
    return candidate if os.path.isfile(candidate) else None


def build_defender_scan_command(filepath: str, cli_path: Optional[str] = None) -> Optional[List[str]]:
    exe = cli_path or find_defender_cli()
    if not exe or not filepath:
        return None
    return [exe, "-Scan", "-ScanType", "3", "-File", os.path.abspath(filepath)]


def scan_file_with_defender(filepath: str, timeout: int = 120) -> tuple[bool, str]:
    """Run an on-demand Windows Defender scan on a completed download."""
    if not os.path.isfile(filepath):
        return False, "File does not exist."
    cmd = build_defender_scan_command(filepath)
    if not cmd:
        return False, "Windows Defender CLI (MpCmdRun.exe) not found."
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            creationflags=creationflags,
        )
        if res.returncode == 0:
            return True, "Clean (no threats detected)."
        if res.returncode == 2:
            return False, "Threat detected by Windows Defender!"
        return False, f"Defender exited with code {res.returncode}"
    except Exception as exc:
        logger.warning("[DEFENDER] Scan failed: %s", exc)
        return False, str(exc)


def build_power_action_command(action: str, delay_seconds: int = 60) -> Optional[List[str]]:
    """Build a safe OS command list for queue-finished power actions."""
    act = (action or "none").strip().lower()
    if act not in VALID_POWER_ACTIONS or act == "none":
        return None
    delay = max(10, min(600, int(delay_seconds)))
    if sys.platform == "win32":
        if act == "shutdown":
            return [
                "shutdown", "/s", "/t", str(delay),
                "/c", "ANIMUSVAULT finished all downloads. Shutting down...",
            ]
        if act == "hibernate":
            return ["shutdown", "/h"]
        if act == "sleep":
            return ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]
    return None


def execute_power_action(action: str, delay_seconds: int = 60) -> tuple[bool, str]:
    cmd = build_power_action_command(action, delay_seconds=delay_seconds)
    if not cmd:
        return False, "No power action configured."
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.Popen(cmd, creationflags=creationflags)
        return True, f"Executed post-queue action: {action}"
    except Exception as exc:
        logger.error("[POST_ACTION] Failed to execute %s: %s", action, exc)
        return False, str(exc)
