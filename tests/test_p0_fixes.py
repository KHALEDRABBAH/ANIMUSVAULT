"""Regression tests for P0 engineering audit fixes:
  - Dynamic segment persistence (segments_json) & crash recovery
  - Multi-part archive extraction waiting for queued sibling tasks
  - Safe legacy SQLite DB migration without deleting the original
"""
from __future__ import annotations

import os
import sqlite3

from engine.archive_extractor import extract_archive, has_incomplete_sibling_parts
from conftest import make_task
from engine.database import migrate_legacy_db
from engine.downloader import SegmentSpec


def test_dynamic_segment_specs_persist_and_reload(tmp_path):
    total = 1000
    task = make_task(tmp_path, "https://example.com/file.bin", total_size=total, num_segments=2)
    task.db.insert_task({
        "id": task.task_id, "url": task.url, "resolved_url": task.url,
        "filename": task.filename, "save_dir": task.save_dir,
        "total_size": total, "downloaded": 0, "state": "DOWNLOADING", "engine": "requests",
    })
    specs = task._build_segment_specs()
    assert len(specs) == 2

    # Simulate a dynamic split of segment 0 at byte 250 -> seg 2 covers 250..499
    specs[0].end = 249
    specs.append(SegmentSpec(seg_id=2, start=250, end=499, part_path=f"{task.filepath}.part2"))
    task._persist_segment_specs(specs)

    reloaded = task._load_persisted_segment_specs()
    assert reloaded is not None
    assert [(s.seg_id, s.start, s.end) for s in reloaded] == [
        (0, 0, 249),
        (1, 500, 999),
        (2, 250, 499),
    ]

    # Write partial bytes matching all 3 dynamic parts and verify reconcile counts them
    (tmp_path / "file.bin.part0").write_bytes(b"a" * 100)
    (tmp_path / "file.bin.part1").write_bytes(b"b" * 200)
    (tmp_path / "file.bin.part2").write_bytes(b"c" * 150)
    task.reconcile_disk_state()
    assert task.downloaded == 450


def test_invalid_persisted_segments_are_ignored(tmp_path):
    task = make_task(tmp_path, "https://example.com/file.bin", total_size=1000, num_segments=2)
    # Gap between 400 and 500 -> must be rejected safely
    task.db.update_task_segments(task.task_id, [
        {"seg_id": 0, "start": 0, "end": 399},
        {"seg_id": 1, "start": 500, "end": 999},
    ])
    assert task._load_persisted_segment_specs() is None


def test_multipart_archive_waits_for_pending_queue_siblings(tmp_path):
    part1 = tmp_path / "course.part01.rar"
    part1.write_bytes(b"part1")

    # Even without a .part file on disk, a queued sibling blocks extraction
    assert has_incomplete_sibling_parts(
        str(part1),
        pending_filenames=["course.part02.rar"],
    ) is True
    outcome = extract_archive(str(part1), pending_filenames=["course.part02.rar"])
    assert not outcome.ok
    assert "remaining" in outcome.message.lower()

    # Unrelated pending files do NOT block extraction
    assert has_incomplete_sibling_parts(
        str(part1),
        pending_filenames=["other_file.zip"],
    ) is False


def test_migrate_legacy_db_copies_without_deleting_source(tmp_path):
    legacy = tmp_path / "old" / "nexload.db"
    target = tmp_path / "appdata" / "nexload.db"
    legacy.parent.mkdir(parents=True)

    conn = sqlite3.connect(str(legacy))
    conn.execute("CREATE TABLE demo (id INTEGER PRIMARY KEY, val TEXT)")
    conn.execute("INSERT INTO demo (val) VALUES ('preserved')")
    conn.commit()
    conn.close()

    assert migrate_legacy_db(str(legacy), str(target)) is True
    assert legacy.is_file()  # never deleted
    assert target.is_file()

    # Verify migrated data intact
    conn2 = sqlite3.connect(str(target))
    row = conn2.execute("SELECT val FROM demo").fetchone()
    conn2.close()
    assert row == ("preserved",)

    # Second call is a no-op once target exists
    assert migrate_legacy_db(str(legacy), str(target)) is False
