"""Tests for manifest-driven PluginRegistry and subprocess JSON-stdio isolation."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess

import pytest

from engine.plugins import PluginRegistry, run_plugin_isolated, validate_plugin_dir


def test_sample_resolver_plugin_validates_and_runs_isolated(tmp_path):
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sample_dir = os.path.join(repo_root, "plugins", "examples", "sample_resolver")
    ok, errors, manifest = validate_plugin_dir(sample_dir)
    assert ok is True, errors
    assert manifest is not None and manifest.id == "sample-resolver"

    reg = PluginRegistry(plugins_dir=str(tmp_path / "plugins"))
    ok_i, errs_i, _ = reg.install_plugin(sample_dir)
    assert ok_i is True, errs_i

    res = reg.execute("sample-resolver", "resolve", {"url": "https://example.invalid/item"})
    assert res["ok"] is True
    assert res["plugin"] == "sample-resolver"

    assert reg.disable_plugin("sample-resolver") is True
    with pytest.raises(RuntimeError, match="disabled"):
        reg.execute("sample-resolver", "resolve", {"url": "https://example.invalid/item"})
    assert reg.enable_plugin("sample-resolver") is True
    assert reg.uninstall_plugin("sample-resolver") is True
    assert reg.list_plugins() == []


def test_plugin_validation_blocks_traversal_bad_perm_and_sha_mismatch(tmp_path):
    pdir = tmp_path / "bad_plugin"
    pdir.mkdir()
    (pdir / "main.py").write_text("print('{}')", encoding="utf-8")
    (pdir / "plugin.json").write_text(json.dumps({
        "id": "bad-plugin",
        "name": "Bad",
        "version": "1.0.0",
        "entry_point": "../escape.py",
        "permissions": ["shell:exec"],
    }), encoding="utf-8")
    ok, errors, _ = validate_plugin_dir(str(pdir))
    assert ok is False
    assert any("entry_point" in e for e in errors)
    assert any("permissions" in e for e in errors)

    # SHA-256 mismatch
    (pdir / "plugin.json").write_text(json.dumps({
        "id": "bad-plugin",
        "name": "Bad",
        "version": "1.0.0",
        "entry_point": "main.py",
        "permissions": ["resolver:url"],
        "sha256": "0" * 64,
    }), encoding="utf-8")
    ok2, errors2, _ = validate_plugin_dir(str(pdir))
    assert ok2 is False
    assert any("SHA-256" in e for e in errors2)


def test_plugin_isolated_runner_scrubs_env_and_enforces_timeout(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIMUS_TOP_SECRET_TOKEN", "should-never-leak")
    pdir = tmp_path / "env_plugin"
    pdir.mkdir()
    entry = pdir / "main.py"
    entry.write_text(
        "import json, os, sys, time\n"
        "req = json.loads(sys.stdin.read() or '{}')\n"
        "if req.get('action') == 'sleep': time.sleep(5)\n"
        "print(json.dumps({'has_secret': 'ANIMUS_TOP_SECRET_TOKEN' in os.environ}))\n",
        encoding="utf-8",
    )
    sha = hashlib.sha256(entry.read_bytes()).hexdigest()
    (pdir / "plugin.json").write_text(json.dumps({
        "id": "env-plugin",
        "name": "Env Check",
        "version": "1.0.0",
        "entry_point": "main.py",
        "permissions": ["resolver:url"],
        "sha256": sha,
    }), encoding="utf-8")
    ok, errors, manifest = validate_plugin_dir(str(pdir))
    assert ok is True, errors
    out = run_plugin_isolated(manifest, str(pdir), "check", {}, timeout=5.0)
    assert out["has_secret"] is False

    with pytest.raises(subprocess.TimeoutExpired):
        run_plugin_isolated(manifest, str(pdir), "sleep", {}, timeout=0.5)
