"""Secure credential storage for authenticated downloads (section 9).

Storage: a single JSON blob encrypted with Windows DPAPI
(CryptProtectData, user scope) under the ANIMUSVAULT local data folder.
Existing installations continue using their existing protected store.
On non-Windows systems the store refuses to persist (opt-in feature
simply unavailable) rather than falling back to plaintext.

Nothing in this module ever logs password material: redact_domain() is
the only logging-safe representation of a credential.
"""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
from dataclasses import dataclass
from typing import Dict, Optional
from ui.app_brand import resolve_app_data_dir

logger = logging.getLogger(__name__)

STORE_DIR = resolve_app_data_dir(local=True)
STORE_FILE = os.path.join(STORE_DIR, "credentials.bin")
_MAX_STORE_BYTES = 256 * 1024

# DPAPI structures (ctypes) -----------------------------------------------
class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("CryptUnprotectData failed (different user/machine?)")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


@dataclass
class Credential:
    username: str = ""
    _password: bytes = b""

    def set_password(self, value: str) -> None:
        self._password = value.encode("utf-8")

    @property
    def password(self) -> str:
        return self._password.decode("utf-8")

    def wipe(self) -> None:
        """Best-effort in-memory erase."""
        self._password = b"\x00" * len(self._password)
        self._password = b""
        self.username = ""

    def __repr__(self) -> str:  # never leak material through repr
        return f"Credential(username={self.username!r}, password=<redacted>)"

    __str__ = __repr__


def redact_domain(domain: str) -> str:
    """The ONLY form of a credential that may appear in logs."""
    return f"credential for {domain or '<unknown domain>'}: <redacted>"


class CredentialStore:
    """Opt-in encrypted credential storage, keyed by domain."""

    def __init__(self, path: str = STORE_FILE):
        self._path = path
        self._cache: Dict[str, Credential] = {}
        self._corrupt_on_load = False
        self._load()

    # -- persistence ------------------------------------------------------
    @property
    def available(self) -> bool:
        return os.name == "nt"

    def _backup_corrupt(self) -> None:
        if not self._corrupt_on_load or not os.path.isfile(self._path):
            return
        import time as _time
        backup = f"{self._path}.corrupt.{int(_time.time())}"
        try:
            os.replace(self._path, backup)
            logger.warning("[AUTH] Backed up unreadable credential store to %s", os.path.basename(backup))
        except OSError as exc:
            logger.warning("[AUTH] Could not back up unreadable credential store: %s", exc)
        self._corrupt_on_load = False

    def _load(self) -> None:
        if not os.path.isfile(self._path):
            return
        try:
            with open(self._path, "rb") as f:
                blob = f.read(_MAX_STORE_BYTES)
            plain = _dpapi_unprotect(blob)
            data = json.loads(plain.decode("utf-8"))
            for domain, entry in data.items():
                cred = Credential(username=entry.get("username", ""))
                cred._password = base64.b64decode(entry.get("secret", ""))
                self._cache[domain] = cred
        except (OSError, ValueError) as e:
            # Corrupt/unreadable store: start empty, never crash the app, and
            # preserve the old file as .corrupt before any future overwrite.
            logger.warning("[AUTH] credential store unreadable, starting empty: %s", e)
            self._cache = {}
            self._corrupt_on_load = True

    def _save(self) -> None:
        if not self.available:
            raise OSError("Encrypted credential storage requires Windows DPAPI")
        self._backup_corrupt()
        data = {
            domain: {"username": c.username,
                     "secret": base64.b64encode(c._password).decode("ascii")}
            for domain, c in self._cache.items()
        }
        blob = _dpapi_protect(json.dumps(data).encode("utf-8"))
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        # write-then-replace for crash safety
        tmp = self._path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(blob)
        os.replace(tmp, self._path)

    # -- API ----------------------------------------------------------------
    def save(self, domain: str, username: str, password: str) -> bool:
        """Persist a credential (opt-in: only called after explicit user consent)."""
        domain = (domain or "").strip().lower()
        if not domain or not password:
            return False
        cred = Credential(username=username)
        cred.set_password(password)
        self._cache[domain] = cred
        try:
            self._save()
        except OSError as e:
            logger.warning("[AUTH] could not persist %s: %s", redact_domain(domain), e)
            return False
        return True

    def get(self, domain: str) -> Optional[Credential]:
        return self._cache.get((domain or "").strip().lower())

    def has(self, domain: str) -> bool:
        return (domain or "").strip().lower() in self._cache

    def delete(self, domain: str) -> bool:
        domain = (domain or "").strip().lower()
        if domain not in self._cache:
            return False
        self._cache.pop(domain).wipe()
        try:
            self._save()
        except OSError as e:
            logger.warning("[AUTH] could not persist removal: %s", e)
        return True

    def domains(self):
        return sorted(self._cache.keys())


ARCHIVE_PASSWORDS_STORE_KEY = "__animusvault_archive_passwords__"


def save_archive_passwords(raw_passwords: str, store: Optional[CredentialStore] = None) -> bool:
    """Persist archive passwords encrypted via DPAPI (never plaintext in SQLite)."""
    cs = store or CredentialStore()
    cleaned = str(raw_passwords or "").strip()
    if not cleaned:
        return cs.delete(ARCHIVE_PASSWORDS_STORE_KEY)
    return cs.save(ARCHIVE_PASSWORDS_STORE_KEY, "archive", cleaned)


def load_archive_passwords(store: Optional[CredentialStore] = None) -> str:
    """Load DPAPI-encrypted archive passwords as a raw comma/newline string."""
    cs = store or CredentialStore()
    cred = cs.get(ARCHIVE_PASSWORDS_STORE_KEY)
    return cred.password if cred is not None else ""
