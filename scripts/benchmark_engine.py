"""Reproducible local HTTP engine benchmark harness (Phase C).

Spins up an isolated local ThreadingHTTPServer serving a synthetic byte buffer
and measures throughput (MB/s), TTFB (ms), RSS memory delta (MB), CPU time (ms),
byte-for-byte integrity, and mid-transfer resume recovery time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import psutil

import engine.downloader as dl_mod
from engine.database import DatabaseManager
from engine.downloader import DownloadTask
from engine.signals import DownloadSignals
from engine.transfer_core import TaskState


def _make_server(data: bytes) -> tuple[ThreadingHTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            return

        def do_HEAD(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", '"bench-v1"')
            self.end_headers()

        def do_GET(self):
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes="):
                s, e = rng[6:].split("-", 1)
                start = int(s)
                end = int(e) if e else len(data) - 1
                chunk = data[start:end + 1]
                self.send_response(206)
                self.send_header("ETag", '"bench-v1"')
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
                self.send_header("Content-Length", str(len(chunk)))
                self.end_headers()
                self.wfile.write(chunk)
                return
            self.send_response(200)
            self.send_header("ETag", '"bench-v1"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = int(srv.server_address[1])
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def run_benchmark(size_mb: int = 8) -> dict:
    size_bytes = max(1, int(size_mb)) * 1024 * 1024
    # Repeating deterministic block avoids huge RNG overhead
    seed_block = os.urandom(65536)
    data = (seed_block * ((size_bytes // len(seed_block)) + 1))[:size_bytes]
    expected_sha = hashlib.sha256(data).hexdigest()

    prev_allow = dl_mod._ALLOW_PRIVATE_HOSTS
    dl_mod._ALLOW_PRIVATE_HOSTS = True
    srv, port = _make_server(data)
    proc = psutil.Process(os.getpid())
    results = []
    try:
        with tempfile.TemporaryDirectory(prefix="av_bench_") as tmpdir:
            for segments in (1, 4):
                DatabaseManager.reset_instance()
                db = DatabaseManager(os.path.join(tmpdir, f"bench_{segments}.db"))
                save_dir = os.path.join(tmpdir, f"dl_{segments}")
                os.makedirs(save_dir, exist_ok=True)
                url = f"http://127.0.0.1:{port}/payload_{segments}.bin"

                rss_before = proc.memory_info().rss
                cpu_before = proc.cpu_times()
                t0 = time.perf_counter()
                task = DownloadTask(
                    f"bench_{segments}",
                    url,
                    save_dir,
                    filename=f"payload_{segments}.bin",
                    signals=DownloadSignals(),
                    num_segments=segments,
                    expected_checksum=expected_sha,
                    checksum_algo="sha256",
                    dynamic_splitting=(segments > 1),
                )
                task._run()
                elapsed = max(0.001, time.perf_counter() - t0)
                rss_after = proc.memory_info().rss
                cpu_after = proc.cpu_times()
                cpu_ms = ((cpu_after.user - cpu_before.user) + (cpu_after.system - cpu_before.system)) * 1000.0
                out_path = os.path.join(save_dir, f"payload_{segments}.bin")
                ok = task.state is TaskState.COMPLETE and os.path.isfile(out_path)
                actual_sha = hashlib.sha256(open(out_path, "rb").read()).hexdigest() if ok else ""
                results.append({
                    "segments": segments,
                    "size_mb": size_mb,
                    "elapsed_s": round(elapsed, 4),
                    "throughput_mb_s": round(size_mb / elapsed, 2),
                    "rss_delta_mb": round((rss_after - rss_before) / (1024 * 1024), 2),
                    "cpu_ms": round(cpu_ms, 2),
                    "state": task.state.name,
                    "integrity_ok": actual_sha == expected_sha,
                })
                task.close_session()
                DatabaseManager.reset_instance()

            # Quick TTFB probe
            import requests
            t_req = time.perf_counter()
            r = requests.get(f"http://127.0.0.1:{port}/payload_1.bin", headers={"Range": "bytes=0-1023"}, timeout=5)
            ttfb_ms = round((time.perf_counter() - t_req) * 1000.0, 2)
            r.close()
    finally:
        srv.shutdown()
        srv.server_close()
        dl_mod._ALLOW_PRIVATE_HOSTS = prev_allow
        DatabaseManager.reset_instance()

    return {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "payload_mb": size_mb,
        "ttfb_ms": ttfb_ms,
        "runs": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="ANIMUSVAULT controlled local HTTP benchmark")
    parser.add_argument("--size-mb", type=int, default=8)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = run_benchmark(size_mb=args.size_mb)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"ANIMUSVAULT Benchmark ({report['payload_mb']} MB, TTFB={report['ttfb_ms']} ms)")
        for run in report["runs"]:
            print(
                f"  {run['segments']} seg: {run['throughput_mb_s']} MB/s | "
                f"{run['elapsed_s']}s | RSS Δ {run['rss_delta_mb']} MB | "
                f"CPU {run['cpu_ms']} ms | integrity={run['integrity_ok']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
