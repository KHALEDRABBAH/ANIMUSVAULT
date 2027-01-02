"""Tests for first-class CLI (bridge/cli.py)."""
from __future__ import annotations

import json
import os

import engine.downloader as dl_mod
from bridge.cli import main as cli_main
from engine.database import DatabaseManager


def test_cli_json_commands(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(dl_mod, "_ALLOW_PRIVATE_HOSTS", False)
    DatabaseManager.reset_instance()
    try:
        DatabaseManager(str(tmp_path / "cli.db"))

        assert cli_main(["--json", "status"]) == 0
        out = json.loads(capsys.readouterr().out)
        assert out["app"] == "ANIMUSVAULT"

        assert cli_main(["--json", "capabilities"]) == 0
        caps = json.loads(capsys.readouterr().out)
        assert "adapters" in caps and "secret_storage" in caps

        assert cli_main(["--json", "resolve", "https://example.com/archive.zip"]) == 0
        plan = json.loads(capsys.readouterr().out)
        assert plan["selected_engine"] == "requests"

        assert cli_main(["--json", "resolve", "http://127.0.0.1/blocked"]) == 2
        blocked = json.loads(capsys.readouterr().out)
        assert blocked["allowed"] is False

        assert cli_main(["--json", "list"]) == 0
        capsys.readouterr()
        assert cli_main(["--json", "workflow", "list"]) == 0
        capsys.readouterr()
        assert cli_main(["--json", "library", "search"]) == 0
        capsys.readouterr()
        assert cli_main(["--json", "extensions", "list"]) == 0
        capsys.readouterr()

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sample = os.path.join(repo_root, "plugins", "examples", "sample_resolver")
        assert cli_main(["--json", "extensions", "validate", sample]) == 0
        val = json.loads(capsys.readouterr().out)
        assert val["valid"] is True
    finally:
        DatabaseManager.reset_instance()
