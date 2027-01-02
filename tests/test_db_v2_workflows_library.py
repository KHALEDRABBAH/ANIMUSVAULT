"""Tests for SQLite v1->v2 migration, WorkflowEngine, and ResourceLibrary."""
from __future__ import annotations

import sqlite3

import pytest

from engine.database import DatabaseManager
from engine.library import ResourceLibrary
from engine.workflows import WorkflowDefinition, WorkflowEngine, WorkflowStep, evaluate_condition


def test_sqlite_v1_migrates_to_v2_preserving_existing_tasks(tmp_path):
    db_file = str(tmp_path / "legacy_v1.db")
    conn = sqlite3.connect(db_file)
    conn.execute(
        "CREATE TABLE tasks (id TEXT PRIMARY KEY, url TEXT, resolved_url TEXT, filename TEXT, "
        "save_dir TEXT, total_size INTEGER, downloaded INTEGER, state TEXT, engine TEXT, "
        "segments_json TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, completed_at TIMESTAMP, "
        "error_msg TEXT, metadata_json TEXT)"
    )
    conn.execute(
        "INSERT INTO tasks (id, url, filename, save_dir, total_size, downloaded, state, engine, metadata_json) "
        "VALUES ('t1', 'https://example.com/a.zip', 'a.zip', 'C:\\\\dl', 100, 100, 'COMPLETE', 'requests', '{}')"
    )
    conn.execute("PRAGMA user_version = 1")
    conn.commit()
    conn.close()

    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(db_file)
        tasks = db.get_all_tasks()
        assert len(tasks) == 1 and tasks[0]["id"] == "t1"
        ver = db.execute_read("PRAGMA user_version")[0][0]
        assert ver == 2
        tables = {r[0] for r in db.execute_read("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"workflows", "workflow_runs", "library_items", "library_tags"}.issubset(tables)
    finally:
        DatabaseManager.reset_instance()


def test_workflow_engine_safe_conditions_and_persistence(tmp_path):
    assert evaluate_condition("selected_engine == 'yt-dlp'", {"selected_engine": "yt-dlp"}) is True
    assert evaluate_condition("selected_engine != 'aria2'", {"selected_engine": "yt-dlp"}) is True
    assert evaluate_condition("provider in 'youtube,vimeo'", {"provider": "youtube"}) is True
    assert evaluate_condition("allowed", {"allowed": False}) is False

    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "wf.db"))
        lib = ResourceLibrary(db)
        eng = WorkflowEngine(db, library=lib)
        f1 = tmp_path / "report.pdf"
        f1.write_bytes(b"%PDF-1.4 sample")

        with pytest.raises(ValueError, match="Unsupported workflow action"):
            eng.save_workflow(WorkflowDefinition(id="bad", name="Bad", steps=[WorkflowStep(id="s1", action="shell_exec")]))

        defn = WorkflowDefinition(
            id="wf_inspect_index",
            name="Inspect and Index",
            trigger="manual",
            steps=[
                WorkflowStep(id="resolve", action="resolve_url", params={"probe": False}),
                WorkflowStep(id="skip_me", action="log_note", when="selected_engine == 'aria2'", params={"message": "no"}),
                WorkflowStep(id="idx", action="index_library", params={"filepath": str(f1), "tags": ["docs", "pdf"]}),
            ],
        )
        eng.save_workflow(defn)
        run = eng.run_workflow("wf_inspect_index", context={"url": "https://www.youtube.com/watch?v=abc123"})
        assert run["status"] == "completed"
        statuses = {l["step_id"]: l["status"] for l in run["logs"]}
        assert statuses == {"resolve": "ok", "skip_me": "skipped", "idx": "ok"}

        saved_run = eng.get_run(run["run_id"])
        assert saved_run is not None and saved_run["status"] == "completed"
        assert len(lib.search(tag="pdf")) == 1
    finally:
        DatabaseManager.reset_instance()


def test_resource_library_search_tags_duplicates_and_export_import(tmp_path):
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "lib.db"))
        lib = ResourceLibrary(db)
        f1 = tmp_path / "one.bin"
        f2 = tmp_path / "two.bin"
        f3 = tmp_path / "doc.pdf"
        f1.write_bytes(b"identical-content")
        f2.write_bytes(b"identical-content")
        f3.write_bytes(b"%PDF-unique")

        i1 = lib.index_file(str(f1), source_url="https://example.com/one.bin?token=secret", tags=["dup"])
        lib.index_file(str(f2), tags=["dup"])
        lib.index_file(str(f3), tags=["work"])

        # Query secret redacted on source_url
        assert "secret" not in i1["source_url"]
        dups = lib.find_duplicates()
        assert len(dups) == 1 and dups[0]["count"] == 2
        assert len(lib.search(category="document")) == 1
        assert len(lib.search(tag="dup")) == 2

        lib.remove_tag(i1["id"], "dup")
        assert len(lib.search(tag="dup")) == 1

        exported = lib.export_metadata()
        assert exported["count"] == 3
        DatabaseManager.reset_instance()

        db2 = DatabaseManager(str(tmp_path / "lib_copy.db"))
        lib2 = ResourceLibrary(db2)
        assert lib2.import_metadata(exported) == 3
        assert len(lib2.search()) == 3
    finally:
        DatabaseManager.reset_instance()
