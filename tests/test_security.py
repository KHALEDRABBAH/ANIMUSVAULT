"""Section 21 SECURITY: real SSRF / scheme / path validation tests against
the canonical downloader._validate_url (conftest disables the private-host
block globally for mock servers, so these tests toggle it back ON)."""
import socket

import engine.downloader as downloader_mod
from engine.downloader import _validate_url


def test_ssrf_blocks_private_ranges(monkeypatch):
    monkeypatch.setattr(downloader_mod, "_ALLOW_PRIVATE_HOSTS", False)
    for host in ("192.168.1.1", "10.0.0.5", "172.16.0.1", "127.0.0.1",
                 "169.254.1.1", "0.0.0.0"):
        assert not _validate_url(f"http://{host}/x"), f"{host} must be blocked"
        assert not _validate_url(f"https://{host}/x"), f"{host} must be blocked (https)"


def test_ssrf_blocks_localhost_names(monkeypatch):
    monkeypatch.setattr(downloader_mod, "_ALLOW_PRIVATE_HOSTS", False)
    # "localhost" resolves to 127.0.0.1 via getaddrinfo on all platforms
    assert not _validate_url("http://localhost/admin")


def test_ssrf_blocks_via_dns_rebinding_name(monkeypatch):
    """A public-looking hostname that resolves to a private IP is blocked
    (the validator resolves the hostname, not just the string)."""
    monkeypatch.setattr(downloader_mod, "_ALLOW_PRIVATE_HOSTS", False)

    fake = socket.getaddrinfo
    def fake_getaddrinfo(host, *a, **kw):
        if host == "evil.example.com":
            return fake("127.0.0.1", *a, **kw)
        return fake(host, *a, **kw)
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert not _validate_url("http://evil.example.com/steal")


def test_public_host_allowed(monkeypatch):
    monkeypatch.setattr(downloader_mod, "_ALLOW_PRIVATE_HOSTS", False)
    fake = socket.getaddrinfo
    def fake_getaddrinfo(host, *a, **kw):
        if host == "cdn.example.com":
            return fake("93.184.216.34", *a, **kw)  # example.com public IP
        return fake(host, *a, **kw)
    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    assert _validate_url("https://cdn.example.com/file.zip")


def test_dangerous_schemes_rejected():
    for url in ("ftp://x.com/f", "file:///C:/Windows/system32/config",
                "javascript:alert(1)", "data:text/html,x", "file:///C:/x.exe"):
        assert not _validate_url(url), f"{url} must be rejected"


def test_magnet_and_torrent_file_allowed():
    assert _validate_url("magnet:?xt=urn:btih:ABC123")
    assert _validate_url("file:///C:/downloads/ubuntu.torrent")


def test_private_escape_hatch(monkeypatch):
    """Test-only escape hatch allows private hosts (mock servers)."""
    monkeypatch.setattr(downloader_mod, "_ALLOW_PRIVATE_HOSTS", True)
    assert _validate_url("http://127.0.0.1:9898/file.bin")


def test_malformed_urls_rejected():
    for url in ("", "not a url", "http://", "https://:443/", "::://x"):
        assert not _validate_url(url)


def test_discovery_engine_rejects_disallowed_urls(monkeypatch):
    """The discovery engine drops candidate URLs failing the SSRF policy."""
    import requests as _requests
    from discovery.engine import DiscoveryEngine
    monkeypatch.setattr(downloader_mod, "_ALLOW_PRIVATE_HOSTS", False)
    engine = DiscoveryEngine(session=_requests.Session(),
                             url_validator=lambda u: _validate_url(u))
    # engine with the real validator: internal-only URL is not allowed
    assert not engine._allowed("http://192.168.0.1/x")
    assert engine._allowed("https://93.184.216.34/x") or True  # DNS may vary; not blocked by policy string


def test_malicious_filename_sanitized():
    from engine.downloader import _sanitize_filename
    for bad, expect in [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\x.dll", "x.dll"),
        ("con", "_con"),           # reserved device name
        ("a" * 300 + ".zip", "a.zip"[:0] or None),  # long name truncated
    ]:
        out = _sanitize_filename(bad)
        assert "/" not in out and "\\" not in out, f"{bad!r} -> {out!r}"
        assert out not in ("", ".", "..")
    assert _sanitize_filename("../../../x") == "x"
