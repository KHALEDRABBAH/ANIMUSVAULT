"""DownloadManager — persistent queue, scheduler hooks, and aggregate throttling."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from engine.database import DatabaseManager
from engine.integrity import normalize_algo, normalize_checksum, redact_url
from engine.signals import DownloadSignals, ManagerSignals
from engine.transfer_core import BandwidthLimiter, TaskState

logger = logging.getLogger(__name__)

# Resolved lazily to avoid circular imports while keeping downloader.py canonical.
DEFAULT_SEGMENTS = 8
MAX_RETRIES = 3
STREAM_TIMEOUT = (10, 30)


def _get_download_task_cls():
    from engine.downloader import DownloadTask
    return DownloadTask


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
        self.tasks: Dict[str, object] = {}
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
            task = _get_download_task_cls()(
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
                ytdlp_sponsorblock=bool(meta.get('ytdlp_sponsorblock', False)),
                ytdlp_whisper_srt=bool(meta.get('ytdlp_whisper_srt', False)),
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
        from engine.sharepoint import _is_sharepoint_host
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
    def _task_origin_host(task: object) -> Optional[str]:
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
                    from engine.aria2_engine import Aria2Engine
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
            from engine.aria2_engine import Aria2Engine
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
        ytdlp_sponsorblock: bool = False,
        ytdlp_whisper_srt: bool = False,
    ) -> str:
        with self._tasks_lock:  # P0: Thread-safe counter
            self._counter += 1
            task_id = f"{self._counter:04d}"
        task = _get_download_task_cls()(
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
            ytdlp_sponsorblock=ytdlp_sponsorblock,
            ytdlp_whisper_srt=ytdlp_whisper_srt,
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
        if task.ytdlp_sponsorblock:
            metadata["ytdlp_sponsorblock"] = True
        if task.ytdlp_whisper_srt:
            metadata["ytdlp_whisper_srt"] = True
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
        with self._tasks_lock:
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
        with self._tasks_lock:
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
                if hasattr(task, "close_session"):
                    task.close_session()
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
        with self._tasks_lock:
            tasks = list(self.tasks.values())
        for t in tasks:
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
        with self._tasks_lock:
            tasks = list(self.tasks.values())
        return sum(1 for t in tasks if t.state in (TaskState.DOWNLOADING, TaskState.EXTRACTING, TaskState.RESOLVING, TaskState.PREPARING, TaskState.RETRYING, TaskState.VERIFYING, TaskState.REFRESHING))

    def get_total_speed(self) -> float:
        with self._tasks_lock:
            tasks = list(self.tasks.values())
        return sum(t.speed for t in tasks if t.state == TaskState.DOWNLOADING)

    def plan_download(self, url: str, *, probe: bool = False) -> dict:
        """Compute an explainable acquisition plan using IntelligentAcquisitionRouter."""
        from engine.router import IntelligentAcquisitionRouter
        return IntelligentAcquisitionRouter().plan(url, probe=probe).to_dict()

    def get_overall_progress(self) -> tuple[int, int]:
        with self._tasks_lock:
            tasks = list(self.tasks.values())
        total = sum(t.total_size for t in tasks)
        downloaded = sum(t.downloaded for t in tasks)
        return downloaded, total


__all__ = ["DownloadManager"]
