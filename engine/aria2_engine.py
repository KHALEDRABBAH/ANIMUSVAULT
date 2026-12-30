import os
import re
import sys
import time
import json
import socket
import logging
import zipfile
import threading
import subprocess
import urllib.request
import urllib.error

logger = logging.getLogger(__name__)

ARIA2_URL = "https://github.com/aria2/aria2/releases/download/release-1.36.0/aria2-1.36.0-win-64bit-build1.zip"
import hashlib
import secrets
from engine.paths import resolve_app_data_dir


def _resolve_bin_dir() -> str:
    """Use bundled bin/ when readable/writable, otherwise local AppData bin/."""
    bundled = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")
    if os.path.isfile(os.path.join(bundled, "aria2c.exe")):
        return bundled
    try:
        os.makedirs(bundled, exist_ok=True)
        probe = os.path.join(bundled, ".write_test")
        with open(probe, "wb"):
            pass
        os.remove(probe)
        return bundled
    except OSError:
        fallback = os.path.join(resolve_app_data_dir(local=True), "bin")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def _find_free_local_port(preferred: int = 6822) -> int:
    """Pick the preferred localhost port if free, otherwise an ephemeral free port."""
    for candidate in (preferred, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.bind(("127.0.0.1", candidate))
                return int(sock.getsockname()[1])
        except OSError:
            continue
    return preferred


BIN_DIR = _resolve_bin_dir()
ARIA2_EXE = os.path.join(BIN_DIR, "aria2c.exe")
EXPECTED_HASH = "c82df5415125b438d72443923fea7f5f9fda1f326d0dbfac6aab16d58dbb7bf0"

class Aria2Engine:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(Aria2Engine, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self):
        if self._initialized:
            return
            
        self.port = _find_free_local_port(6822)
        # P0: Dynamic RPC Secret instead of hardcoded
        self.secret = secrets.token_hex(16)
        self.process = None
        self._last_global_download_limit = None
        self._ensure_binary()
        self._start_daemon()
        self._initialized = True

    def _ensure_binary(self):
        if os.path.exists(ARIA2_EXE):
            return

        logger.info("[ARIA2] aria2c.exe not found. Downloading...")
        os.makedirs(BIN_DIR, exist_ok=True)
        zip_path = os.path.join(BIN_DIR, "aria2.zip")
        
        try:
            req = urllib.request.Request(
                ARIA2_URL, headers={"User-Agent": "ANIMUSVAULT/1.3"}
            )
            hasher = hashlib.sha256()
            with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    out.write(chunk)

            # P0: Verify binary hash against MITM
            if hasher.hexdigest() != EXPECTED_HASH:
                raise ValueError("Hash mismatch! Aria2 download might be compromised.")

            with zipfile.ZipFile(zip_path, 'r') as zip_ref:
                for file in zip_ref.namelist():
                    if file.endswith('aria2c.exe'):
                        with zip_ref.open(file) as zf, open(ARIA2_EXE, 'wb') as f:
                            while True:
                                buf = zf.read(256 * 1024)
                                if not buf:
                                    break
                                f.write(buf)
                        break
            os.remove(zip_path)
            logger.info("[ARIA2] Successfully downloaded aria2c.exe")
        except Exception as e:
            logger.error(f"[ARIA2] Failed to download aria2: {e}")
            if os.path.exists(zip_path):
                os.remove(zip_path)

    def _start_daemon(self):
        if not os.path.exists(ARIA2_EXE):
            return

        cmd = [
            ARIA2_EXE,
            "--enable-rpc",
            "--rpc-listen-all=false",
            f"--rpc-listen-port={self.port}",
            f"--rpc-secret={self.secret}",
            "--quiet=true",
            "--continue=true",
            "--max-overall-download-limit=0",
            "--max-connection-per-server=16",
            "--split=16",
            "--min-split-size=1M"
        ]
        
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.CREATE_NO_WINDOW
            
        self.process = subprocess.Popen(cmd, creationflags=creationflags)
        logger.info("[ARIA2] Daemon started")
        
        # Wait for RPC to actually respond with a version dict (not None)
        for _ in range(15):
            if self.process.poll() is not None:
                logger.error("[ARIA2] Daemon exited prematurely with code %s", self.process.returncode)
                break
            if self.get_version():
                break
            time.sleep(0.3)

    def _call(self, method, *args):
        import urllib.request
        payload = {
            "jsonrpc": "2.0",
            "id": "1",
            "method": method,
            "params": [f"token:{self.secret}"] + list(args)
        }
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/jsonrpc",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read())
                if "error" in data:
                    logger.error(f"[ARIA2] RPC Error: {data['error']}")
                    return None
                return data.get("result")
        except Exception as e:
            logger.error(f"[ARIA2] RPC call failed: {e}")
            return None

    def get_version(self):
        return self._call("aria2.getVersion")

    def add_uri(self, uri, save_dir, options=None):
        opts = {"dir": save_dir}
        if options:
            opts.update(options)
        return self._call("aria2.addUri", [uri], opts)

    def add_torrent(self, filepath, save_dir, options=None):
        import base64
        with open(filepath, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        opts = {"dir": save_dir}
        if options:
            opts.update(options)
        return self._call("aria2.addTorrent", b64, [], opts)

    def get_files(self, gid):
        return self._call("aria2.getFiles", gid)

    def change_option(self, gid, options):
        return self._call("aria2.changeOption", gid, options)

    def set_global_download_limit(self, limit_bps):
        """Apply aria2's daemon-wide download cap (bytes per second; zero is unlimited)."""
        try:
            limit = max(0, int(limit_bps or 0))
        except (TypeError, ValueError):
            limit = 0
        if limit == self._last_global_download_limit:
            return True
        result = self._call(
            "aria2.changeGlobalOption",
            {"max-overall-download-limit": str(limit)},
        )
        if result is not None:
            self._last_global_download_limit = limit
            return True
        return False

    def tell_status(self, gid):
        return self._call("aria2.tellStatus", gid)

    def pause(self, gid):
        return self._call("aria2.pause", gid)

    def unpause(self, gid):
        return self._call("aria2.unpause", gid)

    def remove(self, gid):
        return self._call("aria2.remove", gid)

    def stop_daemon(self):
        if self.process:
            self._call("aria2.shutdown")
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
            logger.info("[ARIA2] Daemon stopped")

import atexit
atexit.register(lambda: Aria2Engine().stop_daemon() if Aria2Engine._instance else None)
