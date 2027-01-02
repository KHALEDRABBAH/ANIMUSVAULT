"""Tests for cross-platform secret storage abstraction."""
from __future__ import annotations

import sys

import pytest

from authentication.storage import (
    UnsupportedPlatformBackend,
    WindowsDPAPIBackend,
    storage_capabilities,
)


def test_unsupported_platform_refuses_plaintext():
    backend = UnsupportedPlatformBackend("linux")
    assert backend.is_available() is False
    with pytest.raises(RuntimeError, match="plaintext"):
        backend.protect(b"secret")
    with pytest.raises(RuntimeError):
        backend.unprotect(b"secret")


def test_storage_capabilities_report_honestly():
    caps = storage_capabilities()
    assert caps["plaintext_fallback"] is False
    assert "macos-keychain" in caps["roadmap_backends"]
    assert "linux-secret-service" in caps["roadmap_backends"]


def test_windows_dpapi_roundtrip():
    if sys.platform != "win32":
        pytest.skip("DPAPI only available on Windows")
    backend = WindowsDPAPIBackend()
    assert backend.is_available() is True
    ct = backend.protect(b"animusvault-dpapi-test")
    assert ct != b"animusvault-dpapi-test"
    assert backend.unprotect(ct) == b"animusvault-dpapi-test"
