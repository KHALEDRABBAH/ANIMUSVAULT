"""Tests for WorkflowEngine cooperative cancellation and post_download triggers."""
from __future__ import annotations

import threading

from engine.database import DatabaseManager
from engine.library import ResourceLibrary
from engine.workflows import WorkflowDefinition, WorkflowEngine, WorkflowStep


def test_workflow_cancel_and_post_download_trigger(tmp_path):
    DatabaseManager.reset_instance()
    try:
        db = DatabaseManager(str(tmp_path / "wfa.db"))
        lib = ResourceLibrary(db)
        eng = WorkflowEngine(db, library=lib)
        f = tmp_path / "auto.pdf"
        f.write_bytes(b"%PDF-1.4")

        # Cooperative cancel before start
        eng.save_workflow(WorkflowDefinition(
            id="wf_cancel", name="Cancel Test", trigger="manual",
            steps=[WorkflowStep(id="s1", action="log_note", params={"message": "never"})],
        ))
        ev = threading.Event()
        ev.set()
        res_c = eng.run_workflow("wf_cancel", cancel_event=ev)
        assert res_c["status"] == "cancelled"

        # Automatic post_download trigger
        eng.save_workflow(WorkflowDefinition(
            id="wf_auto", name="Auto Index", trigger="post_download",
            steps=[WorkflowStep(id="idx", action="index_library", params={"tags": ["auto"]})],
        ))
        triggered = eng.trigger_event("post_download", {"filepath": str(f), "url": "https://example.com/auto.pdf"})
        assert len(triggered) == 1 and triggered[0]["status"] == "completed"
        assert len(lib.search(tag="auto")) == 1
    finally:
        DatabaseManager.reset_instance()
