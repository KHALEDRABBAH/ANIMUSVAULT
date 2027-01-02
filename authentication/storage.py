"""Cross-platform secret storage backend abstraction (Phase 5).

Windows uses DPAPI (``CryptProtectData`` / ``CryptUnprotectData``, user scope).
Non-Windows platforms refuse plaintext persistence via ``UnsupportedPlatformBackend``
until native Keychain / Secret Service backends are implemented.
"""
from __future__ import annotations

import ctypes
import sys
from abc import ABC, abstractmethod
from typing import Dict, Optional


class SecretStorageBackend(ABC):
    backend_name: str = ""

    @abstractmethod
    def is_available(self) -> bool:
        raise NotImplementedError

    @abstractmethod
    def protect(self, data: bytes) -> bytes:
        raise NotImplementedError

    @abstractmethod
    def unprotect(self, data: bytes) -> bytes:
        raise NotImplementedError


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


class WindowsDPAPIBackend(SecretStorageBackend):
    backend_name = "windows-dpapi"

    def is_available(self) -> bool:
        return sys.platform == "win32" and hasattr(ctypes, "windll")

    def protect(self, data: bytes) -> bytes:
        if not self.is_available():
            raise RuntimeError("Windows DPAPI is not available on this platform.")
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DATA_BLOB()
        if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        ):
            raise OSError("CryptProtectData failed")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)

    def unprotect(self, data: bytes) -> bytes:
        if not self.is_available():
            raise RuntimeError("Windows DPAPI is not available on this platform.")
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DATA_BLOB()
        if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        ):
            raise OSError("CryptUnprotectData failed (different user/machine?)")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)


class UnsupportedPlatformBackend(SecretStorageBackend):
    """Explicitly refuses plaintext fallback on platforms without a wired OS vault."""

    def __init__(self, platform_name: Optional[str] = None) -> None:
        self.platform_name = platform_name or sys.platform
        self.backend_name = f"unsupported-{self.platform_name}"

    def is_available(self) -> bool:
        return False

    def protect(self, data: bytes) -> bytes:
        raise RuntimeError(
            f"Secure secret persistence is not yet implemented for '{self.platform_name}'; "
            "refusing to store secrets in plaintext."
        )

    def unprotect(self, data: bytes) -> bytes:
        raise RuntimeError(
            f"Secure secret persistence is not yet implemented for '{self.platform_name}'."
        )


def get_secret_storage_backend() -> SecretStorageBackend:
    if sys.platform == "win32":
        return WindowsDPAPIBackend()
    return UnsupportedPlatformBackend(sys.platform)


def storage_capabilities() -> Dict[str, object]:
    backend = get_secret_storage_backend()
    return {
        "platform": sys.platform,
        "backend": backend.backend_name,
        "encrypted_persistence_available": backend.is_available(),
        "plaintext_fallback": False,
        "roadmap_backends": ["macos-keychain", "linux-secret-service"],
    }


__all__ = [
    "SecretStorageBackend",
    "WindowsDPAPIBackend",
    "UnsupportedPlatformBackend",
    "get_secret_storage_backend",
    "storage_capabilities",
]
