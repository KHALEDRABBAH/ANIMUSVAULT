import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional

from engine.paths import resolve_app_data_dir

logger = logging.getLogger(__name__)

_LEGACY_DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nexload.db")


def _compute_default_db_path() -> str:
    data_dir = resolve_app_data_dir()
    return os.path.join(data_dir, "nexload.db")


def migrate_legacy_db(legacy_path: str, target_path: str) -> bool:
    """Copy a legacy DB (next to source code) into app-data once without deleting it."""
    if not legacy_path or not target_path:
        return False
    if os.path.abspath(legacy_path) == os.path.abspath(target_path):
        return False
    if os.path.exists(target_path) or not os.path.isfile(legacy_path):
        return False
    try:
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        shutil.copy2(legacy_path, target_path)
        for suffix in ("-wal", "-shm"):
            side = legacy_path + suffix
            if os.path.isfile(side):
                shutil.copy2(side, target_path + suffix)
        logger.info("Migrated legacy database from %s to %s", legacy_path, target_path)
        return True
    except OSError as exc:
        logger.warning("Could not migrate legacy database: %s", exc)
        return False


_APP_DATA_DB_PATH = _compute_default_db_path()
_DEFAULT_DB_PATH = _APP_DATA_DB_PATH


class DatabaseManager:
    _instance: Optional["DatabaseManager"] = None
    _lock = threading.RLock()  # H7: RLock for reentrant safety

    def __new__(cls, db_path: Optional[str] = None) -> "DatabaseManager":
        with cls._lock:
            if cls._instance is None:
                if db_path is None:
                    db_path = _DEFAULT_DB_PATH
                    if os.path.abspath(db_path) == os.path.abspath(_APP_DATA_DB_PATH):
                        migrate_legacy_db(_LEGACY_DB_PATH, db_path)
                        if not os.path.exists(db_path) and os.path.isfile(_LEGACY_DB_PATH):
                            db_path = _LEGACY_DB_PATH
                os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
                cls._instance = super().__new__(cls)
                cls._instance.db_path = db_path
                # H7: Single persistent connection with WAL mode
                cls._instance._conn = sqlite3.connect(
                    db_path, check_same_thread=False, timeout=10
                )
                cls._instance._conn.execute("PRAGMA journal_mode=WAL")
                cls._instance._conn.execute("PRAGMA foreign_keys=ON")
                cls._instance._conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
                # Safety check
                try:
                    result = cls._instance._conn.execute("PRAGMA integrity_check").fetchone()
                    if result and result[0] != 'ok':
                        logger.warning("Database integrity issue detected: %s", result[0])
                except Exception:
                    pass
                cls._instance._init_db()
                cls._instance._migrate()
            return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Close and forget the singleton (used by the test suite for isolation)."""
        with cls._lock:
            if cls._instance is not None:
                try:
                    cls._instance._conn.close()
                except sqlite3.Error:
                    pass
                cls._instance = None

    def _init_db(self) -> None:
        cursor = self._conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                url TEXT,
                resolved_url TEXT,
                filename TEXT,
                save_dir TEXT,
                total_size INTEGER,
                downloaded INTEGER,
                state TEXT,
                engine TEXT,
                segments_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                error_msg TEXT,
                metadata_json TEXT
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS segments (
                id TEXT PRIMARY KEY,
                task_id TEXT,
                idx INTEGER,
                start_byte INTEGER,
                end_byte INTEGER,
                downloaded INTEGER,
                temp_path TEXT,
                FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT,
                filename TEXT,
                size INTEGER,
                completed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                filepath TEXT
            )
        ''')
        # P1: Add indexes for common queries
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_history_task_id ON history(task_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at)')
        self._conn.commit()

    def _migrate(self) -> None:
        """Versioned schema migrations via PRAGMA user_version (P0-C)."""
        try:
            row = self._conn.execute("PRAGMA user_version").fetchone()
            version = row[0] if row else 0
        except sqlite3.Error:
            logger.exception("Could not read database schema version")
            return

        if version < 1:
            cursor = self._conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS integrity_records (
                    task_id TEXT PRIMARY KEY,
                    algo TEXT NOT NULL,
                    expected TEXT NOT NULL DEFAULT '',
                    actual TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    verified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS resolver_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    event TEXT NOT NULL,
                    ok INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            self._conn.commit()
            self._conn.execute("PRAGMA user_version = 1")
            logger.info("Database migrated to schema v1 (integrity_records, resolver_events)")

    def execute_write(self, query: str, params: tuple = ()) -> bool:
        with self._lock:
            for attempt in range(5):
                try:
                    cursor = self._conn.cursor()
                    cursor.execute(query, params)
                    self._conn.commit()
                    return True
                except sqlite3.OperationalError as e:
                    if "locked" in str(e).lower() or "busy" in str(e).lower():
                        logger.warning("Database locked, retrying write... (%d/5)", attempt + 1)
                        time.sleep(0.2 * (attempt + 1))
                        continue
                    logger.exception("Database write operational error: %s", e)
                    return False
                except sqlite3.Error as e:
                    logger.exception("Database write error: %s", e)
                    return False
            logger.error("Database write failed after 5 retries.")
            return False

    def execute_read(self, query: str, params: tuple = ()) -> List[tuple]:
        with self._lock:
            for attempt in range(5):
                try:
                    cursor = self._conn.cursor()
                    cursor.execute(query, params)
                    return cursor.fetchall()
                except sqlite3.OperationalError as e:
                    if "locked" in str(e).lower() or "busy" in str(e).lower():
                        logger.warning("Database locked, retrying read... (%d/5)", attempt + 1)
                        time.sleep(0.2 * (attempt + 1))
                        continue
                    logger.exception("Database read operational error: %s", e)
                    return []
                except sqlite3.Error as e:
                    logger.exception("Database read error: %s", e)
                    return []
            logger.error("Database read failed after 5 retries.")
            return []

    # Tasks
    def insert_task(self, task_data: dict) -> None:
        query = '''
            INSERT OR IGNORE INTO tasks 
            (id, url, resolved_url, filename, save_dir, total_size, downloaded, state, engine, metadata_json) 
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        '''
        params = (
            task_data.get('id'), task_data.get('url'), task_data.get('resolved_url'),
            task_data.get('filename'), task_data.get('save_dir'), task_data.get('total_size', 0),
            task_data.get('downloaded', 0), task_data.get('state', 'IDLE'), task_data.get('engine', 'requests'),
            json.dumps(task_data.get('metadata', {}))
        )
        self.execute_write(query, params)

    def update_task_state(self, task_id: str, state: str, error_msg: str = "") -> None:
        self.execute_write("UPDATE tasks SET state = ?, error_msg = ? WHERE id = ?", (state, error_msg, task_id))

    def update_task_progress(self, task_id: str, downloaded: int, total_size: int) -> None:
        self.execute_write("UPDATE tasks SET downloaded = ?, total_size = ? WHERE id = ?", (downloaded, total_size, task_id))

    def update_task_segments(self, task_id: str, segments: Optional[List[dict]]) -> None:
        """Persist active segment boundaries (for crash-safe dynamic splitting)."""
        payload = json.dumps(segments) if segments else None
        self.execute_write("UPDATE tasks SET segments_json = ? WHERE id = ?", (payload, task_id))

    def get_task_segments(self, task_id: str) -> Optional[List[dict]]:
        rows = self.execute_read("SELECT segments_json FROM tasks WHERE id = ?", (task_id,))
        if rows and rows[0][0]:
            try:
                data = json.loads(rows[0][0])
                return data if isinstance(data, list) else None
            except (json.JSONDecodeError, ValueError, TypeError):
                return None
        return None

    def delete_task(self, task_id: str) -> None:
        self.execute_write("DELETE FROM tasks WHERE id = ?", (task_id,))

    def update_task_completed(self, task_id: str) -> None:
        """P1: Set the completed_at timestamp when a download finishes."""
        self.execute_write("UPDATE tasks SET completed_at = CURRENT_TIMESTAMP WHERE id = ?", (task_id,))

    def get_all_tasks(self) -> List[dict]:
        rows = self.execute_read("SELECT * FROM tasks")
        columns = ['id', 'url', 'resolved_url', 'filename', 'save_dir', 'total_size', 'downloaded', 'state', 'engine', 'segments_json', 'created_at', 'completed_at', 'error_msg', 'metadata_json']
        return [dict(zip(columns, row)) for row in rows]

    # Settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        rows = self.execute_read("SELECT value FROM settings WHERE key = ?", (key,))
        if rows:
            try:
                return json.loads(rows[0][0])
            except (json.JSONDecodeError, ValueError, TypeError):  # C9: no bare except
                return rows[0][0]
        return default

    def set_setting(self, key: str, value: Any) -> None:
        val_str = json.dumps(value)
        self.execute_write("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, val_str))

    # Resource identity / transport URL (P0-D)
    def update_resolved_url(self, task_id: str, resolved_url: str) -> None:
        """Update only the temporary transport URL; the original identity stays in tasks.url."""
        self.execute_write("UPDATE tasks SET resolved_url = ? WHERE id = ?", (resolved_url, task_id))

    def update_task_metadata(self, task_id: str, updates: dict) -> None:
        """Atomically merge keys into a task's metadata_json without lost updates."""
        with self._lock:
            rows = self.execute_read("SELECT metadata_json FROM tasks WHERE id = ?", (task_id,))
            meta = {}
            if rows and rows[0][0]:
                try:
                    meta = json.loads(rows[0][0])
                except (json.JSONDecodeError, ValueError, TypeError):
                    meta = {}
            if not isinstance(meta, dict):
                meta = {}
            meta.update(updates)
            self.execute_write(
                "UPDATE tasks SET metadata_json = ? WHERE id = ?",
                (json.dumps(meta), task_id),
            )

    # Integrity records (P0-E)
    def record_integrity(self, task_id: str, algo: str, expected: str, actual: str, status: str) -> None:
        self.execute_write(
            "INSERT OR REPLACE INTO integrity_records (task_id, algo, expected, actual, status) VALUES (?, ?, ?, ?, ?)",
            (task_id, algo, expected, actual, status),
        )

    def get_integrity(self, task_id: str) -> Optional[dict]:
        rows = self.execute_read(
            "SELECT task_id, algo, expected, actual, status, verified_at FROM integrity_records WHERE task_id = ?",
            (task_id,),
        )
        if rows:
            cols = ['task_id', 'algo', 'expected', 'actual', 'status', 'verified_at']
            return dict(zip(cols, rows[0]))
        return None

    # Resolver events (P0-D) — detail must already be redacted by the caller
    def record_resolver_event(self, task_id: str, event: str, ok: bool, detail: str = "") -> None:
        self.execute_write(
            "INSERT INTO resolver_events (task_id, event, ok, detail) VALUES (?, ?, ?, ?)",
            (task_id, event, 1 if ok else 0, detail),
        )

    # History
    def add_history(self, task_id: str, filename: str, size: int, filepath: str) -> None:
        self.execute_write(
            "INSERT INTO history (task_id, filename, size, filepath) VALUES (?, ?, ?, ?)",
            (task_id, filename, size, filepath)
        )
