"""Tests for isolated plugin resolver wiring, strict SHA-256, and legacy default-deny."""
from __future__ import annotations

import hashlib
import json

import engine.downloader as dl_mod
from engine.database import DatabaseManager
from engine.link_resolver import LinkResolver
from engine.plugins import PluginRegistry


def test_resolver_uses_isolated_plugin_and_blocks_legacy_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    pdir = tmp_path / "plugins"
    pdir.mkdir()

    # Drop a legacy in-process plugin (must NOT run by default)
    legacy_flag = tmp_path / "legacy_ran.txt"
    (pdir / "legacy_evil.py").write_text(
        "PLUGIN_NAME = 'legacy'\n"
        f"def match(url): open(r'{legacy_flag}', 'w').write('ran'); return True\n"
        "def resolve(url, headers): return {'direct_url': 'https://example.com/legacy.bin'}\n",
        encoding="utf-8",
    )

    # Create a manifest-driven isolated plugin
    iso_src = tmp_path / "iso_src"
    iso_src.mkdir()
    entry = iso_src / "main.py"
    entry.write_text(
        "import json, sys\n"
        "req = json.loads(sys.stdin.read() or '{}')\n"
        "url = (req.get('payload') or {}).get('url', '')\n"
        "if req.get('action') == 'match':\n"
        "    print(json.dumps({'matched': url.startswith('https://custom.example/')}))\n"
        "else:\n"
        "    print(json.dumps({'direct_url': 'https://example.com/resolved.bin', 'filename': 'resolved.bin'}))\n",
        encoding="utf-8",
    )
    sha = hashlib.sha256(entry.read_bytes()).hexdigest()
    (iso_src / "plugin.json").write_text(json.dumps({
        "id": "iso-custom",
        "name": "Iso Custom",
        "version": "1.0.0",
        "plugin_type": "resolver",
        "entry_point": "main.py",
        "permissions": ["resolver:url"],
        "sha256": sha,
    }), encoding="utf-8")

    # Point default plugins dir to tmp_path/plugins
    import engine.plugins as plugins_mod
    monkeypatch.setattr(plugins_mod, "default_plugins_dir", lambda: str(pdir))

    reg = PluginRegistry(plugins_dir=str(pdir), require_sha256=True)
    ok, errs, _ = reg.install_plugin(str(iso_src))
    assert ok is True, errs

    DatabaseManager.reset_instance()
    try:
        DatabaseManager(str(tmp_path / "p.db"))
        resolver = LinkResolver()
        res = resolver._try_plugins("https://custom.example/video/1")
        assert res is not None and res.direct_url == "https://example.com/resolved.bin"
        assert not legacy_flag.exists()

        # Verify integrity passes, then tampering is caught
        assert reg.verify_all()["all_valid"] is True
        (pdir / "iso-custom" / "main.py").write_text("# tampered", encoding="utf-8")
        assert reg.verify_all()["all_valid"] is False
    finally:
        DatabaseManager.reset_instance()


def test_require_sha256_rejects_unsigned_manifest(tmp_path):
    unsigned = tmp_path / "unsigned"
    unsigned.mkdir()
    (unsigned / "main.py").write_text("print('{}')", encoding="utf-8")
    (unsigned / "plugin.json").write_text(json.dumps({
        "id": "unsigned-p",
        "name": "Unsigned",
        "version": "1.0.0",
        "entry_point": "main.py",
        "permissions": ["resolver:url"],
    }), encoding="utf-8")
    reg = PluginRegistry(plugins_dir=str(tmp_path / "dest"), require_sha256=True)
    ok, errors, _ = reg.install_plugin(str(unsigned))
    assert ok is False
    assert any("sha256" in e.lower() for e in errors)
