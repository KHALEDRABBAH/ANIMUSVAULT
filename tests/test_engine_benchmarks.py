"""Smoke test verifying reproducible local HTTP benchmark harness."""
from __future__ import annotations

import importlib.util
import os


def test_benchmark_harness_runs_and_verifies_integrity():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "benchmark_engine", os.path.join(repo_root, "scripts", "benchmark_engine.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    report = mod.run_benchmark(size_mb=1)
    assert report["payload_mb"] == 1
    assert report["ttfb_ms"] >= 0
    assert len(report["runs"]) == 2
    assert all(r["integrity_ok"] for r in report["runs"])
    assert all(r["throughput_mb_s"] > 0 for r in report["runs"])
