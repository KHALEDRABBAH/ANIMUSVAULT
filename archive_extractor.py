"""Automatic archive extraction with multi-part awareness and Zip-Slip protection.

Supports:
  - Native Python extraction: .zip, .tar, .tar.gz, .tgz, .tar.bz2, .tar.xz
  - External 7-Zip / UnRAR (when installed): .rar, .7z, password-protected .zip,
    and multi-part archives (.part01.rar, .part1.rar, .7z.001, .zip.001)

Security invariants:
  - Every extracted path is verified with os.path.commonpath to stay strictly
    inside the target extraction directory (prevents Zip-Slip path traversal).
  - External tools are invoked with argument lists (shell=False).
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tarfile
import zipfile
from dataclasses import dataclass, field
from typing import Iterable, List, Optional

logger = logging.getLogger(__name__)

_MULTIPART_RAR_RE = re.compile(r"^(?P<base>.+?)\.part(?P<num>\d+)\.rar$", re.IGNORECASE)
_SPLIT_001_RE = re.compile(r"^(?P<base>.+?\.(?:7z|zip|rar))\.(?P<num>\d{3})$", re.IGNORECASE)

_NATIVE_TAR_EXTS = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")
_SUPPORTED_SINGLE_EXTS = (".zip", ".rar", ".7z") + _NATIVE_TAR_EXTS

# Zip-Bomb / decompression bomb safety limits
MAX_ARCHIVE_FILES = 10_000
MAX_EXTRACTED_BYTES = 20 * 1024 ** 3  # 20 GiB hard cap
MAX_COMPRESSION_RATIO = 200
_RATIO_CHECK_MIN_BYTES = 10 * 1024 * 1024  # only enforce ratio on entries > 10 MiB


@dataclass
class ExtractionOutcome:
    ok: bool
    extracted_dir: str = ""
    message: str = ""
    deleted_archives: List[str] = field(default_factory=list)


def is_supported_archive(filepath: str) -> bool:
    name = os.path.basename(filepath or "").lower()
    if not name:
        return False
    if _MULTIPART_RAR_RE.match(name) or _SPLIT_001_RE.match(name):
        return True
    return any(name.endswith(ext) for ext in _SUPPORTED_SINGLE_EXTS)


def is_multipart_archive(filepath: str) -> bool:
    name = os.path.basename(filepath or "")
    return bool(_MULTIPART_RAR_RE.match(name) or _SPLIT_001_RE.match(name))


def find_first_part(filepath: str) -> Optional[str]:
    """Return the first volume path for a multi-part archive, or filepath itself."""
    folder = os.path.dirname(filepath)
    name = os.path.basename(filepath)

    m_rar = _MULTIPART_RAR_RE.match(name)
    if m_rar:
        base = m_rar.group("base")
        width = len(m_rar.group("num"))
        candidates = [
            os.path.join(folder, f"{base}.part{'1'.zfill(width)}.rar"),
            os.path.join(folder, f"{base}.part1.rar"),
            os.path.join(folder, f"{base}.part01.rar"),
        ]
        for c in candidates:
            if os.path.isfile(c):
                return c
        return None

    m_split = _SPLIT_001_RE.match(name)
    if m_split:
        base = m_split.group("base")
        first = os.path.join(folder, f"{base}.001")
        return first if os.path.isfile(first) else None

    return filepath if os.path.isfile(filepath) else None


def find_multipart_siblings(filepath: str) -> List[str]:
    """List all existing sibling volume files belonging to the same multi-part set."""
    folder = os.path.dirname(filepath)
    name = os.path.basename(filepath)
    if not os.path.isdir(folder):
        return [filepath] if os.path.isfile(filepath) else []

    m_rar = _MULTIPART_RAR_RE.match(name)
    if m_rar:
        base = m_rar.group("base").lower()
        out = []
        for fn in sorted(os.listdir(folder)):
            m = _MULTIPART_RAR_RE.match(fn)
            if m and m.group("base").lower() == base:
                out.append(os.path.join(folder, fn))
        return out

    m_split = _SPLIT_001_RE.match(name)
    if m_split:
        base = m_split.group("base").lower()
        out = []
        for fn in sorted(os.listdir(folder)):
            m = _SPLIT_001_RE.match(fn)
            if m and m.group("base").lower() == base:
                out.append(os.path.join(folder, fn))
        return out

    return [filepath] if os.path.isfile(filepath) else []


def has_incomplete_sibling_parts(
    filepath: str,
    pending_filenames: Optional[Iterable[str]] = None,
) -> bool:
    """Return True if any sibling volume is still staged on disk OR pending in the queue."""
    folder = os.path.dirname(filepath)
    name = os.path.basename(filepath)

    m_rar = _MULTIPART_RAR_RE.match(name)
    m_split = _SPLIT_001_RE.match(name)
    if not (m_rar or m_split):
        return False

    base = (m_rar.group("base") if m_rar else m_split.group("base")).lower()

    if pending_filenames:
        for pending in pending_filenames:
            p_name = os.path.basename(str(pending or ""))
            p_m = _MULTIPART_RAR_RE.match(p_name) or _SPLIT_001_RE.match(p_name)
            if p_m and p_m.group("base").lower() == base and p_name.lower() != name.lower():
                return True

    if not os.path.isdir(folder):
        return False

    for fn in os.listdir(folder):
        low = fn.lower()
        if low.startswith(base) and (low.endswith(".part") or re.search(r"\.part\d+$", low)):
            return True
    return False


def find_7zip_executable() -> Optional[str]:
    """Locate 7z.exe / 7za.exe on PATH or standard Windows install locations."""
    for name in ("7z", "7za", "7zz"):
        found = shutil.which(name)
        if found:
            return found
    if os.name == "nt":
        for root in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            candidate = os.path.join(root, "7-Zip", "7z.exe")
            if os.path.isfile(candidate):
                return candidate
    return None


def find_unrar_executable() -> Optional[str]:
    found = shutil.which("unrar")
    if found:
        return found
    if os.name == "nt":
        for root in (
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            candidate = os.path.join(root, "WinRAR", "UnRAR.exe")
            if os.path.isfile(candidate):
                return candidate
    return None


def _safe_target_path(dest_dir: str, member_name: str) -> str:
    """Resolve member_name under dest_dir and reject path traversal (Zip-Slip)."""
    dest_real = os.path.realpath(dest_dir)
    # Normalize backslashes in Windows-created archives
    normalized = member_name.replace("\\", "/").lstrip("/")
    target = os.path.realpath(os.path.join(dest_real, normalized))
    if os.path.commonpath([dest_real, target]) != dest_real:
        raise ValueError(f"Blocked unsafe archive member path: {member_name!r}")
    return target


def _default_output_dir(archive_path: str) -> str:
    folder = os.path.dirname(archive_path)
    name = os.path.basename(archive_path)
    m_rar = _MULTIPART_RAR_RE.match(name)
    if m_rar:
        stem = m_rar.group("base")
    else:
        m_split = _SPLIT_001_RE.match(name)
        if m_split:
            stem = os.path.splitext(m_split.group("base"))[0]
        else:
            stem = name
            for ext in _NATIVE_TAR_EXTS + (".zip", ".rar", ".7z"):
                if stem.lower().endswith(ext):
                    stem = stem[: -len(ext)]
                    break
    return os.path.join(folder, stem or "extracted")


def _copy_bounded(src, dst, remaining_budget: int) -> int:
    """Copy stream in chunks while enforcing a hard extracted-byte budget."""
    copied = 0
    while True:
        chunk = src.read(1024 * 1024)
        if not chunk:
            break
        copied += len(chunk)
        if copied > remaining_budget:
            raise ValueError("Archive exceeds maximum safe extracted size (possible zip bomb).")
        dst.write(chunk)
    return copied


def _extract_zip_native(archive_path: str, dest_dir: str, passwords: List[str]) -> bool:
    pwd_candidates: List[Optional[bytes]] = [None] + [p.encode("utf-8") for p in passwords if p]
    with zipfile.ZipFile(archive_path, "r") as zf:
        members = zf.infolist()
        if len(members) > MAX_ARCHIVE_FILES:
            raise ValueError(f"Archive contains too many entries ({len(members)} > {MAX_ARCHIVE_FILES}).")
        declared_total = 0
        for info in members:
            _safe_target_path(dest_dir, info.filename)
            declared_total += max(0, info.file_size)
            if (info.file_size > _RATIO_CHECK_MIN_BYTES
                    and info.compress_size > 0
                    and (info.file_size / info.compress_size) > MAX_COMPRESSION_RATIO):
                raise ValueError(
                    f"Blocked suspicious compression ratio in {info.filename!r} (possible zip bomb)."
                )
        if declared_total > MAX_EXTRACTED_BYTES:
            raise ValueError("Archive exceeds maximum safe extracted size (possible zip bomb).")
        last_err: Optional[Exception] = None
        for pwd in pwd_candidates:
            try:
                remaining = MAX_EXTRACTED_BYTES
                for info in members:
                    target = _safe_target_path(dest_dir, info.filename)
                    if info.is_dir():
                        os.makedirs(target, exist_ok=True)
                    else:
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with zf.open(info, "r", pwd=pwd) as src, open(target, "wb") as dst:
                            remaining -= _copy_bounded(src, dst, remaining)
                return True
            except RuntimeError as exc:
                last_err = exc
                if "password" not in str(exc).lower() and "bad" not in str(exc).lower():
                    raise
        if last_err:
            raise last_err
    return False


def _extract_tar_native(archive_path: str, dest_dir: str) -> bool:
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        if len(members) > MAX_ARCHIVE_FILES:
            raise ValueError(f"Archive contains too many entries ({len(members)} > {MAX_ARCHIVE_FILES}).")
        declared_total = 0
        for member in members:
            if member.issym() or member.islnk():
                raise ValueError(f"Blocked symlink in tar archive: {member.name!r}")
            _safe_target_path(dest_dir, member.name)
            declared_total += max(0, member.size)
        if declared_total > MAX_EXTRACTED_BYTES:
            raise ValueError("Archive exceeds maximum safe extracted size (possible zip bomb).")
        remaining = MAX_EXTRACTED_BYTES
        for member in members:
            target = _safe_target_path(dest_dir, member.name)
            if member.isdir():
                os.makedirs(target, exist_ok=True)
            elif member.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(member)
                if src is not None:
                    with src, open(target, "wb") as dst:
                        remaining -= _copy_bounded(src, dst, remaining)
    return True


def _extract_with_external(archive_path: str, dest_dir: str, passwords: List[str]) -> bool:
    seven_zip = find_7zip_executable()
    unrar = find_unrar_executable() if archive_path.lower().endswith(".rar") else None
    pwd_candidates = [""] + [p for p in passwords if p]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    if seven_zip:
        for pwd in pwd_candidates:
            cmd = [seven_zip, "x", "-y", f"-o{dest_dir}", f"-p{pwd}", archive_path]
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=1800,
                creationflags=creationflags,
            )
            if res.returncode == 0:
                return True
        return False

    if unrar:
        for pwd in pwd_candidates:
            p_flag = f"-p{pwd}" if pwd else "-p-"
            cmd = [unrar, "x", "-y", p_flag, archive_path, dest_dir + os.sep]
            res = subprocess.run(
                cmd, capture_output=True, text=True, timeout=1800,
                creationflags=creationflags,
            )
            if res.returncode == 0:
                return True
        return False

    raise FileNotFoundError(
        "7-Zip or WinRAR (UnRAR) is required to extract .rar / .7z / split archives."
    )


def extract_archive(
    filepath: str,
    *,
    output_dir: Optional[str] = None,
    passwords: Optional[Iterable[str]] = None,
    delete_after: bool = False,
    pending_filenames: Optional[Iterable[str]] = None,
) -> ExtractionOutcome:
    """Safely extract an archive (single or multi-part) into `output_dir`."""
    if not is_supported_archive(filepath) or not os.path.isfile(filepath):
        return ExtractionOutcome(ok=False, message="Not a supported archive file.")

    if is_multipart_archive(filepath):
        if has_incomplete_sibling_parts(filepath, pending_filenames=pending_filenames):
            return ExtractionOutcome(ok=False, message="Waiting for remaining archive parts to finish.")
        first_part = find_first_part(filepath)
        if not first_part:
            return ExtractionOutcome(ok=False, message="First archive volume is not yet available.")
        archive_path = first_part
    else:
        archive_path = filepath

    dest_dir = output_dir or _default_output_dir(archive_path)
    os.makedirs(dest_dir, exist_ok=True)
    pwd_list = [str(p) for p in (passwords or []) if p]

    low = archive_path.lower()
    try:
        if low.endswith(".zip") and not is_multipart_archive(archive_path):
            ok = _extract_zip_native(archive_path, dest_dir, pwd_list)
        elif any(low.endswith(ext) for ext in _NATIVE_TAR_EXTS):
            ok = _extract_tar_native(archive_path, dest_dir)
        else:
            ok = _extract_with_external(archive_path, dest_dir, pwd_list)
    except Exception as exc:
        logger.warning("[ARCHIVE] Extraction failed for %s: %s", os.path.basename(archive_path), exc)
        return ExtractionOutcome(ok=False, extracted_dir=dest_dir, message=str(exc))

    if not ok:
        return ExtractionOutcome(ok=False, extracted_dir=dest_dir, message="Archive extraction failed (check password).")

    deleted: List[str] = []
    if delete_after:
        for part in find_multipart_siblings(archive_path):
            try:
                os.remove(part)
                deleted.append(part)
            except OSError as exc:
                logger.warning("[ARCHIVE] Could not delete %s: %s", part, exc)

    return ExtractionOutcome(
        ok=True,
        extracted_dir=dest_dir,
        message=f"Extracted to {os.path.basename(dest_dir)}",
        deleted_archives=deleted,
    )
