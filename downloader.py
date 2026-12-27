"""
Download engine — DownloadTask with multi-segment support (like IDM),
yt-dlp wrapper for media, and DownloadManager with parallel/sequential queue.
"""

from __future__ import annotations

from signals import DownloadSignals, ManagerSignals
import ipaddress
import json
import logging
import os
import random
import re
import shutil
import socket
import time
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional, Dict, List, Callable, Tuple
from urllib.parse import urlsplit, urlparse, unquote

import requests
from database import DatabaseManager
from integrity import (
    hash_file, normalize_checksum, normalize_algo, redact_url, redact_text_urls,
    url_has_signature_params, response_indicates_expiry,
)

logger = logging.getLogger(__name__)

CHUNK_SIZE = 65_536
SPEED_WINDOW = 5.0
MAX_RETRIES = 3
BACKOFF_BASE = 2
DEFAULT_SEGMENTS = 8
MIN_DYNAMIC_SPLIT_REMAINING = 2 * 1024 * 1024  # 2 MiB minimum remaining to split
MAX_DYNAMIC_SEGMENTS = 16
WS_PORT = 9898
STREAM_TIMEOUT = (10, 30)   # H2: (connect_timeout, read_timeout) in seconds
STALL_TIMEOUT = 60          # H2: abort if no data received for this many seconds
MIN_DISK_SPACE_MB = 100     # Minimum free disk space in MB before starting download
MAX_URL_REFRESHES = 5       # P0-D: max signed-URL re-resolutions per task run
# Test/dev escape hatch for local mock servers; never enabled in production
_ALLOW_PRIVATE_HOSTS = os.environ.get("DOWNLOADER_ALLOW_PRIVATE", "").lower() in ("1", "true", "yes")

# User-friendly error message mapping
_FRIENDLY_ERRORS = {
    403: (
        "Download blocked by the server (403 Forbidden).\n\n"
        "This usually means the server requires authentication or "
        "does not allow this type of request.\n"
        "Try opening the URL in your browser or retrying later."
    ),
    404: (
        "File not found on the server (404 Not Found).\n\n"
        "The file may have been removed, renamed, or the link may be broken."
    ),
    429: (
        "Too many requests (429 Rate Limited).\n\n"
        "The server is limiting your download speed. "
        "Please wait a few minutes and try again."
    ),
    500: (
        "Server error (500 Internal Server Error).\n\n"
        "The file hosting server is having problems. "
        "This is not an issue with your download manager. Try again later."
    ),
    502: "Server error (502 Bad Gateway). The server is temporarily unavailable. Try again later.",
    503: "Server is temporarily unavailable (503). Try again later.",
}


def _friendly_error(status_code: int, technical_msg: str) -> str:
    """Return a user-friendly error message with optional technical details."""
    friendly = _FRIENDLY_ERRORS.get(status_code)
    if friendly:
        return f"{friendly}\n\n[Technical: {technical_msg}]"
    return technical_msg

# H6: File extensions that should trigger a security warning
DANGEROUS_EXTENSIONS = frozenset([
    '.exe', '.msi', '.bat', '.cmd', '.ps1', '.vbs', '.vbe', '.js', '.jse',
    '.wsf', '.wsh', '.scr', '.pif', '.com', '.hta', '.cpl', '.reg',
    '.sh', '.bash', '.command', '.app', '.action', '.workflow',
    '.dll', '.sys', '.drv',
])

# C3: Windows reserved filenames
_WINDOWS_RESERVED = frozenset([
    'CON', 'PRN', 'AUX', 'NUL',
    'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
    'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9',
])


from utils import sanitize_filename as _sanitize_filename  # canonical helper in utils.py


def _validate_url(url: str) -> bool:
    """C2: Validate URL — only http/https, no private IPs (SSRF protection)."""
    try:
        # P0: Allow safe local files and magnets for Aria2
        if url.startswith("file://") and url.lower().endswith(".torrent"):
            return True
        if url.startswith("magnet:"):
            return True

        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https'):
            return False
        hostname = parsed.hostname
        if not hostname:
            return False
        # Resolve hostname and check for private/loopback/unspecified/multicast/IPv4-mapped IPs
        try:
            for info in socket.getaddrinfo(hostname, None):
                addr = info[4][0]
                ip = ipaddress.ip_address(addr)
                check_ip = ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip
                if not _ALLOW_PRIVATE_HOSTS and (
                    check_ip.is_private
                    or check_ip.is_loopback
                    or check_ip.is_link_local
                    or check_ip.is_reserved
                    or check_ip.is_unspecified
                    or check_ip.is_multicast
                ):
                    logger.warning("[SECURITY] Blocked request to private IP: %s -> %s", hostname, addr)
                    return False
        except socket.gaierror:
            pass  # DNS resolution failed — let requests handle it
        return True
    except Exception:
        return False


class TaskState(Enum):
    IDLE = auto()
    EXTRACTING = auto()
    RESOLVING = auto()
    PREPARING = auto()
    QUEUED = auto()
    DOWNLOADING = auto()
    PAUSED = auto()
    STOPPED = auto()
    COMPLETE = auto()
    ERROR = auto()
    RETRYING = auto()
    VERIFYING = auto()      # P0-E: checksum verification in progress
    VERIFY_FAILED = auto()  # P0-E: checksum mismatch
    REFRESHING = auto()     # P0-D: re-resolving an expired signed URL


@dataclass
class SegmentSpec:
    """P0-B: layout + integrity metadata for one download segment."""
    seg_id: int
    start: int
    end: int
    part_path: str

    @property
    def expected_size(self) -> int:
        return self.end - self.start + 1


class BandwidthLimiter:
    """A shared, cancellable token bucket for aggregate download throttling."""

    def __init__(self, limit_bps: int = 0) -> None:
        self._condition = threading.Condition()
        self._limit_bps = max(0, int(limit_bps or 0))
        self._tokens = 0.0
        self._updated_at = time.monotonic()

    @property
    def limit_bps(self) -> int:
        with self._condition:
            return self._limit_bps

    def set_limit(self, limit_bps: int) -> None:
        with self._condition:
            self._limit_bps = max(0, int(limit_bps or 0))
            capacity = self._capacity_locked()
            self._tokens = min(self._tokens, capacity)
            self._updated_at = time.monotonic()
            self._condition.notify_all()

    def _capacity_locked(self) -> float:
        if self._limit_bps <= 0:
            return 0.0
        # Keep bursts short while allowing normal network chunk sizes.
        return max(1.0, min(float(self._limit_bps) * 0.25, 64 * 1024.0))

    def consume(self, byte_count: int, stop_event: threading.Event,
                pause_event: threading.Event) -> bool:
        """Wait until bytes fit the current rate. False means the task stopped."""
        remaining = max(0, int(byte_count or 0))
        while remaining:
            if stop_event.is_set():
                return False
            if not pause_event.wait(timeout=0.1):
                continue
            with self._condition:
                if stop_event.is_set():
                    return False
                rate = self._limit_bps
                if rate <= 0:
                    return True

                now = time.monotonic()
                elapsed = max(0.0, now - self._updated_at)
                self._tokens = min(self._capacity_locked(), self._tokens + elapsed * rate)
                self._updated_at = now
                available = int(self._tokens)
                if available > 0:
                    taken = min(remaining, available)
                    self._tokens -= taken
                    remaining -= taken
                    continue

                wait_for_token = (1.0 - self._tokens) / rate
                self._condition.wait(timeout=min(0.1, max(0.001, wait_for_token)))
        return not stop_event.is_set()





class DownloadTask:
    def __init__(
        self,
        task_id: str,
        url: str,
        save_dir: str,
        filename: Optional[str] = None,
        total_size: int = 0,
        signals: Optional[DownloadSignals] = None,
        headers: Optional[dict] = None,
        engine: str = "requests",
        num_segments: int = DEFAULT_SEGMENTS,
        ytdlp_quality: str = "best",
        original_url: Optional[str] = None,
        expected_checksum: Optional[str] = None,
        checksum_algo: str = "sha256",
        duplicate_query: Optional[Callable] = None,
        re_resolve_hook: Optional[Callable] = None,
        mirrors: Optional[List[str]] = None,
        ytdlp_output_template: Optional[str] = None,
        ytdlp_format_selector: Optional[str] = None,
        bandwidth_limiter: Optional[BandwidthLimiter] = None,
        aria2_speed_limit_provider: Optional[Callable[[], int]] = None,
        segmented_enabled: bool = True,
        max_retries: Optional[int] = None,
        connect_timeout: int = STREAM_TIMEOUT[0],
        read_timeout: int = STREAM_TIMEOUT[1],
        deferred: bool = False,
        allow_insufficient_space: bool = False,
        cookie_scope_host: str = "",
        space_query: Optional[Callable] = None,
        ytdlp_audio_format: str = "",
        ytdlp_subtitles: str = "",
        ytdlp_embed_metadata: bool = False,
        ytdlp_clip_start: Optional[float] = None,
        ytdlp_clip_end: Optional[float] = None,
        ytdlp_exact_cut: bool = True,
        dynamic_splitting: bool = True,
    ) -> None:
        self.task_id = task_id
        self.url = url
        # P0-D: logical resource identity vs current temporary transport URL
        self.original_url = original_url or url
        self.save_dir = save_dir
        self.filename = filename or self._guess_filename(url)
        self.total_size = total_size
        self.created_at = time.time()
        self.downloaded = 0
        self.state = TaskState.IDLE
        self.priority = 0  # 0=normal, 1=high, 2=urgent; persisted in metadata
        self.deferred = bool(deferred)
        self.allow_insufficient_space = bool(allow_insufficient_space)
        self.space_query = space_query
        scope_host = str(cookie_scope_host or "").lower().strip(".")
        from sharepoint import _is_sharepoint_host
        self.cookie_scope_host = scope_host if _is_sharepoint_host(scope_host) else ""
        self.engine = engine
        self.signals = signals or DownloadSignals()
        # A task may normalize/remove sensitive headers for its own transport;
        # never mutate the caller's shared header dict (playlist tasks reuse it).
        self.extra_headers = dict(headers or {})
        self.num_segments = num_segments
        self.segmented_enabled = bool(segmented_enabled)
        try:
            self.max_retries = max(0, min(10, int(MAX_RETRIES if max_retries is None else max_retries)))
        except (TypeError, ValueError):
            self.max_retries = MAX_RETRIES
        try:
            connect_timeout = int(connect_timeout)
        except (TypeError, ValueError):
            connect_timeout = STREAM_TIMEOUT[0]
        try:
            read_timeout = int(read_timeout)
        except (TypeError, ValueError):
            read_timeout = STREAM_TIMEOUT[1]
        self.request_timeout = (
            max(2, min(120, connect_timeout)),
            max(5, min(300, read_timeout)),
        )
        self.ytdlp_quality = ytdlp_quality
        audio_fmt = str(ytdlp_audio_format or "").strip().lower()
        self.ytdlp_audio_format = audio_fmt if audio_fmt in {"mp3", "m4a", "flac", "opus", "wav"} else ""
        subs = str(ytdlp_subtitles or "").strip().lower()
        self.ytdlp_subtitles = subs if subs in {"ar,en", "en", "ar", "all"} else ""
        self.ytdlp_embed_metadata = bool(ytdlp_embed_metadata)
        self.ytdlp_clip_start = (
            max(0.0, float(ytdlp_clip_start))
            if ytdlp_clip_start is not None else None
        )
        self.ytdlp_clip_end = (
            max(0.0, float(ytdlp_clip_end))
            if ytdlp_clip_end is not None else None
        )
        if (self.ytdlp_clip_start is not None and self.ytdlp_clip_end is not None
                and self.ytdlp_clip_end <= self.ytdlp_clip_start):
            self.ytdlp_clip_start = None
            self.ytdlp_clip_end = None
        self.ytdlp_exact_cut = bool(ytdlp_exact_cut)
        self.dynamic_splitting = bool(dynamic_splitting)
        if (isinstance(ytdlp_output_template, str)
                and len(ytdlp_output_template) <= 240
                and not any(char in ytdlp_output_template for char in '/\\:<>|"*?')
                and not any(ord(char) < 32 for char in ytdlp_output_template)
                and ytdlp_output_template not in (".", "..")):
            self.ytdlp_output_template = ytdlp_output_template
        else:
            self.ytdlp_output_template = None
        if isinstance(ytdlp_format_selector, str):
            selector = ytdlp_format_selector.strip()
            valid_selector = (
                selector in {"best", "bestvideo+bestaudio/best"}
                or re.fullmatch(r"[A-Za-z0-9_.-]{1,80}(?:\+bestaudio)?", selector)
            )
            self.ytdlp_format_selector = selector if valid_selector else None
        else:
            self.ytdlp_format_selector = None
        self.expected_checksum = expected_checksum
        self.checksum_algo = checksum_algo or "sha256"
        self.duplicate_query = duplicate_query
        self.re_resolve_hook = re_resolve_hook
        # Section 12: verified mirrors (same resource identity — a Metalink
        # guarantees identical name/checksum for every mirror)
        self.mirrors: List[str] = [u for u in (mirrors or []) if u != url]
        self._mirror_idx = -1  # index into self.mirrors currently in use (-1 = primary)
        self._mirror_epoch = 0  # bumped on every rotation; parallel segments
                                # that exhaust retries observe it and reset
        self.integrity_status = ""  # set on completion: verified / failed / unverified
        self.db = DatabaseManager()

        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._speed_samples: deque = deque(maxlen=100)
        self._aria2_speed_bps = 0.0
        self._supports_range = False
        self._retries = 0
        self._refresh_count = 0
        self._refresh_lock = threading.Lock()
        self._refresh_epoch = 0
        self._last_refresh_ts = 0.0
        self._segment_progress: Dict[int, int] = {}
        self._segment_states: Dict[int, str] = {}  # 'idle', 'active', 'done', 'error'
        self._active_segment_count = None
        self._seg_lock = threading.Lock()  # C5: lock for segment progress
        self._speed_limit_bps = 0  # 0 = unlimited, bytes/sec
        self._task_bandwidth_limiter = BandwidthLimiter()
        self._bandwidth_limiter = bandwidth_limiter
        self._aria2_speed_limit_provider = aria2_speed_limit_provider
        self._aria2_gid = None
        self._last_db_save = 0.0  # M14: time-based progress saves
        self._last_progress_emit = 0.0  # Throttle progress signals
        self._session = requests.Session()  # H11: reuse connections
        if self.cookie_scope_host:
            # SharePoint cookies are attached to this one tenant host in the
            # requests jar, so a redirect to a file CDN never receives them.
            from http.cookies import SimpleCookie
            from requests.cookies import create_cookie

            cookie_header = None
            for key in list(self.extra_headers):
                if isinstance(key, str) and key.lower() == "cookie":
                    if cookie_header is None:
                        cookie_header = self.extra_headers[key]
                    self.extra_headers.pop(key, None)
            parsed_cookies = SimpleCookie()
            try:
                parsed_cookies.load(cookie_header or "")
            except Exception:
                parsed_cookies = SimpleCookie()
            for name, morsel in parsed_cookies.items():
                cookie = create_cookie(
                    name=name, value=morsel.value,
                    domain=self.cookie_scope_host, path="/", secure=True,
                )
                cookie.domain_specified = False
                cookie.domain_initial_dot = False
                self._session.cookies.set_cookie(cookie)
        self.error_message = ""  # Last error message for UI display

    @property
    def filepath(self) -> str:
        safe_name = _sanitize_filename(self.filename)
        base_dir = os.path.abspath(self.save_dir)
        full_path = os.path.abspath(os.path.join(base_dir, safe_name))
        
        # P0: Path Traversal Protection
        try:
            common_path = os.path.commonpath((base_dir, full_path))
        except ValueError:
            common_path = ""
        if os.path.normcase(common_path) != os.path.normcase(base_dir):
            raise ValueError(f"Path traversal detected in filename: {safe_name}")
            
        # P0: Symlink Protection
        if os.path.islink(full_path):
            raise ValueError(f"Target file is a symlink: {full_path}")
            
        return full_path

    def _unique_filepath(self) -> str:
        """P0-F: return a filepath that doesn't collide with existing files.
        Appends (1), (2), etc. Never overwrites an existing file."""
        fp = self.filepath
        if not os.path.exists(fp):
            return fp
        base, ext = os.path.splitext(fp)
        counter = 1
        while os.path.exists(f"{base} ({counter}){ext}"):
            counter += 1
            if counter > 999:  # Safety limit
                break
        new_path = f"{base} ({counter}){ext}"
        new_name = os.path.basename(new_path)
        self.filename = new_name
        self.signals.filename_resolved.emit(self.task_id, new_name)
        logger.info("[TASK-%s] File exists, renamed to: %s", self.task_id, new_name)
        return new_path

    @property
    def speed(self) -> float:
        if self.engine == "aria2":
            return max(0.0, self._aria2_speed_bps)
        if not self._speed_samples:
            return 0.0
        now = time.monotonic()
        cutoff = now - SPEED_WINDOW
        relevant = [(t, b) for t, b in self._speed_samples if t >= cutoff]
        if len(relevant) < 2:
            return 0.0
        total_bytes = sum(b for _, b in relevant)
        elapsed = relevant[-1][0] - relevant[0][0]
        return total_bytes / elapsed if elapsed > 0 else 0.0

    @property
    def eta_seconds(self) -> float:
        spd = self.speed
        if spd <= 0 or self.total_size <= 0:
            return -1
        return (self.total_size - self.downloaded) / spd

    @property
    def speed_limit(self) -> int:
        return self._speed_limit_bps

    @speed_limit.setter
    def speed_limit(self, value: int):
        self._speed_limit_bps = max(0, value)
        self._task_bandwidth_limiter.set_limit(self._speed_limit_bps)

    def _throttle(self, chunk_size: int) -> bool:
        """Apply the shared aggregate cap and optional per-task cap."""
        if self._stop_event.is_set():
            return False
        if (self._bandwidth_limiter is not None
                and not self._bandwidth_limiter.consume(
                    chunk_size, self._stop_event, self._pause_event
                )):
            return False
        return self._task_bandwidth_limiter.consume(
            chunk_size, self._stop_event, self._pause_event
        )

    def set_state(self, new_state: TaskState) -> None:
        if self._stop_event.is_set() and new_state in (
            TaskState.DOWNLOADING, TaskState.RESOLVING, TaskState.EXTRACTING,
            TaskState.PREPARING, TaskState.RETRYING, TaskState.VERIFYING,
            TaskState.REFRESHING,
        ):
            return
        old = self.state
        self.state = new_state
        logger.info("[TASK-%s][%s] %s → %s", self.task_id, self.engine, old.name, new_state.name)
        self.db.update_task_state(self.task_id, new_state.name)
        self.signals.state_changed.emit(self.task_id, new_state)

    def start(self) -> None:
        if self.deferred:
            return
        if self.state not in (TaskState.IDLE, TaskState.QUEUED, TaskState.ERROR,
                              TaskState.STOPPED, TaskState.VERIFY_FAILED):
            return
        self._stop_event.clear()
        # C2: Validate URL before starting
        if not _validate_url(self.url):
            self._fail(f"Invalid or blocked URL: {self.url}")
            return
        # Check known sizes before opening the transfer. Unknown sizes are
        # checked again immediately after the server probe in _run().
        if not self._check_space_before_transfer():
            return
        self._stop_event.clear()
        self._pause_event.set()
        self._retries = 0
        self.error_message = ""
        # Reserve this task's queue slot before the worker thread is scheduled.
        # Without this synchronous transition, the queue can see it as QUEUED
        # for another tick and launch a second worker for the same file.
        self.set_state(TaskState.PREPARING)
        threading.Thread(target=self._run, daemon=True).start()

    def _check_space_before_transfer(self) -> bool:
        """Prompt for a new folder, explicit override, or Later when needed."""
        if self.allow_insufficient_space:
            return True
        try:
            free_bytes = shutil.disk_usage(self.save_dir).free
        except OSError:
            return True
        if self.total_size <= 0:
            free_mb = free_bytes / (1024 * 1024)
            if free_mb < MIN_DISK_SPACE_MB:
                self._fail(
                    "The server did not report the file size, and free disk space is below the safe minimum.\n\n"
                    f"Only {free_mb:.0f} MB is available in {self.save_dir}."
                )
                return False
            return True
        if self.total_size <= free_bytes:
            return True

        if self.space_query is None:
            free_mb = free_bytes / (1024 * 1024)
            self._fail(
                "Not enough disk space for this download.\n\n"
                f"File size: {self.total_size / (1024*1024):.1f} MB\n"
                f"Free space: {free_mb:.0f} MB\n"
                "Please free up space or change the download directory."
            )
            return False

        try:
            selection = self.space_query(self.filename, self.total_size, self.save_dir)
        except Exception:
            logger.exception("[TASK-%s] Disk-space dialog failed", self.task_id)
            selection = None

        if not isinstance(selection, dict):
            free_mb = free_bytes / (1024 * 1024)
            self._fail(
                "Not enough disk space for this download.\n\n"
                f"File size: {self.total_size / (1024*1024):.1f} MB\n"
                f"Free space: {free_mb:.0f} MB\n"
                "Please free up space or change the download directory."
            )
            return False

        action = selection.get("action")
        if action == "download":
            target = selection.get("save_dir") or self.save_dir
            self.save_dir = os.path.abspath(target)
            self.allow_insufficient_space = bool(selection.get("allow_insufficient"))
            self.db.execute_write(
                "UPDATE tasks SET save_dir = ? WHERE id = ?",
                (self.save_dir, self.task_id),
            )
            self.db.update_task_metadata(self.task_id, {
                "allow_insufficient_space": self.allow_insufficient_space,
            })
            return True

        if action == "later":
            self.deferred = True
            self.allow_insufficient_space = False
            self.error_message = ""
            self.db.update_task_metadata(self.task_id, {
                "deferred": True,
                "allow_insufficient_space": False,
            })
            self.set_state(TaskState.IDLE)
            return False

        self.error_message = "Download cancelled before transfer because of available disk space."
        self.set_state(TaskState.STOPPED)
        return False

    def pause(self) -> None:
        if self.state == TaskState.DOWNLOADING:
            self._pause_event.clear()
            self.set_state(TaskState.PAUSED)
        elif self.state in (TaskState.PREPARING, TaskState.EXTRACTING, TaskState.RESOLVING,
                            TaskState.QUEUED, TaskState.RETRYING, TaskState.VERIFYING,
                            TaskState.REFRESHING):
            self.stop()

    def resume(self) -> None:
        if self.state == TaskState.PAUSED:
            self._pause_event.set()
            self.set_state(TaskState.DOWNLOADING)
        elif self.state in (TaskState.ERROR, TaskState.STOPPED, TaskState.VERIFY_FAILED):
            self.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()
        self._aria2_speed_bps = 0.0
        selection_event = getattr(self, "_aria2_selection_event", None)
        if selection_event is not None:
            selection_event.set()
        if self.engine == "aria2" and self._aria2_gid:
            gid = self._aria2_gid
            self._aria2_gid = None
            try:
                from aria2_engine import Aria2Engine
                engine = Aria2Engine._instance
                if engine is not None and engine._initialized:
                    threading.Thread(
                        target=engine.remove, args=(gid,), daemon=True,
                        name=f"aria2-cancel-{self.task_id}",
                    ).start()
            except Exception:
                logger.debug("Could not cancel aria2 task %s", self.task_id, exc_info=True)
        if getattr(self, '_extractor', None):
            self._extractor.stop()
        if self.state in (TaskState.DOWNLOADING, TaskState.PAUSED, TaskState.QUEUED, TaskState.RESOLVING,
                          TaskState.EXTRACTING, TaskState.PREPARING, TaskState.RETRYING,
                          TaskState.VERIFYING, TaskState.REFRESHING):
            self.set_state(TaskState.STOPPED)

    def _run(self) -> None:
        if self._stop_event.is_set():
            return
        if self.engine == "yt-dlp":
            self._run_ytdlp()
            return
        elif self.engine == "aria2":
            self._run_aria2()
            return

        # Ensure we always have a proper User-Agent
        if "User-Agent" not in self.extra_headers:
            self.extra_headers["User-Agent"] = (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )

        while self._retries <= self.max_retries and not self._stop_event.is_set():
            try:
                is_direct = self._probe_server()
                if self._stop_event.is_set():
                    return
                if not is_direct:
                    success = self._extract_direct_link()
                    if not success or self._stop_event.is_set():
                        return
                    # Re-probe the new direct link (but be lenient)
                    is_direct = self._probe_server_lenient()
                    if not is_direct:
                        # One more attempt: try downloading anyway
                        logger.warning("[TASK-%s] Re-probe says HTML, attempting download anyway...", self.task_id)

                if self._stop_event.is_set():
                    return
                if not self._check_space_before_transfer():
                    return
                # P0-F: duplicate decision before any bytes are written
                action = self._resolve_duplicate()
                if self._stop_event.is_set():
                    return
                if action == "cancel":
                    self.set_state(TaskState.STOPPED)
                    return
                if action == "use_existing":
                    self._complete_existing()
                    return

                self.set_state(TaskState.DOWNLOADING)
                if self.segmented_enabled and self._supports_range and self.total_size > 0 and self.num_segments > 1:
                    self._download_segmented()
                else:
                    self._download_single()
                return
            except requests.exceptions.HTTPError as exc:
                status = getattr(exc.response, 'status_code', 0)
                logger.warning("[TASK-%s] HTTP %d error: %s",
                               self.task_id, status, redact_text_urls(str(exc)))

                # P0-D: signed-URL expiry gets a fresh link instead of burning retries
                if self._likely_expired_url(exc):
                    if self._try_refresh_url():
                        continue  # retry immediately with the fresh URL, partial data preserved
                    self._fail(
                        "The download link expired and could not be refreshed.\n\n"
                        "Your partial download was preserved. Try again in a few minutes."
                    )
                    return

                if status == 403:
                    # 403 Forbidden workaround: rotate User-Agent and add Referer
                    self._retries += 1
                    ua_list = [
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15",
                    ]
                    import random
                    self.extra_headers["User-Agent"] = ua_list[self._retries % len(ua_list)]
                    if "Referer" not in self.extra_headers:
                        from urllib.parse import urlparse
                        parsed = urlparse(self.url)
                        self.extra_headers["Referer"] = f"{parsed.scheme}://{parsed.netloc}/"
                    if self._retries > self.max_retries:
                        self._fail(f"403 Forbidden after {self.max_retries} retries")
                        return
                    self.set_state(TaskState.RETRYING)
                    delay = min(BACKOFF_BASE ** self._retries + random.uniform(0, 1), 60)
                    logger.info("[TASK-%s] 403 workaround retry %d/%d in %.1fs", self.task_id, self._retries, self.max_retries, delay)
                    self._stop_event.wait(delay)  # Cancellable sleep
                elif status == 308:
                    # 308 Permanent Redirect — follow the Location header
                    location = getattr(exc.response, 'headers', {}).get('Location', '')
                    if location:
                        logger.info("[TASK-%s] Following 308 redirect to %s",
                                    self.task_id, redact_url(location))
                        self.url = location
                        continue
                    else:
                        self._fail(f"HTTP 308 with no Location header")
                        return
                elif status == 400:
                    self._retries += 1
                    if self._retries > self.max_retries:
                        self._fail(f"400 Bad Request after {self.max_retries} retries")
                        return
                    self.set_state(TaskState.RETRYING)
                    delay = min(BACKOFF_BASE ** self._retries + random.uniform(0, 2), 60)
                    self._stop_event.wait(delay)  # Cancellable sleep
                elif status == 429 or status in (500, 502, 503, 504):
                    self._retries += 1
                    if self._retries > self.max_retries:
                        self._fail_http(status, str(exc))
                        return
                    retry_after = None
                    try:
                        retry_after = float(getattr(exc.response, "headers", {}).get("Retry-After", ""))
                    except (TypeError, ValueError):
                        pass
                    delay = min(max(0.0, retry_after) if retry_after is not None
                                else BACKOFF_BASE ** self._retries + random.uniform(0, 1), 120)
                    self.set_state(TaskState.RETRYING)
                    logger.info("[TASK-%s] HTTP %d retry %d/%d in %.1fs",
                                self.task_id, status, self._retries, self.max_retries, delay)
                    self._stop_event.wait(delay)
                else:
                    self._fail(f"HTTP {status}: {exc}")
                    return
            except (requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                self._retries += 1
                if self._retries > self.max_retries:
                    self._fail(f"Connection failed after {self.max_retries} retries: {exc}")
                    return
                self.set_state(TaskState.RETRYING)
                delay = min(BACKOFF_BASE ** self._retries + random.uniform(0, 2), 60)
                logger.warning("[TASK-%s] Retry %d/%d in %.1fs", self.task_id, self._retries, self.max_retries, delay)
                self._stop_event.wait(delay)  # Cancellable sleep
            except requests.Timeout as exc:
                self._retries += 1
                if self._retries > self.max_retries:
                    self._fail(f"Timeout after {self.max_retries} retries: {exc}")
                    return
                self.set_state(TaskState.RETRYING)
                delay = min(BACKOFF_BASE ** self._retries + random.uniform(0, 1), 30)
                logger.warning("[TASK-%s] Timeout retry %d/%d in %.1fs", self.task_id, self._retries, self.max_retries, delay)
                self._stop_event.wait(delay)  # Cancellable sleep
            except Exception as exc:
                self._fail(str(exc))
                return

    def _extract_direct_link(self) -> bool:
        if self._stop_event.is_set():
            return False
        self.set_state(TaskState.EXTRACTING)
        from browser_handler import BrowserExtractor
        
        # Some hosts (like datanodes.to) require solving Cloudflare Turnstile captchas
        needs_visible = any(domain in self.url for domain in ["datanodes.to"])
        
        self._extractor = BrowserExtractor(self.url, timeout=90, headless=not needs_visible)
        try:
            res = self._extractor.extract()
        finally:
            self._extractor = None
        
        if res.success and res.direct_url:
            logger.info("[TASK-%s] Extraction success: %s", self.task_id, redact_url(res.direct_url))
            # Set Referer to original page
            self.extra_headers["Referer"] = self.url
            self.url = res.direct_url
            if res.filename:
                self.filename = res.filename
                self.signals.filename_resolved.emit(self.task_id, self.filename)
            if res.cookies:
                cookie_str = "; ".join([f"{k}={v}" for k, v in res.cookies.items()])
                self.extra_headers["Cookie"] = cookie_str
            if res.user_agent:
                self.extra_headers["User-Agent"] = res.user_agent
            return True
        else:
            self._fail(f"Extraction failed: {res.error}")
            return False

    def _http_request_safe(self, method: str, url: str, *, headers=None,
                           stream: bool = False, max_redirects: int = 8):
        """Follow redirects manually while validating every hop with _validate_url."""
        from urllib.parse import urljoin
        current = url
        req_headers = dict(headers or {})
        fn = self._session.head if method.upper() == "HEAD" else self._session.get
        for _ in range(max_redirects + 1):
            if not _validate_url(current):
                raise ValueError(f"Blocked unsafe URL or redirect: {redact_url(current)}")
            kwargs = {"headers": req_headers, "allow_redirects": False, "timeout": self.request_timeout}
            if method.upper() != "HEAD":
                kwargs["stream"] = stream
            resp = fn(current, **kwargs)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("Location")
                if not loc:
                    return resp
                resp.close()
                next_url = urljoin(current, loc)
                if self.cookie_scope_host:
                    next_host = (urlparse(next_url).hostname or "").lower().rstrip(".")
                    if next_host != self.cookie_scope_host:
                        req_headers = {k: v for k, v in req_headers.items() if k.lower() != "referer"}
                current = next_url
                continue
            return resp
        raise ValueError(f"Too many redirects while fetching {redact_url(url)}")

    def _probe_server(self) -> bool:
        if self._stop_event.is_set():
            return False
        self.set_state(TaskState.PREPARING)
        if self._stop_event.is_set():
            return False
        headers = {**self.extra_headers}
        try:
            resp = self._http_request_safe("HEAD", self.url, headers=headers)
            resp.raise_for_status()
        except Exception:
            try:
                resp = self._http_request_safe("GET", self.url, headers=headers, stream=True)
            except Exception as e:
                logger.warning("[TASK-%s] Probe failed: %s",
                               self.task_id, redact_text_urls(str(e)))
                return False

        h = resp.headers
        content_type = h.get("content-type", "").lower()
        if "text/html" in content_type:
            if hasattr(resp, "close"):
                resp.close()
            return False

        self._supports_range = "bytes" in h.get("accept-ranges", "").lower()

        server_fn = self._parse_cd(h.get("content-disposition", ""))
        if server_fn:
            self.filename = server_fn
            self.signals.filename_resolved.emit(self.task_id, self.filename)

        cl = h.get("content-length")
        if cl and self.total_size == 0:
            self.total_size = int(cl)
            self.signals.size_resolved.emit(self.task_id, self.total_size)

        if hasattr(resp, "close"):
            resp.close()
        return True

    def _probe_server_lenient(self) -> bool:
        """Like _probe_server but doesn't fail on ambiguous content-type."""
        headers = {**self.extra_headers}
        try:
            resp = self._http_request_safe("HEAD", self.url, headers=headers)
        except Exception:
            try:
                resp = self._http_request_safe("GET", self.url, headers=headers, stream=True)
            except Exception:
                return True  # Assume it's fine and let download try

        h = resp.headers
        content_type = h.get("content-type", "").lower()
        
        # Only reject if it's definitely HTML
        if "text/html" in content_type:
            if hasattr(resp, "close"):
                resp.close()
            return False

        self._supports_range = "bytes" in h.get("accept-ranges", "").lower()

        server_fn = self._parse_cd(h.get("content-disposition", ""))
        if server_fn:
            self.filename = server_fn
            self.signals.filename_resolved.emit(self.task_id, self.filename)

        cl = h.get("content-length")
        if cl and self.total_size == 0:
            self.total_size = int(cl)
            self.signals.size_resolved.emit(self.task_id, self.total_size)

        if hasattr(resp, "close"):
            resp.close()
        return True

    def _validate_range_response(self, resp, req_start: int, req_end: Optional[int], total_size: int) -> Optional[str]:
        """P0-A: strict validation of a ranged response. Returns an error string or None.
        Requires 206 Partial Content and a Content-Range that matches the request."""
        if resp.status_code != 206:
            return f"expected 206 Partial Content, got {resp.status_code}"
        cr = resp.headers.get("Content-Range", "")
        m = re.match(r"^bytes\s+(\d+)-(\d+)/(\d+|\*)$", cr.strip())
        if not m:
            return "response is missing a valid Content-Range header"
        s, e, t = int(m.group(1)), int(m.group(2)), m.group(3)
        if s != req_start:
            return f"Content-Range starts at byte {s} but {req_start} was requested"
        if req_end is not None and e != req_end:
            return f"Content-Range ends at byte {e} but {req_end} was requested"
        if t != "*" and total_size > 0 and int(t) != total_size:
            return f"Content-Range total {t} does not match the expected file size {total_size}"
        return None

    def _download_single(self) -> None:
        final = self.filepath
        part_path = f"{final}.part"

        # Already complete on disk from a previous run
        if os.path.exists(final):
            final_size = os.path.getsize(final)
            if self.total_size > 0 and final_size == self.total_size:
                self.downloaded = self.total_size
                self._complete()
                return
            if self.total_size > 0 and final_size > self.total_size:
                self._fail(
                    "A file with this name already exists and is larger than the expected download.\n"
                    "Nothing was overwritten. Choose another name or move the existing file."
                )
                return

        existing = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        if self.total_size > 0 and existing > self.total_size:
            logger.warning("[TASK-%s] Partial file is larger than the expected size (%d > %d); discarding partial data.",
                           self.task_id, existing, self.total_size)
            os.remove(part_path)
            existing = 0
        if existing > 0 and not self._supports_range:
            logger.warning("[TASK-%s] Server does not advertise resume support; restarting from the beginning.",
                           self.task_id)
            os.remove(part_path)
            existing = 0

        headers = {**self.extra_headers}
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"

        resp = self._http_request_safe("GET", self.url, headers=headers, stream=True)

        if resp.status_code == 416 and existing > 0:
            resp.close()
            os.remove(part_path)
            existing = 0
            headers.pop("Range", None)
            resp = self._http_request_safe("GET", self.url, headers=headers, stream=True)

        resp.raise_for_status()

        if existing == 0:
            if resp.status_code != 200:
                resp.close()
                self._fail(f"Unexpected response status {resp.status_code} for a full download request.")
                return
        else:
            # P0-A: never append a full 200 OK response onto partial data
            if resp.status_code != 206:
                resp.close()
                self._fail(
                    "Could not safely resume: the server ignored the resume request "
                    f"(returned {resp.status_code} instead of 206 Partial Content).\n"
                    "Your partial download was preserved and nothing was overwritten."
                )
                return
            req_end = self.total_size - 1 if self.total_size > 0 else None
            err = self._validate_range_response(resp, existing, req_end, self.total_size)
            if err:
                resp.close()
                self._fail(f"Could not safely resume: {err}.\nYour partial download was preserved.")
                return
            self.downloaded = existing
            logger.info("[TASK-%s] Resuming from byte %d.", self.task_id, existing)

        if self.total_size == 0:
            cl = resp.headers.get("content-length")
            if cl:
                self.total_size = int(cl) + (existing if resp.status_code == 206 else 0)
                self.signals.size_resolved.emit(self.task_id, self.total_size)

        mode = "ab" if existing > 0 else "wb"
        try:
            with open(part_path, mode) as f:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    if self._stop_event.is_set():
                        resp.close()
                        return
                    self._pause_event.wait()
                    if self._stop_event.is_set():
                        resp.close()
                        return
                    if chunk:
                        if not self._throttle(len(chunk)):
                            resp.close()
                            return
                        f.write(chunk)
                        self.downloaded += len(chunk)
                        self._speed_samples.append((time.monotonic(), len(chunk)))
                        now = time.monotonic()
                        # Throttle progress signals to max 10/sec
                        if now - self._last_progress_emit >= 0.1:
                            self.signals.progress.emit(self.task_id, self.downloaded, self.total_size, self.speed)
                            self._last_progress_emit = now
                        # M14: time-based DB saves (every 5s instead of byte-count)
                        if now - self._last_db_save >= 5.0:
                            self.db.update_task_progress(self.task_id, self.downloaded, self.total_size)
                            self._last_db_save = now
        except OSError as e:
            # Network errors raised mid-stream must reach _run's retry handlers,
            # not be misreported as disk failures
            if isinstance(e, requests.exceptions.RequestException):
                raise
            self._fail(f"Disk write error: {e}")
            return

        self._finalize_single(part_path, final)

    def _finalize_single(self, part_path: str, final: str) -> None:
        """P0-A: verify the assembled size and move .part to the final path atomically."""
        actual = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        if self.total_size > 0 and actual != self.total_size:
            self._fail(
                f"Download stopped before completion ({actual:,} of {self.total_size:,} bytes).\n"
                "Partial data was preserved and the download can be resumed."
            )
            return
        try:
            self._replace_final(final)
            os.replace(part_path, final)
        except OSError as e:
            self._fail(f"Could not finalize the download: {e}")
            return
        self._complete()

    def _replace_final(self, final: str) -> None:
        """P0-F: never silently delete a pre-existing file; move it aside instead."""
        if os.path.exists(final):
            stale = final + ".stale"
            index = 1
            while os.path.lexists(stale):
                stale = f"{final}.stale ({index})"
                index += 1
            logger.warning("[TASK-%s] Moving pre-existing file to: %s", self.task_id, os.path.basename(stale))
            os.replace(final, stale)

    def _persist_segment_specs(self, specs: List[SegmentSpec]) -> None:
        """Persist current segment boundaries so dynamic splits survive restarts."""
        payload = [
            {"seg_id": s.seg_id, "start": s.start, "end": s.end}
            for s in sorted(specs, key=lambda x: x.seg_id)
        ]
        self.db.update_task_segments(self.task_id, payload)

    def _load_persisted_segment_specs(self) -> Optional[List[SegmentSpec]]:
        """Reload persisted segment boundaries if they form a gap-free cover of total_size."""
        if self.total_size <= 0:
            return None
        saved = self.db.get_task_segments(self.task_id)
        if not saved:
            return None
        specs: List[SegmentSpec] = []
        try:
            for item in saved:
                seg_id = int(item["seg_id"])
                start = int(item["start"])
                end = int(item["end"])
                if seg_id < 0 or start < 0 or end < start:
                    return None
                specs.append(SegmentSpec(
                    seg_id=seg_id, start=start, end=end,
                    part_path=f"{self.filepath}.part{seg_id}",
                ))
        except (KeyError, TypeError, ValueError):
            return None
        ordered = sorted(specs, key=lambda x: x.start)
        expected_next = 0
        for s in ordered:
            if s.start != expected_next:
                return None
            expected_next = s.end + 1
        if expected_next != self.total_size:
            return None
        self._active_segment_count = len(specs)
        return sorted(specs, key=lambda x: x.seg_id)

    def _build_segment_specs(self) -> List[SegmentSpec]:
        """P0-B: deterministic, gap-free, non-overlapping segment layout (reuses saved splits)."""
        persisted = self._load_persisted_segment_specs()
        if persisted:
            return persisted
        count = max(1, min(self.num_segments, self.total_size)) if self.total_size > 0 else 1
        self._active_segment_count = count
        seg_size = self.total_size // count
        specs: List[SegmentSpec] = []
        for i in range(count):
            start = i * seg_size
            end = self.total_size - 1 if i == count - 1 else (start + seg_size - 1)
            specs.append(SegmentSpec(
                seg_id=i, start=start, end=end,
                part_path=f"{self.filepath}.part{i}",
            ))
        return specs

    def _effective_segment_count(self) -> int:
        if self.total_size <= 0:
            return max(1, self.num_segments)
        return max(1, min(self.num_segments, self.total_size))

    def _cleanup_orphan_parts(self, keep: set) -> None:
        """Remove partial files that don't belong to the current layout (old segment
        counts, leftover .tmp merges). Valid parts are never touched."""
        base_path = self.filepath
        directory = os.path.dirname(base_path)
        base_name = os.path.basename(base_path)
        part_prefix = base_name + ".part"
        try:
            with os.scandir(directory) as entries:
                candidates = []
                for entry in entries:
                    if entry.name == base_name + ".tmp":
                        candidates.append(entry.path)
                    elif entry.name.startswith(part_prefix):
                        suffix = entry.name[len(part_prefix):]
                        if not suffix or suffix.isdigit():
                            candidates.append(entry.path)
        except OSError as e:
            logger.warning("[TASK-%s] Could not inspect partial files in %s: %s",
                           self.task_id, directory, e)
            return

        for path in candidates:
            if path in keep:
                continue
            try:
                os.remove(path)
                logger.info("[TASK-%s] Removed stale partial file: %s", self.task_id, os.path.basename(path))
            except OSError as e:
                logger.warning("[TASK-%s] Could not remove stale file %s: %s",
                               self.task_id, os.path.basename(path), e)

    def _download_segmented(self) -> None:
        specs = self._build_segment_specs()
        self._cleanup_orphan_parts({s.part_path for s in specs})

        # P0-C: disk is the canonical source of segment progress
        self._segment_progress = {}
        self._segment_states = {}
        for s in specs:
            size = os.path.getsize(s.part_path) if os.path.exists(s.part_path) else 0
            if size > s.expected_size:
                logger.warning("[TASK-%s] Segment %d partial data is invalid (%d > %d expected); re-downloading it.",
                               self.task_id, s.seg_id, size, s.expected_size)
                try:
                    os.remove(s.part_path)
                except OSError as e:
                    self._fail(f"Segment {s.seg_id} disk error: {e}")
                    return
                size = 0
            self._segment_progress[s.seg_id] = min(size, s.expected_size)
            self._segment_states[s.seg_id] = 'done' if size == s.expected_size else 'idle'
        self._emit_segments()

        errors: List[str] = []
        max_cap = min(32, max(len(specs), MAX_DYNAMIC_SEGMENTS))
        with ThreadPoolExecutor(max_workers=max_cap) as executor:
            pending = {executor.submit(self._download_segment, s): s for s in specs}
            from concurrent.futures import wait as _cf_wait, FIRST_COMPLETED
            while pending:
                done, _ = _cf_wait(pending.keys(), return_when=FIRST_COMPLETED)
                for future in done:
                    pending.pop(future, None)
                    err = future.result()
                    if err:
                        errors.append(err)
                    elif (self.dynamic_splitting
                          and not errors
                          and not self._stop_event.is_set()
                          and len(specs) < max_cap):
                        stolen = self._try_steal_segment(specs)
                        if stolen is not None:
                            pending[executor.submit(self._download_segment, stolen)] = stolen

        if self._stop_event.is_set():
            return

        if errors:
            # P0-B: preserve all successful segments — only the failed ones retry on resume
            self._fail(
                "Some parts could not be downloaded:\n  " + "\n  ".join(errors) +
                "\n\nCompleted parts were preserved — resuming will retry only the missing parts."
            )
            return

        self._verify_and_merge(specs)

    def _try_steal_segment(self, specs: List[SegmentSpec]) -> Optional[SegmentSpec]:
        """IDM-style dynamic segment splitting: split the largest active segment in half."""
        with self._seg_lock:
            best_donor = None
            best_remaining = 0
            best_written = 0
            for candidate in specs:
                if self._segment_states.get(candidate.seg_id) != "active":
                    continue
                written = self._segment_progress.get(candidate.seg_id, 0)
                remaining = candidate.expected_size - written
                if remaining >= MIN_DYNAMIC_SPLIT_REMAINING and remaining > best_remaining:
                    best_donor = candidate
                    best_remaining = remaining
                    best_written = written
            if best_donor is None:
                return None

            split_point = best_donor.start + best_written + (best_remaining // 2)
            if split_point <= best_donor.start + best_written or split_point > best_donor.end:
                return None

            old_end = best_donor.end
            best_donor.end = split_point - 1
            new_id = len(specs)
            new_spec = SegmentSpec(
                seg_id=new_id,
                start=split_point,
                end=old_end,
                part_path=f"{self.filepath}.part{new_id}",
            )
            specs.append(new_spec)
            self._active_segment_count = len(specs)
            self._segment_progress[new_id] = 0
            self._segment_states[new_id] = "idle"
            logger.info(
                "[TASK-%s] Dynamically split segment %d at byte %d -> new segment %d (%d-%d)",
                self.task_id, best_donor.seg_id, split_point, new_id, split_point, old_end,
            )
            self._persist_segment_specs(specs)
            return new_spec

    def _verify_and_merge(self, specs: List[SegmentSpec]) -> None:
        """P0-B: verify every segment (existence, size, ordering, gaps) before merging."""
        total_expected = 0
        prev_end = -1
        for s in sorted(specs, key=lambda x: x.start):
            if s.start != prev_end + 1:
                self._fail(f"Cannot assemble: segment layout has a gap/overlap before byte {s.start}.")
                return
            prev_end = s.end
            if not os.path.exists(s.part_path):
                self._fail(f"Cannot assemble: segment {s.seg_id} is missing. Preserved parts remain on disk.")
                return
            size = os.path.getsize(s.part_path)
            if size != s.expected_size:
                self._fail(
                    f"Cannot assemble: segment {s.seg_id} has {size:,} bytes "
                    f"(expected {s.expected_size:,}). Preserved parts remain on disk."
                )
                return
            total_expected += s.expected_size
        if self.total_size > 0 and total_expected != self.total_size:
            self._fail(
                f"Cannot assemble: segments cover {total_expected:,} bytes but the file is {self.total_size:,} bytes."
            )
            return

        tmp_filepath = f"{self.filepath}.tmp"
        written = 0
        try:
            with open(tmp_filepath, "wb") as outfile:
                for s in sorted(specs, key=lambda x: x.start):
                    with open(s.part_path, "rb") as pf:
                        while True:
                            chunk = pf.read(CHUNK_SIZE * 4)
                            if not chunk:
                                break
                            outfile.write(chunk)
                            written += len(chunk)
        except OSError as e:
            if os.path.exists(tmp_filepath):
                try:
                    os.remove(tmp_filepath)
                except OSError as rm_err:
                    logger.warning("[TASK-%s] Could not remove partial merge file: %s", self.task_id, rm_err)
            self._fail(f"Assembly disk error: {e}")
            return

        if self.total_size > 0 and written != self.total_size:
            try:
                os.remove(tmp_filepath)
            except OSError as rm_err:
                logger.warning("[TASK-%s] Could not remove partial merge file: %s", self.task_id, rm_err)
            self._fail(f"Assembly verification failed: wrote {written:,} bytes (expected {self.total_size:,}).")
            return

        try:
            self._replace_final(self.filepath)
            os.replace(tmp_filepath, self.filepath)
        except OSError as e:
            self._fail(f"Could not finalize the download: {e}")
            return

        for s in specs:
            try:
                os.remove(s.part_path)
            except OSError as e:
                logger.warning("[TASK-%s] Could not remove segment file %s: %s",
                               self.task_id, os.path.basename(s.part_path), e)

        self.db.update_task_segments(self.task_id, None)
        self._complete()

    def _download_segment(self, spec: SegmentSpec) -> Optional[str]:
        """P0-A/P0-B: download one segment with strict range validation.
        Returns an error string on failure, None on success. Never deletes
        other segments' files."""
        seg_id, start, part_path = spec.seg_id, spec.start, spec.part_path
        headers = {**self.extra_headers}
        self._update_segment_state(seg_id, 'active')

        retries = 0
        max_seg_retries = self.max_retries

        while retries <= max_seg_retries:
            if self._stop_event.is_set():
                self._update_segment_state(seg_id, 'idle')
                return None

            # Always snapshot dynamic bounds under _seg_lock so a work-stealing
            # split performed by another thread is respected immediately on retry.
            with self._seg_lock:
                cur_end = spec.end
                expected = spec.expected_size

            existing = os.path.getsize(part_path) if os.path.exists(part_path) else 0
            if existing == expected:
                with self._seg_lock:
                    self._segment_progress[seg_id] = expected
                self._update_segment_state(seg_id, 'done')
                self._update_total_progress()
                return None
            if existing > expected:
                logger.warning("[TASK-%s] Segment %d partial data invalid (%d > %d); discarding it.",
                               self.task_id, seg_id, existing, expected)
                try:
                    os.remove(part_path)
                except OSError as e:
                    self._update_segment_state(seg_id, 'error')
                    return f"Segment {seg_id} disk error: {e}"
                existing = 0
                with self._seg_lock:
                    self._segment_progress[seg_id] = 0

            current_start = start + existing
            if existing > 0:
                logger.info("[TASK-%s] Segment %d resuming from byte %d.", self.task_id, seg_id, current_start)
            headers["Range"] = f"bytes={current_start}-{cur_end}"

            request_epoch = self._refresh_epoch
            request_mirror_epoch = self._mirror_epoch
            try:
                resp = self._http_request_safe("GET", self.url, headers=headers, stream=True)
                if resp.status_code == 416:
                    resp.close()
                    if existing > 0:
                        try:
                            os.remove(part_path)
                        except OSError as e:
                            self._update_segment_state(seg_id, 'error')
                            return f"Segment {seg_id} disk error: {e}"
                        existing = 0
                        with self._seg_lock:
                            self._segment_progress[seg_id] = 0
                    retries += 1
                    continue

                resp.raise_for_status()

                # P0-A: a ranged request must be answered with 206, never a full 200
                if resp.status_code != 206:
                    resp.close()
                    self._update_segment_state(seg_id, 'error')
                    return (f"Segment {seg_id}: server returned {resp.status_code} "
                            f"for a ranged request (expected 206 Partial Content).")

                err = self._validate_range_response(resp, current_start, cur_end, self.total_size)
                if err:
                    resp.close()
                    self._update_segment_state(seg_id, 'error')
                    return f"Segment {seg_id}: {err}"

                mode = "ab" if existing > 0 else "wb"
                try:
                    with open(part_path, mode) as f:
                        for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                            if self._stop_event.is_set():
                                resp.close()
                                self._update_segment_state(seg_id, 'idle')
                                return None
                            self._pause_event.wait()
                            if self._stop_event.is_set():
                                resp.close()
                                self._update_segment_state(seg_id, 'idle')
                                return None
                            if chunk:
                                if not self._throttle(len(chunk)):
                                    resp.close()
                                    self._update_segment_state(seg_id, 'idle')
                                    return None
                                with self._seg_lock:  # C5: thread-safe + dynamic split bound
                                    cur_expected = spec.expected_size
                                    cur_written = self._segment_progress[seg_id]
                                    needed = max(0, cur_expected - cur_written)
                                    if needed == 0:
                                        resp.close()
                                        break
                                    if len(chunk) > needed:
                                        chunk = chunk[:needed]
                                    f.write(chunk)
                                    self._segment_progress[seg_id] += len(chunk)
                                    done_early = self._segment_progress[seg_id] >= cur_expected
                                self._speed_samples.append((time.monotonic(), len(chunk)))
                                self._update_total_progress()
                                if done_early:
                                    resp.close()
                                    break
                except OSError as e:
                    # requests exceptions inherit from OSError — they are network
                    # errors and must be retried by the outer handlers, not
                    # misclassified as disk failures
                    if isinstance(e, requests.exceptions.RequestException):
                        raise
                    self._update_segment_state(seg_id, 'error')
                    return f"Segment {seg_id} disk error: {e}"

                with self._seg_lock:
                    final_expected = spec.expected_size
                actual = os.path.getsize(part_path)
                if actual != final_expected:
                    self._update_segment_state(seg_id, 'error')
                    return f"Segment {seg_id} downloaded {actual:,} bytes (expected {final_expected:,})."
                self._update_segment_state(seg_id, 'done')
                return None  # Success

            except requests.exceptions.HTTPError as exc:
                status = getattr(exc.response, 'status_code', 0)
                # P0-D: expired signed link — refresh and retry without consuming a retry
                if self._likely_expired_url(exc):
                    if self._try_refresh_url(since_epoch=request_epoch):
                        continue
                    self._update_segment_state(seg_id, 'error')
                    return f"Segment {seg_id}: the download link expired and could not be refreshed."
                if status == 403:
                    # Specific 403 fallback for segments
                    ua_list = [
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
                    ]
                    headers["User-Agent"] = ua_list[retries % len(ua_list)]
                elif status == 416:
                    # Range not satisfiable, might be finished
                    break
                # Other HTTP errors might be temporary, log and retry
                logger.warning("[TASK-%s] Segment %d HTTP %d error: %s",
                               self.task_id, seg_id, status, redact_text_urls(str(exc)))
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                    requests.exceptions.ChunkedEncodingError) as exc:
                logger.warning("[TASK-%s] Segment %d network error: %s",
                               self.task_id, seg_id, redact_text_urls(str(exc)))

            retries += 1
            if retries <= max_seg_retries and not self._stop_event.is_set():
                delay = BACKOFF_BASE ** retries + random.uniform(0, 1)
                self._stop_event.wait(delay)  # Cancellable sleep

            # Section 12: mirror rotation — when retries are exhausted:
            #  - if another segment already rotated since our request began,
            #    reset and retry against the new mirror
            #  - else rotate ourselves while verified mirrors remain
            if retries > max_seg_retries and self.mirrors and \
                    not self._stop_event.is_set() and \
                    (self._mirror_epoch > request_mirror_epoch or self._try_next_mirror()):
                retries = 0
                request_mirror_epoch = self._mirror_epoch
                headers.pop("Range", None)

        self._update_segment_state(seg_id, 'error')
        return f"Segment {seg_id} failed after {max_seg_retries} retries"

    def _update_segment_state(self, seg_id: int, state: str) -> None:
        self._segment_states[seg_id] = state
        self._emit_segments()

    def _emit_segments(self) -> None:
        # Avoid emitting too frequently, but ensures GUI gets the color state
        count = self._active_segment_count or self._effective_segment_count()
        state_list = [self._segment_states.get(i, 'idle') for i in range(count)]
        self.signals.segments_updated.emit(self.task_id, state_list)

    def _update_total_progress(self) -> None:
        with self._seg_lock:  # C5: thread-safe read
            self.downloaded = sum(self._segment_progress.values())
        # P0: Throttle progress signal emissions to max 10/sec (same as single-download)
        now = time.monotonic()
        if now - self._last_progress_emit >= 0.1:
            self.signals.progress.emit(self.task_id, self.downloaded, self.total_size, self.speed)
            self._last_progress_emit = now
        # M14: time-based DB saves
        if now - self._last_db_save >= 5.0:
            self.db.update_task_progress(self.task_id, self.downloaded, self.total_size)
            self._last_db_save = now

    def _run_aria2(self) -> None:
        try:
            if self._stop_event.is_set():
                return
            from aria2_engine import Aria2Engine
            engine = Aria2Engine()
            if self._aria2_speed_limit_provider is not None:
                engine.set_global_download_limit(self._aria2_speed_limit_provider())

            if self._stop_event.is_set():
                return

            if self._stop_event.is_set():
                return
            
            self.set_state(TaskState.RESOLVING)
            if self._stop_event.is_set():
                return
            
            is_torrent = False
            if self.url.startswith("file:///"):
                is_torrent = True
                import urllib.request
                filepath = urllib.request.url2pathname(self.url[8:])
                torrent_options = {
                    "pause": "true",
                    "max-connection-per-server": str(self.num_segments),
                }
                if self._speed_limit_bps > 0:
                    torrent_options["max-download-limit"] = str(self._speed_limit_bps)
                res = engine.add_torrent(filepath, self.save_dir, options={
                    **torrent_options,
                })
            else:
                options = {"max-download-limit": str(self._speed_limit_bps)} \
                    if self._speed_limit_bps > 0 else None
                options = dict(options or {})
                options.update({
                    "split": str(self.num_segments),
                    "max-connection-per-server": str(self.num_segments),
                })
                res = engine.add_uri(self.url, self.save_dir, options=options)
                
            if not res:
                self._fail("Failed to add task to Aria2")
                return
                
            gid = res
            self._aria2_gid = gid
            
            if is_torrent:
                self.set_state(TaskState.PAUSED)
                
                files = []
                for _ in range(10):
                    files = engine.get_files(gid)
                    if files:
                        break
                    time.sleep(0.5)
                
                if files:
                    selection_event = threading.Event()
                    
                    def selection_callback(selected_indices_str: str):
                        if not selected_indices_str or self._stop_event.is_set():
                            self._stop_event.set()
                            engine.remove(gid)
                            self._aria2_gid = None
                            selection_event.set()
                            return
                        engine.change_option(gid, {"select-file": selected_indices_str})
                        engine.unpause(gid)
                        selection_event.set()

                    self._aria2_selection_event = selection_event
                    self.signals.torrent_files_ready.emit(self.task_id, files, selection_callback)
                    while not selection_event.wait(timeout=0.1):
                        if self._stop_event.is_set():
                            engine.remove(gid)
                            self._aria2_gid = None
                            return
                    self._aria2_selection_event = None
                else:
                    engine.unpause(gid)
                    
            self.set_state(TaskState.DOWNLOADING)
            
            # Poll status
            while not self._stop_event.is_set():
                if not self._pause_event.is_set():
                    engine.pause(gid)
                    self._pause_event.wait()
                    if self._stop_event.is_set():
                        break
                    engine.unpause(gid)
                    self.set_state(TaskState.DOWNLOADING)
                    
                status = engine.tell_status(gid)
                if not status:
                    time.sleep(1)
                    continue
                    
                state = status.get("status")
                completed_length = int(status.get("completedLength", 0))
                total_length = int(status.get("totalLength", 0))
                download_speed = int(status.get("downloadSpeed", 0))
                
                # Update filename if not set
                if not self.filename or self.filename == "Unknown":
                    files = status.get("files", [])
                    if files and files[0].get("path"):
                        self.filename = os.path.basename(files[0]["path"])
                        self.signals.filename_resolved.emit(self.task_id, self.filename)
                
                self.downloaded = completed_length
                if total_length > 0:
                    self.total_size = total_length
                    self.signals.size_resolved.emit(self.task_id, total_length)
                    
                # Smooth speed reporting
                now = time.monotonic()
                avg_speed = float(max(0, download_speed))
                self._aria2_speed_bps = avg_speed
                
                self.signals.progress.emit(self.task_id, completed_length, total_length, avg_speed)
                
                if state == "complete":
                    self._aria2_speed_bps = 0.0
                    self.set_state(TaskState.COMPLETE)
                    self.signals.completed.emit(self.task_id)
                    return
                elif state == "error":
                    self._aria2_speed_bps = 0.0
                    err_msg = status.get("errorMessage", "Unknown Aria2 error")
                    self._fail(err_msg)
                    return
                elif state == "removed":
                    self._aria2_speed_bps = 0.0
                    self._fail("Task removed from Aria2")
                    return
                    
                time.sleep(1)
                
        except Exception as e:
            self._fail(f"Aria2 engine error: {e}")
            
    def _run_ytdlp(self) -> None:
        if self._stop_event.is_set():
            return
        self.set_state(TaskState.DOWNLOADING)
        if self._stop_event.is_set():
            return
        try:
            import yt_dlp
        except ImportError:
            self._fail("yt-dlp is not installed")
            return

        # Track the actual final filename from yt-dlp postprocessing
        self._ytdlp_final_path = None
        ytdlp_last_downloaded = 0

        def progress_hook(d: dict) -> None:
            nonlocal ytdlp_last_downloaded
            if self._stop_event.is_set():
                raise Exception("Download stopped by user")
            self._pause_event.wait()

            if d["status"] == "downloading":
                downloaded = d.get("downloaded_bytes", 0)
                delta = downloaded if downloaded < ytdlp_last_downloaded else downloaded - ytdlp_last_downloaded
                ytdlp_last_downloaded = downloaded
                if delta > 0:
                    if not self._throttle(delta):
                        raise RuntimeError("Download stopped by user")
                    self._speed_samples.append((time.monotonic(), delta))
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                speed = self.speed

                if total and self.total_size == 0:
                    self.total_size = total
                    self.signals.size_resolved.emit(self.task_id, total)
                self.downloaded = downloaded
                # Throttle progress signals to max 10/sec
                now = time.monotonic()
                if now - self._last_progress_emit >= 0.1:
                    self.signals.progress.emit(self.task_id, downloaded, total, speed)
                    self._last_progress_emit = now

            elif d["status"] == "finished":
                fn = d.get("filename", "")
                if fn:
                    self._ytdlp_final_path = fn

        def postprocessor_hook(d: dict) -> None:
            """Track the final file after postprocessing (merge, convert)."""
            if d.get("status") == "started" and not self._stop_event.is_set():
                self.set_state(TaskState.VERIFYING)
            if d.get("status") == "finished":
                info = d.get("info_dict", {})
                filepath = info.get("filepath") or d.get("filename", "")
                if filepath and os.path.exists(filepath):
                    self._ytdlp_final_path = filepath

        from video_formats import find_ffmpeg
        ffmpeg_path = find_ffmpeg()
        has_ffmpeg = ffmpeg_path is not None

        if has_ffmpeg:
            quality_map = {
                "best": "bestvideo+bestaudio/best",
                "1080": "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
                "720": "bestvideo[height<=720]+bestaudio/best[height<=720]",
                "480": "bestvideo[height<=480]+bestaudio/best[height<=480]",
                "audio": "bestaudio/best",
            }
        else:
            quality_map = {
                "best": "best",
                "1080": "best",
                "720": "best[height<=720]",
                "480": "best[height<=480]",
                "audio": "bestaudio/best",
            }

        selected_format = self.ytdlp_format_selector or quality_map.get(
            str(self.ytdlp_quality), quality_map["best"]
        )
        has_clip_range = self.ytdlp_clip_start is not None or self.ytdlp_clip_end is not None
        needs_ffmpeg_post = (
            bool(self.ytdlp_audio_format)
            or bool(self.ytdlp_embed_metadata)
            or has_clip_range
        )
        if ("+" in selected_format or needs_ffmpeg_post) and not has_ffmpeg:
            self._fail(
                "FFmpeg is required to merge or convert the selected media formats, "
                "but no usable FFmpeg executable was found. Install FFmpeg or choose "
                "a format that does not require conversion."
            )
            return

        output_template = self.ytdlp_output_template or "%(title)s.%(ext)s"
        save_path = os.path.join(self.save_dir, output_template)
        ydl_opts = {
            "format": selected_format,
            "outtmpl": save_path,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
        }

        # Browser-originated links (YouTube, Facebook, Instagram, Drive, etc.)
        # may need the user's active session. Pass headers AND a temporary
        # Netscape cookiefile so yt-dlp extractors authenticate reliably.
        cookie_header = ""
        if self.extra_headers:
            ydl_opts["http_headers"] = {
                key: value for key, value in self.extra_headers.items()
                if isinstance(key, str) and isinstance(value, str)
                and key.lower() in {"user-agent", "referer", "cookie"}
            }
            cookie_header = next(
                (v for k, v in ydl_opts["http_headers"].items() if k.lower() == "cookie"),
                "",
            )
        
        if has_ffmpeg:
            ydl_opts["ffmpeg_location"] = ffmpeg_path

        postprocessors = []
        if self.ytdlp_audio_format:
            ydl_opts["format"] = "bestaudio/best"
            postprocessors.append({
                "key": "FFmpegExtractAudio",
                "preferredcodec": self.ytdlp_audio_format,
                "preferredquality": "320" if self.ytdlp_audio_format == "mp3" else "0",
            })
        if self.ytdlp_subtitles:
            ydl_opts["writesubtitles"] = True
            ydl_opts["writeautomaticsub"] = True
            ydl_opts["subtitleslangs"] = (
                ["all"] if self.ytdlp_subtitles == "all" else self.ytdlp_subtitles.split(",")
            )
            if has_ffmpeg and not self.ytdlp_audio_format:
                ydl_opts["embedsubtitles"] = True
                postprocessors.append({"key": "FFmpegEmbedSubtitle"})
        if self.ytdlp_embed_metadata and has_ffmpeg:
            ydl_opts["writethumbnail"] = True
            postprocessors.append({"key": "FFmpegMetadata"})
            postprocessors.append({"key": "EmbedThumbnail"})
        if postprocessors:
            ydl_opts["postprocessors"] = postprocessors
        if has_clip_range:
            from yt_dlp.utils import download_range_func
            clip_start = self.ytdlp_clip_start if self.ytdlp_clip_start is not None else 0.0
            clip_end = self.ytdlp_clip_end if self.ytdlp_clip_end is not None else float("inf")
            ydl_opts["download_ranges"] = download_range_func(None, [(clip_start, clip_end)])
            ydl_opts["force_keyframes_at_cuts"] = bool(self.ytdlp_exact_cut)

        # View-only SharePoint/Stream DASH manifests download significantly faster
        # with concurrent fragments and no playlist expansion.
        from sharepoint import is_videomanifest_url, clean_videomanifest_url
        target_ytdlp_url = self.url
        if is_videomanifest_url(target_ytdlp_url):
            target_ytdlp_url = clean_videomanifest_url(target_ytdlp_url)
            ydl_opts["noplaylist"] = True
            ydl_opts["concurrent_fragment_downloads"] = 4

        from authentication.browser_session import temp_netscape_cookiefile
        try:
            with temp_netscape_cookiefile(cookie_header, target_ytdlp_url) as cookie_path:
                if cookie_path:
                    ydl_opts["cookiefile"] = cookie_path
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(target_ytdlp_url, download=True)
                    if info:
                        final_path = None
                    
                        # Strategy 0: Use info_dict filepath (works when file already exists)
                        if info.get('filepath') and os.path.exists(info['filepath']):
                            final_path = info['filepath']
                            logger.info("[TASK-%s] yt-dlp: resolved via info filepath: %s", self.task_id, final_path)
                    
                        # Strategy 0b: Check requested_downloads (yt-dlp stores final paths here)
                        if not final_path:
                            for rd in info.get('requested_downloads', []):
                                fp = rd.get('filepath', '')
                                if fp and os.path.exists(fp):
                                    final_path = fp
                                    logger.info("[TASK-%s] yt-dlp: resolved via requested_downloads: %s", self.task_id, final_path)
                                    break
                    
                        # Strategy 1: Use postprocessor hook result
                        if not final_path and self._ytdlp_final_path and os.path.exists(self._ytdlp_final_path):
                            final_path = self._ytdlp_final_path
                            logger.info("[TASK-%s] yt-dlp: resolved via postprocessor hook: %s", self.task_id, final_path)
                    
                        # Strategy 2: Use prepare_filename
                        if not final_path:
                            final_path = ydl.prepare_filename(info)
                            logger.info("[TASK-%s] yt-dlp: trying prepare_filename: %s", self.task_id, final_path)
                    
                        # Strategy 3: Scan for extension variants
                        if not os.path.exists(final_path):
                            base, _ = os.path.splitext(final_path)
                            for e in ['.mp4', '.mkv', '.webm', '.m4a', '.mp3', '.opus', '.wav', '.ogg']:
                                candidate = base + e
                                if os.path.exists(candidate):
                                    final_path = candidate
                                    logger.info("[TASK-%s] yt-dlp: resolved via extension scan: %s", self.task_id, final_path)
                                    break
                    
                        # Update filename and save_dir to match actual location
                        if final_path and os.path.exists(final_path):
                            self.save_dir = os.path.dirname(final_path)
                            self.filename = os.path.basename(final_path)
                            actual_size = os.path.getsize(final_path)
                            if actual_size > 0:
                                self.total_size = actual_size
                                self.downloaded = actual_size
                            logger.info("[TASK-%s] yt-dlp: FINAL file=%s size=%d", self.task_id, self.filename, self.total_size)
                        else:
                            self.filename = os.path.basename(final_path) if final_path else self.filename
                            logger.warning("[TASK-%s] yt-dlp: could not locate final file! path=%s", self.task_id, final_path)
                        self.signals.filename_resolved.emit(self.task_id, self.filename)
            self._complete()
        except Exception as exc:
            if "stopped by user" in str(exc).lower():
                return
            self._fail(str(exc))

    def _complete(self) -> None:
        fp = self.filepath
        if not os.path.exists(fp):
            # For yt-dlp, the file might be in save_dir with a slightly different name
            if self.engine == 'yt-dlp':
                # Search for any file that was recently modified in save_dir
                import glob as _glob
                candidates = _glob.glob(os.path.join(self.save_dir, '*'))
                candidates = [c for c in candidates if os.path.isfile(c) and not c.endswith('.part')]
                if candidates:
                    # Pick the most recently modified file
                    newest = max(candidates, key=os.path.getmtime)
                    if time.time() - os.path.getmtime(newest) < 120:  # within last 2 min
                        self.filename = os.path.basename(newest)
                        fp = newest
                        self.signals.filename_resolved.emit(self.task_id, self.filename)
            if not os.path.exists(fp):
                self._fail(
                    "Download could not be verified.\n\n"
                    "The file appears to be missing after the download finished.\n"
                    "This can happen if the file was moved or deleted during download."
                )
                return
            
        actual_size = os.path.getsize(fp)
        if actual_size == 0:
            self._fail(
                "Download failed — the file is empty (0 bytes).\n\n"
                "The server may have returned an empty response.\n"
                "Try downloading again or check if the URL is correct."
            )
            return
            
        # For yt-dlp, trust the actual file size (merging changes it)
        if self.engine == 'yt-dlp':
            self.total_size = actual_size
            self.downloaded = actual_size
        elif self.total_size > 0 and actual_size < self.total_size * 0.95:
            self._fail(
                f"Download incomplete — the file appears to be corrupted.\n\n"
                f"Expected size: {self.total_size:,} bytes\n"
                f"Actual size: {actual_size:,} bytes\n"
                f"Try downloading again."
            )
            return

        # P0-E: checksum verification (only when an expected value is known)
        self.integrity_status = "unverified"
        if self.expected_checksum:
            self.set_state(TaskState.VERIFYING)
            algo = normalize_algo(self.checksum_algo or "sha256")
            try:
                expected = normalize_checksum(self.expected_checksum, algo)
                actual_hash = hash_file(fp, algo)
            except (ValueError, OSError) as e:
                self._fail(f"Checksum verification could not be performed: {e}")
                return
            if self._stop_event.is_set():
                return
            if actual_hash == expected:
                self.db.record_integrity(self.task_id, algo, expected, actual_hash, "verified")
                self.integrity_status = "verified"
                logger.info("[TASK-%s] Checksum verified (%s).", self.task_id, algo)
            else:
                self.db.record_integrity(self.task_id, algo, expected, actual_hash, "failed")
                self.integrity_status = "failed"
                self.error_message = (
                    "File verification failed — the downloaded file does not match "
                    "the expected checksum. The file was NOT deleted; you can remove "
                    "it manually or re-download.\n"
                    f"[Technical: {algo} expected {expected}, got {actual_hash}]"
                )
                self.set_state(TaskState.VERIFY_FAILED)
                self.db.update_task_state(self.task_id, TaskState.VERIFY_FAILED.name, self.error_message)
                logger.error("[TASK-%s] Checksum MISMATCH (%s).", self.task_id, algo)
                return
        else:
            self.db.record_integrity(self.task_id, normalize_algo(self.checksum_algo or "sha256"), "", "", "unverified")

        self.set_state(TaskState.COMPLETE)
        self.db.update_task_progress(self.task_id, self.total_size, self.total_size)
        self.db.update_task_completed(self.task_id)  # P1: Set completed_at timestamp
        self.db.add_history(self.task_id, self.filename, self.total_size, self.filepath)
        # H6: Flag if this is a dangerous file extension
        _, ext = os.path.splitext(self.filename)
        if ext.lower() in DANGEROUS_EXTENSIONS:
            logger.warning("[TASK-%s] ⚠ Potentially dangerous file type: %s", self.task_id, ext)
        self.signals.completed.emit(self.task_id)

    # ------------------------------------------------------------------
    # P0-C: disk/DB reconciliation
    # ------------------------------------------------------------------
    def reconcile_disk_state(self) -> None:
        """Reconcile DB progress with on-disk partial files after a restart or crash.
        The filesystem is the canonical source for partial progress."""
        if self.state == TaskState.COMPLETE:
            return
        try:
            fp = self.filepath
        except ValueError:
            return

        if os.path.exists(fp) and self.total_size > 0 and os.path.getsize(fp) == self.total_size:
            self.downloaded = self.total_size
            return

        # Segmented parts take precedence when present (honor saved dynamic splits)
        total = 0
        found = False
        persisted = self._load_persisted_segment_specs()
        if persisted:
            for s in persisted:
                if os.path.exists(s.part_path):
                    found = True
                    size = os.path.getsize(s.part_path)
                    total += min(size, s.expected_size) if s.expected_size > 0 else size
        else:
            segment_count = self._effective_segment_count()
            for i in range(segment_count):
                p = f"{fp}.part{i}"
                if os.path.exists(p):
                    found = True
                    size = os.path.getsize(p)
                    seg_size = (self.total_size // segment_count) if self.total_size > 0 else size
                    expected = seg_size if i < segment_count - 1 and self.total_size > 0 else max(0, self.total_size - seg_size * (segment_count - 1)) if self.total_size > 0 else size
                    total += min(size, expected) if expected > 0 else size
        if not found:
            single = f"{fp}.part"
            if os.path.exists(single):
                size = os.path.getsize(single)
                total = min(size, self.total_size) if self.total_size > 0 else size
        if total > 0:
            self.downloaded = total
            self.db.update_task_progress(self.task_id, total, self.total_size)

    # ------------------------------------------------------------------
    # P0-F: duplicate detection
    # ------------------------------------------------------------------
    def _resolve_duplicate(self) -> str:
        """Decide what to do when the target file already exists.
        Returns 'proceed', 'use_existing', 'download_anyway' or 'cancel'."""
        try:
            final = self.filepath
        except ValueError as e:
            self._fail(str(e))
            return "cancel"

        has_partial = os.path.exists(f"{final}.part") or any(
            os.path.exists(f"{final}.part{i}") for i in range(64)
        )
        if self.downloaded > 0 or has_partial:
            return "proceed"  # resuming an interrupted download keeps its path

        if not os.path.exists(final):
            return "proceed"

        # A different expected byte size is enough evidence that this is a
        # different file. Keep both automatically and avoid interrupting a
        # playlist or a batch with a duplicate prompt.
        try:
            existing_size = os.path.getsize(final)
        except OSError:
            existing_size = -1
        if self.total_size > 0 and existing_size >= 0 and existing_size != self.total_size:
            self._unique_filepath()
            return "rename"

        decision, custom_name = "rename", None
        if self.duplicate_query is not None:
            try:
                result = self.duplicate_query(final, self.total_size, self)
            except Exception:
                logger.exception("[TASK-%s] Duplicate query hook failed; using safe default", self.task_id)
                result = None
            if isinstance(result, tuple) and len(result) == 2 and result[0] in ("use_existing", "download_anyway", "rename", "cancel"):
                decision, custom_name = result[0], result[1]
            elif isinstance(result, str) and result in ("use_existing", "download_anyway", "rename", "cancel"):
                decision = result

        logger.info("[TASK-%s] Duplicate detected for %s → %s", self.task_id, os.path.basename(final), decision)

        if decision == "rename":
            if custom_name:
                new_name = _sanitize_filename(str(custom_name))
                if new_name and new_name != "download":
                    self.filename = new_name
                    self.signals.filename_resolved.emit(self.task_id, new_name)
            self._unique_filepath()
        return decision

    def _complete_existing(self) -> None:
        """P0-F: adopt an existing file instead of re-downloading it."""
        fp = self.filepath
        actual = os.path.getsize(fp)
        if self.total_size > 0 and actual != self.total_size:
            logger.warning("[TASK-%s] Using existing file with a different size (%d vs %d expected).",
                           self.task_id, actual, self.total_size)
        self.total_size = actual
        self.downloaded = actual
        self._complete()

    # ------------------------------------------------------------------
    # Section 12: mirror rotation (verified multi-source from Metalink)
    # ------------------------------------------------------------------
    def _try_next_mirror(self) -> bool:
        """Rotate to the next verified mirror (same resource identity).
        Only rotates while untried mirrors remain. Partial data is preserved:
        range requests resume from existing bytes against the new mirror."""
        with self._refresh_lock:
            if self._mirror_idx + 1 >= len(self.mirrors):
                return False
            self._mirror_idx += 1
            self.url = self.mirrors[self._mirror_idx]
            self._mirror_epoch += 1
            logger.info("[TASK-%s] Rotating to mirror %d/%d (%s).",
                        self.task_id, self._mirror_idx + 1, len(self.mirrors),
                        redact_url(self.url))
            self.set_state(TaskState.DOWNLOADING)
            return True

    # ------------------------------------------------------------------
    # P0-D: signed-URL expiry detection and re-resolution
    # ------------------------------------------------------------------
    def _likely_expired_url(self, exc) -> bool:
        """High-confidence check that an HTTP error is caused by an expired signed URL.
        Not every 403 means expiry — signature parameters or an explicit expiry
        message in the response must be present."""
        if self.engine != "requests":
            return False
        if self._refresh_count >= MAX_URL_REFRESHES:
            return False
        resp = getattr(exc, "response", None)
        if resp is None or getattr(resp, "status_code", 0) not in (401, 403):
            return False
        confident = url_has_signature_params(self.url) or url_has_signature_params(self.original_url)
        if not confident:
            confident = response_indicates_expiry(resp)
        if not confident:
            return False
        resolvable = self.re_resolve_hook is not None or (
            self.original_url and self.original_url != self.url
        )
        return bool(resolvable)

    def _try_refresh_url(self, since_epoch: Optional[int] = None) -> bool:
        """Obtain a fresh transport URL for the same logical resource.
        The new URL must pass the same SSRF/security validation as any other URL."""
        with self._refresh_lock:
            # A concurrent worker may have refreshed after this caller's request
            if since_epoch is not None and self._refresh_epoch > since_epoch:
                return True
            self._refresh_count += 1
            logger.info("[TASK-%s] Signed URL appears expired. Attempting re-resolution (%d/%d).",
                        self.task_id, self._refresh_count, MAX_URL_REFRESHES)
            self.set_state(TaskState.REFRESHING)

            new_url = None
            if self.re_resolve_hook is not None:
                try:
                    new_url = self.re_resolve_hook(self)
                except Exception as e:
                    logger.warning("[TASK-%s] Re-resolution hook failed: %s",
                                   self.task_id, redact_text_urls(str(e)))
            elif self.original_url and self.original_url != self.url:
                try:
                    from link_resolver import LinkResolver
                    res = LinkResolver().resolve(self.original_url)
                    if res and res.direct_url:
                        new_url = res.direct_url
                except Exception as e:
                    logger.warning("[TASK-%s] Re-resolution failed: %s",
                                   self.task_id, redact_text_urls(str(e)))

            if not new_url or new_url == self.url or not _validate_url(new_url):
                self.db.record_resolver_event(self.task_id, "refresh", 0, "no_valid_url")
                logger.info("[TASK-%s] Re-resolution failed.", self.task_id)
                return False

            self.url = new_url
            self._refresh_epoch += 1
            self._last_refresh_ts = time.monotonic()
            self.db.update_resolved_url(self.task_id, new_url)
            self.db.record_resolver_event(self.task_id, "refresh", 1, "")
            logger.info("[TASK-%s] Re-resolution succeeded (%s). Resuming with a fresh link.",
                        self.task_id, redact_url(new_url))
            self.set_state(TaskState.DOWNLOADING)
            return True

    def _fail(self, message: str) -> None:
        if self._stop_event.is_set():
            return
        self.error_message = message
        self.set_state(TaskState.ERROR)
        self.db.update_task_state(self.task_id, TaskState.ERROR.name, message)
        self.signals.error.emit(self.task_id, message)
        logger.error("[TASK-%s] Error: %s", self.task_id, redact_text_urls(message))

    def _fail_http(self, status: int, technical_msg: str) -> None:
        """Fail with a user-friendly HTTP error message."""
        self._fail(_friendly_error(status, technical_msg))

    @staticmethod
    def _guess_filename(url: str) -> str:
        path = urlsplit(url).path
        name = unquote(path.rsplit("/", 1)[-1]) if "/" in path else ""
        return _sanitize_filename(name)  # C3: full sanitization

    @staticmethod
    def _parse_cd(header: str) -> Optional[str]:
        if not header:
            return None
        raw_name = None
        for part in header.split(";"):
            part = part.strip()
            if part.lower().startswith("filename*="):
                raw = part.split("=", 1)[1]
                name = raw.split("''", 1)[1] if "''" in raw else raw
                raw_name = unquote(name.strip().strip('"'))
                break
            if part.lower().startswith("filename="):
                raw_name = unquote(part.split("=", 1)[1].strip().strip('"'))
                break
        if raw_name:
            return _sanitize_filename(raw_name)  # C3: full sanitization
        return None





class DownloadManager:
    _instance: Optional["DownloadManager"] = None

    def __new__(cls, *args, **kwargs) -> "DownloadManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self, save_dir: str = ".") -> None:
        if hasattr(self, "_initialized"):
            return
        self._initialized = True
        self.db = DatabaseManager()
        self.save_dir = self.db.get_setting("save_dir", save_dir)
        self.tasks: Dict[str, DownloadTask] = {}
        self._tasks_lock = threading.RLock()  # C4: thread-safe tasks dict
        self.signals = ManagerSignals()
        self._download_signals = DownloadSignals()
        self._counter = 0
        self._parallel = self.db.get_setting("parallel", True)
        self._max_parallel = 3
        self.max_parallel = self.db.get_setting("max_parallel", 3)
        self._max_parallel_per_host = 3
        saved_profile = self.db.get_setting("performance_mode", "custom")
        default_host_limit = 6 if saved_profile == "maximum" else 3
        self.max_parallel_per_host = self.db.get_setting(
            "max_parallel_per_host", default_host_limit
        )
        self._num_segments = DEFAULT_SEGMENTS
        self.num_segments = self.db.get_setting("num_segments", DEFAULT_SEGMENTS)
        self.segmented_enabled = bool(self.db.get_setting("segmented_enabled", True))
        self.max_retries = self.db.get_setting("max_retries", MAX_RETRIES)
        self.connect_timeout = self.db.get_setting("connect_timeout_seconds", STREAM_TIMEOUT[0])
        self.read_timeout = self.db.get_setting("read_timeout_seconds", STREAM_TIMEOUT[1])
        self._global_speed_limit = self.db.get_setting("global_speed_kb", 0) * 1024
        self._speed_mode = "auto" if self.db.get_setting("auto_divide", True) else "manual"
        self._bandwidth_limiter = BandwidthLimiter(self._global_speed_limit)
        self._aria2_speed_budget_bps = self._global_speed_limit
        self._aria2_apply_lock = threading.Lock()
        self._aria2_apply_running = False
        self._queue_thread: Optional[threading.Thread] = None
        self._queue_stop = threading.Event()
        self._queue_wakeup = threading.Event()
        self._queue_paused = False
        self._resume_requested = set()
        self._schedule_enabled = False
        self._schedule_active = True
        # P0-F: GUI-installable hook: (filepath, size, task) -> (decision, custom_name)
        self.on_duplicate: Optional[Callable] = None
        self.on_space_check: Optional[Callable] = None

        self._load_tasks_from_db()

    def _load_tasks_from_db(self) -> None:
        for t_data in self.db.get_all_tasks():
            state = t_data.get('state', 'IDLE')
            # Now we load ALL tasks including COMPLETE and ERROR to show history
            task_id = str(t_data['id']).zfill(4)
            try:
                self._counter = max(self._counter, int(task_id))
            except ValueError:
                pass

            meta = {}
            if t_data.get('metadata_json'):
                try:
                    meta = json.loads(t_data['metadata_json'])
                except (ValueError, TypeError):
                    meta = {}

            # P0-D: tasks.url is the resource identity; resolved_url is the transport URL
            transport_url = t_data.get('resolved_url') or t_data['url']
            task = DownloadTask(
                task_id=task_id, url=transport_url, save_dir=t_data['save_dir'],
                filename=t_data['filename'], total_size=t_data['total_size'],
                signals=self._download_signals, engine=t_data['engine'],
                num_segments=self._num_segments,
                segmented_enabled=self.segmented_enabled,
                max_retries=self.max_retries,
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
                original_url=t_data['url'],
                expected_checksum=meta.get('expected_checksum') or None,
                checksum_algo=meta.get('checksum_algo') or 'sha256',
                mirrors=meta.get('mirrors') or None,
                ytdlp_output_template=meta.get('ytdlp_output_template'),
                ytdlp_format_selector=meta.get('ytdlp_format_selector'),
                ytdlp_audio_format=meta.get('ytdlp_audio_format', ''),
                ytdlp_subtitles=meta.get('ytdlp_subtitles', ''),
                ytdlp_embed_metadata=bool(meta.get('ytdlp_embed_metadata', False)),
                ytdlp_clip_start=meta.get('ytdlp_clip_start'),
                ytdlp_clip_end=meta.get('ytdlp_clip_end'),
                ytdlp_exact_cut=bool(meta.get('ytdlp_exact_cut', True)),
                deferred=meta.get('deferred', False),
                allow_insufficient_space=meta.get('allow_insufficient_space', False),
                cookie_scope_host=meta.get('cookie_scope_host', ''),
                headers=self._restored_task_headers(t_data, meta),
                space_query=self._ask_space_check,
                bandwidth_limiter=self._bandwidth_limiter,
                aria2_speed_limit_provider=lambda: self._aria2_speed_budget_bps,
                duplicate_query=self._ask_duplicate,
            )
            task.downloaded = t_data['downloaded']
            task.created_at = t_data.get('created_at') or task.created_at
            try:
                task.priority = max(0, min(2, int(meta.get("priority", 0))))
            except (TypeError, ValueError, OverflowError):
                task.priority = 0
            task.state = TaskState[state] if hasattr(TaskState, state) else TaskState.STOPPED
            if task.state in (TaskState.DOWNLOADING, TaskState.PREPARING, TaskState.EXTRACTING,
                              TaskState.RESOLVING, TaskState.PAUSED, TaskState.RETRYING,
                              TaskState.VERIFYING, TaskState.REFRESHING):
                task.state = TaskState.STOPPED  # Running/paused tasks must be explicitly resumed after restart.
            if task.deferred and task.state != TaskState.COMPLETE:
                task.state = TaskState.IDLE
            # P0-C: reconcile DB progress with what is actually on disk
            task.reconcile_disk_state()
            self.tasks[task_id] = task
            self.signals.task_added.emit(task_id)

    @staticmethod
    def _restored_task_headers(task_data: dict, metadata: dict) -> Optional[dict]:
        """Rehydrate only an encrypted, user-authorized SharePoint session."""
        from sharepoint import _is_sharepoint_host
        host = str(metadata.get("cookie_scope_host") or "").lower().strip(".")
        if not _is_sharepoint_host(host):
            return None
        try:
            from authentication import SessionStore
            session = SessionStore().get(host)
        except Exception:
            logger.debug("Could not load saved SharePoint session", exc_info=True)
            return None
        if session is None:
            return None
        headers = {"Cookie": session.cookie_header()}
        source_url = str(task_data.get("url") or "")
        if source_url:
            headers["Referer"] = source_url
        if session.user_agent:
            headers["User-Agent"] = session.user_agent
        return headers

    def _ask_duplicate(self, filepath: str, size: int, task: "DownloadTask") -> Tuple[str, Optional[str]]:
        """Default duplicate policy: collision-safe rename, never overwrite."""
        if self.on_duplicate is not None:
            try:
                result = self.on_duplicate(filepath, size, task)
            except Exception:
                logger.exception("Duplicate query hook failed; using safe default")
                result = None
            if isinstance(result, tuple) and len(result) == 2 and result[0] in ("use_existing", "download_anyway", "rename", "cancel"):
                return result
            if isinstance(result, str) and result in ("use_existing", "download_anyway", "rename", "cancel"):
                return result, None
        return "rename", None

    def _ask_space_check(self, filename: str, size: int, save_dir: str) -> Optional[dict]:
        """Ask the GUI to resolve a disk-space shortage, if it is available."""
        if self.on_space_check is None:
            return None
        try:
            return self.on_space_check(filename, size, save_dir)
        except Exception:
            logger.exception("Disk-space query hook failed")
            return {"action": "cancel", "save_dir": save_dir,
                    "allow_insufficient": False}

    def set_task_checksum(self, task_id: str, expected: Optional[str], algo: str = "sha256") -> bool:
        """P0-E: attach (or clear, when expected is empty) a checksum to a task."""
        task = self.tasks.get(task_id)
        if not task:
            return False
        if not expected:
            task.expected_checksum = None
            task.checksum_algo = normalize_algo(algo)
            self.db.update_task_metadata(task_id, {"expected_checksum": None, "checksum_algo": task.checksum_algo})
            return True
        try:
            algo_key = normalize_algo(algo)
            expected_norm = normalize_checksum(expected, algo_key)
        except ValueError:
            return False
        task.expected_checksum = expected_norm
        task.checksum_algo = algo_key
        self.db.update_task_metadata(task_id, {"expected_checksum": expected_norm, "checksum_algo": algo_key})
        return True

    @property
    def download_signals(self) -> DownloadSignals:
        return self._download_signals

    @property
    def parallel(self) -> bool:
        return self._parallel

    @parallel.setter
    def parallel(self, value: bool) -> None:
        self._parallel = value

    @property
    def max_parallel(self) -> int:
        return self._max_parallel

    @max_parallel.setter
    def max_parallel(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = 3
        self._max_parallel = max(1, min(value, 16))
        if hasattr(self, "_queue_wakeup"):
            self._queue_wakeup.set()

    @property
    def max_parallel_per_host(self) -> int:
        return self._max_parallel_per_host

    @max_parallel_per_host.setter
    def max_parallel_per_host(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = 3
        self._max_parallel_per_host = max(1, min(value, 16))
        if hasattr(self, "_queue_wakeup"):
            self._queue_wakeup.set()

    @staticmethod
    def _task_origin_host(task: DownloadTask) -> Optional[str]:
        """Return the source host used to apply per-site queue limits.

        Prefer the user supplied URL over a resolved CDN URL so media files
        from the same source share one fair concurrency budget. Non-HTTP jobs
        such as magnets have no host and remain governed by the global limit.
        """
        source_url = getattr(task, "original_url", None) or getattr(task, "url", "")
        try:
            host = urlsplit(str(source_url)).hostname
        except (TypeError, ValueError):
            return None
        if not host:
            return None
        try:
            return host.encode("idna").decode("ascii").casefold()
        except UnicodeError:
            return host.casefold()

    @property
    def num_segments(self) -> int:
        return self._num_segments

    @num_segments.setter
    def num_segments(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = DEFAULT_SEGMENTS
        self._num_segments = max(1, min(value, 16))

    @property
    def max_retries(self) -> int:
        return self._max_retries

    @max_retries.setter
    def max_retries(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = MAX_RETRIES
        self._max_retries = max(0, min(value, 10))

    @property
    def connect_timeout(self) -> int:
        return self._connect_timeout

    @connect_timeout.setter
    def connect_timeout(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = STREAM_TIMEOUT[0]
        self._connect_timeout = max(2, min(value, 120))

    @property
    def read_timeout(self) -> int:
        return self._read_timeout

    @read_timeout.setter
    def read_timeout(self, value: int) -> None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = STREAM_TIMEOUT[1]
        self._read_timeout = max(5, min(value, 300))

    @property
    def global_speed_limit(self) -> int:
        return self._global_speed_limit

    @property
    def speed_mode(self) -> str:
        return self._speed_mode

    def set_global_speed_limit(self, limit_bps: int, mode: str = 'auto'):
        """Set aggregate speed limit in bytes/sec. 0 = unlimited."""
        try:
            self._global_speed_limit = max(0, int(limit_bps))
        except (TypeError, ValueError):
            self._global_speed_limit = 0
        # Keep accepting the legacy mode argument for scheduler/settings data.
        self._speed_mode = mode if mode in ('auto', 'manual') else 'auto'
        self.distribute_speed_limits()

    def set_task_speed_limit(self, task_id: str, limit_bps: int):
        """Set speed limit for a specific task."""
        task = self.tasks.get(task_id)
        if task:
            task.speed_limit = max(0, limit_bps)
            if task.engine == "aria2" and task._aria2_gid:
                try:
                    from aria2_engine import Aria2Engine
                    instance = Aria2Engine._instance
                    if instance is not None and instance._initialized:
                        options = {"max-download-limit": str(task.speed_limit)}
                        threading.Thread(
                            target=instance.change_option,
                            args=(task._aria2_gid, options), daemon=True,
                            name=f"aria2-task-limit-{task_id}",
                        ).start()
                except Exception:
                    logger.debug("Could not update aria2 task limit %s", task_id, exc_info=True)

    def distribute_speed_limits(self):
        """Apply one global cap across requests/yt-dlp and the aria2 daemon."""
        active_states = {
            TaskState.DOWNLOADING, TaskState.RESOLVING, TaskState.PREPARING,
            TaskState.RETRYING, TaskState.REFRESHING, TaskState.EXTRACTING,
        }
        with self._tasks_lock:
            active = [task for task in self.tasks.values() if task.state in active_states]

        limit = max(0, int(self._global_speed_limit))
        if limit <= 0:
            request_budget = aria2_budget = 0
        else:
            request_count = sum(1 for task in active if task.engine != 'aria2')
            aria2_count = sum(1 for task in active if task.engine == 'aria2')
            count = request_count + aria2_count
            if count == 0:
                request_budget = aria2_budget = limit
            else:
                request_budget = (limit * request_count // count) if request_count else 0
                aria2_budget = limit - request_budget if aria2_count else limit

        self._bandwidth_limiter.set_limit(request_budget)
        self._aria2_speed_budget_bps = aria2_budget
        try:
            from aria2_engine import Aria2Engine
            instance = Aria2Engine._instance
            if instance is not None and instance._initialized:
                with self._aria2_apply_lock:
                    if not self._aria2_apply_running:
                        self._aria2_apply_running = True
                        threading.Thread(
                            target=self._apply_aria2_speed_budget,
                            args=(instance,), daemon=True,
                            name="aria2-bandwidth-update",
                        ).start()
        except Exception:
            logger.debug("Could not apply aggregate cap to aria2 yet", exc_info=True)

    def _apply_aria2_speed_budget(self, engine) -> None:
        """Keep RPC latency off the GUI thread and coalesce rapid updates."""
        try:
            while True:
                target = self._aria2_speed_budget_bps
                if not engine.set_global_download_limit(target):
                    return
                if target == self._aria2_speed_budget_bps:
                    return
        except Exception:
            logger.debug("Could not apply aria2 bandwidth budget", exc_info=True)
        finally:
            with self._aria2_apply_lock:
                self._aria2_apply_running = False

    def add_task(
        self,
        url: str,
        filename: Optional[str] = None,
        total_size: int = 0,
        extra_headers: Optional[dict] = None,
        engine: str = "requests",
        ytdlp_quality: str = "best",
        save_dir: Optional[str] = None,
        original_url: Optional[str] = None,
        expected_checksum: Optional[str] = None,
        checksum_algo: str = "sha256",
        mirrors: Optional[List[str]] = None,
        ytdlp_output_template: Optional[str] = None,
        ytdlp_format_selector: Optional[str] = None,
        deferred: bool = False,
        allow_insufficient_space: bool = False,
        cookie_scope_host: str = "",
        ytdlp_audio_format: str = "",
        ytdlp_subtitles: str = "",
        ytdlp_embed_metadata: bool = False,
        ytdlp_clip_start: Optional[float] = None,
        ytdlp_clip_end: Optional[float] = None,
        ytdlp_exact_cut: bool = True,
    ) -> str:
        with self._tasks_lock:  # P0: Thread-safe counter
            self._counter += 1
            task_id = f"{self._counter:04d}"
        task = DownloadTask(
            task_id=task_id, url=url, save_dir=save_dir or self.save_dir,
            filename=filename, total_size=total_size,
            signals=self._download_signals, headers=extra_headers,
            engine=engine, num_segments=self._num_segments,
            segmented_enabled=self.segmented_enabled,
            max_retries=self.max_retries,
            connect_timeout=self.connect_timeout,
            read_timeout=self.read_timeout,
            bandwidth_limiter=self._bandwidth_limiter,
            aria2_speed_limit_provider=lambda: self._aria2_speed_budget_bps,
            ytdlp_quality=ytdlp_quality,
            ytdlp_output_template=ytdlp_output_template,
            ytdlp_format_selector=ytdlp_format_selector,
            deferred=deferred,
            allow_insufficient_space=allow_insufficient_space,
            cookie_scope_host=cookie_scope_host,
            space_query=self._ask_space_check,
            original_url=original_url,
            expected_checksum=expected_checksum,
            checksum_algo=checksum_algo,
            duplicate_query=self._ask_duplicate,
            mirrors=mirrors,
            ytdlp_audio_format=ytdlp_audio_format,
            ytdlp_subtitles=ytdlp_subtitles,
            ytdlp_embed_metadata=ytdlp_embed_metadata,
            ytdlp_clip_start=ytdlp_clip_start,
            ytdlp_clip_end=ytdlp_clip_end,
            ytdlp_exact_cut=ytdlp_exact_cut,
        )
        with self._tasks_lock:  # C4
            self.tasks[task_id] = task
        metadata = {}
        if expected_checksum:
            metadata = {"expected_checksum": expected_checksum, "checksum_algo": checksum_algo}
        if mirrors:
            metadata["mirrors"] = list(mirrors)
        if task.ytdlp_output_template:
            metadata["ytdlp_output_template"] = task.ytdlp_output_template
        if task.ytdlp_format_selector:
            metadata["ytdlp_format_selector"] = task.ytdlp_format_selector
        if task.ytdlp_audio_format:
            metadata["ytdlp_audio_format"] = task.ytdlp_audio_format
        if task.ytdlp_subtitles:
            metadata["ytdlp_subtitles"] = task.ytdlp_subtitles
        if task.ytdlp_embed_metadata:
            metadata["ytdlp_embed_metadata"] = True
        if task.ytdlp_clip_start is not None:
            metadata["ytdlp_clip_start"] = task.ytdlp_clip_start
        if task.ytdlp_clip_end is not None:
            metadata["ytdlp_clip_end"] = task.ytdlp_clip_end
        if task.ytdlp_clip_start is not None or task.ytdlp_clip_end is not None:
            metadata["ytdlp_exact_cut"] = task.ytdlp_exact_cut
        if task.deferred:
            metadata["deferred"] = True
        if task.allow_insufficient_space:
            metadata["allow_insufficient_space"] = True
        if task.cookie_scope_host:
            metadata["cookie_scope_host"] = task.cookie_scope_host
        self.db.insert_task({
            'id': task_id, 'url': original_url or url, 'resolved_url': url,
            'filename': filename, 'save_dir': save_dir or self.save_dir,  # C10: use actual save_dir
            'total_size': total_size, 'engine': engine,
            'metadata': metadata,
        })
        self.signals.task_added.emit(task_id)
        logger.info("[MGR] Added task %s [%s] → %s", task_id, engine, redact_url(url))
        return task_id

    def start_task(self, task_id: str) -> None:
        task = self.tasks.get(task_id)
        if not task:
            return
        if task.deferred:
            return
        if task.state in (TaskState.IDLE, TaskState.ERROR, TaskState.STOPPED,
                          TaskState.VERIFY_FAILED):
            task.set_state(TaskState.QUEUED)
        if task.state == TaskState.QUEUED:
            self.start_all()

    def set_task_priority(self, task_id: str, priority: int) -> bool:
        """Set a persistent queue priority: 0 normal, 1 high, or 2 urgent."""
        try:
            normalized = max(0, min(2, int(priority)))
        except (TypeError, ValueError, OverflowError):
            return False
        with self._tasks_lock:
            task = self.tasks.get(task_id)
            if task is None:
                return False
            task.priority = normalized
        self.db.update_task_metadata(task_id, {"priority": normalized})
        self._queue_wakeup.set()
        return True

    def set_schedule_gate(self, enabled: bool, active: bool) -> None:
        """Hold queued and resumed tasks outside the configured schedule window."""
        with self._tasks_lock:
            was_allowed = not self._schedule_enabled or self._schedule_active
            changed = (self._schedule_enabled != bool(enabled) or
                       self._schedule_active != bool(active))
            self._schedule_enabled = bool(enabled)
            self._schedule_active = bool(active)
            is_allowed = not self._schedule_enabled or self._schedule_active
        if changed:
            self._queue_wakeup.set()
        if changed and is_allowed and not was_allowed:
            self.start_all()

    def pause_task(self, task_id: str) -> None:
        task = self.tasks.get(task_id)
        if task:
            task.pause()

    def resume_task(self, task_id: str) -> None:
        task = self.tasks.get(task_id)
        if not task:
            return
        if task.state == TaskState.PAUSED:
            with self._tasks_lock:
                self._resume_requested.add(task_id)
            self.start_all()
        elif task.state in (TaskState.ERROR, TaskState.STOPPED, TaskState.VERIFY_FAILED,
                            TaskState.IDLE):
            self.start_task(task_id)

    def stop_task(self, task_id: str) -> None:
        task = self.tasks.get(task_id)
        if task:
            task.stop()

    def remove_task(self, task_id: str) -> None:
        with self._tasks_lock:  # C4
            self._resume_requested.discard(task_id)
            task = self.tasks.get(task_id)
            if task:
                task.stop()
                del self.tasks[task_id]
        if task:
            self.db.delete_task(task_id)

    def start_all(self, resume_paused_queue: bool = False) -> None:
        with self._tasks_lock:
            if resume_paused_queue:
                self._queue_paused = False
        self._queue_stop.clear()
        self._queue_wakeup.set()
        with self._tasks_lock:
            if self._queue_paused or (self._schedule_enabled and not self._schedule_active):
                return
        if self._queue_thread and self._queue_thread.is_alive():
            return

        def run_queue() -> None:
            queue_was_busy = False
            while not self._queue_stop.is_set():
                self._queue_wakeup.wait(timeout=1.0)
                self._queue_wakeup.clear()
                if self._queue_stop.is_set():
                    break

                self.distribute_speed_limits()

                with self._tasks_lock:
                    # PAUSED tasks do not consume a concurrent slot
                    active_tasks = [t for t in self.tasks.values() if t.state in (
                        TaskState.DOWNLOADING, TaskState.RESOLVING, TaskState.EXTRACTING,
                        TaskState.PREPARING, TaskState.RETRYING, TaskState.VERIFYING,
                        TaskState.REFRESHING,
                    )]
                    
                    # Only auto-start QUEUED tasks. STOPPED and ERROR require manual intervention or explicit queueing.
                    pending_tasks = [t for t in self.tasks.values()
                                     if t.state == TaskState.QUEUED and not t.deferred]
                    pending_resumes = [self.tasks[tid] for tid in list(self._resume_requested)
                                       if tid in self.tasks and
                                       self.tasks[tid].state == TaskState.PAUSED]
                    
                    # Priority sort (High priority = higher number)
                    pending_tasks.sort(
                        key=lambda t: (-getattr(t, "priority", 0), str(t.task_id))
                    )
                
                max_concurrent = self._max_parallel if self._parallel else 1
                active_by_host: Dict[str, int] = {}
                for active_task in active_tasks:
                    host = self._task_origin_host(active_task)
                    if host:
                        active_by_host[host] = active_by_host.get(host, 0) + 1
                
                # Start new tasks if we are below the limit
                while len(active_tasks) < max_concurrent and (pending_tasks or pending_resumes):
                    if self._queue_stop.is_set():
                        break
                    with self._tasks_lock:
                        if self._queue_paused or (self._schedule_enabled and not self._schedule_active):
                            break

                    # Requested resumes retain precedence. Within each queue,
                    # skip tasks blocked by a site's cap or an unmet dependency
                    # so they do not prevent unrelated hosts from progressing.
                    next_task = None
                    is_resume = False
                    for candidates, candidate_is_resume in (
                        (pending_resumes, True), (pending_tasks, False),
                    ):
                        for index, candidate in enumerate(candidates):
                            host = self._task_origin_host(candidate)
                            if (host and active_by_host.get(host, 0)
                                    >= self._max_parallel_per_host):
                                continue
                            dep_id = getattr(candidate, "depends_on", None)
                            dep_task = self.tasks.get(dep_id) if dep_id else None
                            if dep_task is not None and dep_task.state != TaskState.COMPLETE:
                                continue
                            next_task = candidates.pop(index)
                            is_resume = candidate_is_resume
                            break
                        if next_task is not None:
                            break
                    if next_task is None:
                        break

                    if is_resume:
                        with self._tasks_lock:
                            self._resume_requested.discard(next_task.task_id)
                        next_task.resume()
                    else:
                        next_task.start()

                    self.distribute_speed_limits()
                    
                    if next_task.state in (
                        TaskState.DOWNLOADING, TaskState.RESOLVING,
                        TaskState.EXTRACTING, TaskState.PREPARING,
                        TaskState.RETRYING, TaskState.VERIFYING,
                        TaskState.REFRESHING,
                    ):
                        active_tasks.append(next_task)
                        host = self._task_origin_host(next_task)
                        if host:
                            active_by_host[host] = active_by_host.get(host, 0) + 1

                with self._tasks_lock:
                    has_active = any(t.state in (
                        TaskState.DOWNLOADING, TaskState.RESOLVING, TaskState.EXTRACTING,
                        TaskState.PREPARING, TaskState.RETRYING, TaskState.VERIFYING,
                        TaskState.REFRESHING,
                    ) for t in self.tasks.values())
                    has_queued = any(t.state == TaskState.QUEUED and not t.deferred
                                     for t in self.tasks.values())
                    has_requested_resume = any(
                        tid in self.tasks and self.tasks[tid].state == TaskState.PAUSED
                        for tid in self._resume_requested
                    )
                has_work = has_active or has_queued or has_requested_resume
                if has_work:
                    queue_was_busy = True
                elif queue_was_busy:
                    self.signals.queue_finished.emit()
                    queue_was_busy = False
            self.signals.queue_finished.emit()

        self._queue_thread = threading.Thread(target=run_queue, daemon=True)
        self._queue_thread.start()


    def pause_all(self) -> None:
        with self._tasks_lock:
            self._queue_paused = True
            tasks = list(self.tasks.values())
        for t in tasks:
            if t.state in (TaskState.DOWNLOADING, TaskState.PREPARING, TaskState.EXTRACTING,
                           TaskState.RESOLVING, TaskState.RETRYING,
                           TaskState.VERIFYING, TaskState.REFRESHING):
                t.pause()
                if t.state == TaskState.STOPPED:
                    t.set_state(TaskState.QUEUED)

    def resume_all(self) -> None:
        with self._tasks_lock:
            paused_ids = [task_id for task_id, task in self.tasks.items()
                          if task.state == TaskState.PAUSED]
        for task_id in paused_ids:
            self.resume_task(task_id)

    def stop_all(self, wait: bool = False, timeout: float = 3.0) -> None:
        self._queue_stop.set()
        self._queue_wakeup.set()
        for t in self.tasks.values():
            if t.state in (TaskState.DOWNLOADING, TaskState.PAUSED, TaskState.QUEUED, TaskState.EXTRACTING,
                           TaskState.RESOLVING, TaskState.PREPARING, TaskState.RETRYING,
                           TaskState.VERIFYING, TaskState.REFRESHING):
                t.stop()
                
        if wait:
            start_time = time.monotonic()
            while time.monotonic() - start_time < timeout:
                if self.get_active_count() == 0:
                    break
                time.sleep(0.1)

    def get_active_count(self) -> int:
        return sum(1 for t in self.tasks.values() if t.state in (TaskState.DOWNLOADING, TaskState.EXTRACTING, TaskState.RESOLVING, TaskState.PREPARING, TaskState.RETRYING, TaskState.VERIFYING, TaskState.REFRESHING))

    def get_total_speed(self) -> float:
        return sum(t.speed for t in self.tasks.values() if t.state == TaskState.DOWNLOADING)

    def get_overall_progress(self) -> tuple[int, int]:
        total = sum(t.total_size for t in self.tasks.values())
        downloaded = sum(t.downloaded for t in self.tasks.values())
        return downloaded, total
