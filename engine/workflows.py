"""Declarative Workflow Automation Engine (Phase 10).

Runs allowlisted multi-step workflows with safe condition checks (NO ``eval()``
or arbitrary code execution), retry policies, and persisted SQLite v2 run logs.
"""
from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from engine.batch_patterns import expand_batch_pattern
from engine.downloader import _validate_url
from engine.integrity import hash_file, normalize_algo
from engine.router import IntelligentAcquisitionRouter

logger = logging.getLogger(__name__)

VALID_TRIGGERS = frozenset({"manual", "schedule", "rss", "post_download"})
_COND_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*(==|!=|in)\s*(.+?)\s*$")


@dataclass
class WorkflowStep:
    id: str
    action: str
    params: Dict[str, Any] = field(default_factory=dict)
    when: str = ""
    retries: int = 0
    on_error: str = "fail"  # 'fail' or 'continue'

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "action": self.action,
            "params": dict(self.params),
            "when": self.when,
            "retries": int(self.retries),
            "on_error": self.on_error,
        }


@dataclass
class WorkflowDefinition:
    id: str
    name: str
    description: str = ""
    trigger: str = "manual"
    steps: List[WorkflowStep] = field(default_factory=list)
    enabled: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "trigger": self.trigger if self.trigger in VALID_TRIGGERS else "manual",
            "steps": [s.to_dict() for s in self.steps],
            "enabled": bool(self.enabled),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkflowDefinition":
        steps = [
            WorkflowStep(
                id=str(s.get("id") or f"step_{idx}"),
                action=str(s.get("action") or ""),
                params=dict(s.get("params") or {}),
                when=str(s.get("when") or ""),
                retries=max(0, int(s.get("retries") or 0)),
                on_error="continue" if s.get("on_error") == "continue" else "fail",
            )
            for idx, s in enumerate(data.get("steps") or [])
            if isinstance(s, dict)
        ]
        return cls(
            id=str(data["id"]),
            name=str(data.get("name") or data["id"]),
            description=str(data.get("description") or ""),
            trigger=str(data.get("trigger") or "manual"),
            steps=steps,
            enabled=bool(data.get("enabled", True)),
        )


def _lookup_dotted(ctx: Dict[str, Any], path: str) -> Any:
    cur: Any = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _parse_literal(raw: str) -> Any:
    txt = raw.strip()
    if (txt.startswith("'") and txt.endswith("'")) or (txt.startswith('"') and txt.endswith('"')):
        return txt[1:-1]
    if txt.lower() == "true":
        return True
    if txt.lower() == "false":
        return False
    if txt.lower() in ("none", "null"):
        return None
    try:
        return int(txt) if "." not in txt else float(txt)
    except ValueError:
        return txt


def evaluate_condition(expr: str, context: Dict[str, Any]) -> bool:
    """Safe, non-eval condition evaluator supporting ``==``, ``!=``, ``in``, or truthy key."""
    if not expr or not expr.strip():
        return True
    m = _COND_RE.match(expr)
    if not m:
        return bool(_lookup_dotted(context, expr.strip()))
    key, op, rhs_raw = m.group(1), m.group(2), m.group(3)
    left = _lookup_dotted(context, key)
    right = _parse_literal(rhs_raw)
    if op == "==":
        return left == right
    if op == "!=":
        return left != right
    if op == "in":
        return str(left) in str(right) if left is not None else False
    return False


class WorkflowEngine:
    """Persists and executes declarative multi-step acquisition workflows."""

    def __init__(self, db, manager=None, library=None, router: Optional[IntelligentAcquisitionRouter] = None) -> None:
        self.db = db
        self.manager = manager
        self.library = library
        self.router = router or IntelligentAcquisitionRouter()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._cancel_lock = threading.Lock()
        self._actions: Dict[str, Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = {
            "resolve_url": self._act_resolve_url,
            "expand_batch": self._act_expand_batch,
            "queue_download": self._act_queue_download,
            "verify_hash": self._act_verify_hash,
            "extract_archive": self._act_extract_archive,
            "probe_media": self._act_probe_media,
            "index_library": self._act_index_library,
            "log_note": self._act_log_note,
        }

    @property
    def supported_actions(self) -> List[str]:
        return sorted(self._actions.keys())

    def save_workflow(self, defn: WorkflowDefinition) -> Dict[str, Any]:
        for step in defn.steps:
            if step.action not in self._actions:
                raise ValueError(f"Unsupported workflow action: {step.action!r}")
        payload = defn.to_dict()
        self.db.save_workflow(defn.id, defn.name, payload, enabled=defn.enabled)
        return payload

    def list_workflows(self) -> List[Dict[str, Any]]:
        return self.db.list_workflows()

    def get_workflow(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        return self.db.get_workflow(workflow_id)

    def delete_workflow(self, workflow_id: str) -> None:
        self.db.delete_workflow(workflow_id)

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        return self.db.get_workflow_run(run_id)

    def list_runs(self, workflow_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        return self.db.list_workflow_runs(workflow_id=workflow_id, limit=limit)

    def cancel_run(self, run_id: str) -> bool:
        """Signal cooperative cancellation for an active workflow run."""
        with self._cancel_lock:
            ev = self._cancel_events.get(run_id)
        if ev is None:
            return False
        ev.set()
        return True

    def trigger_event(self, event_name: str, context: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """Execute all enabled workflows whose ``trigger`` matches ``event_name``."""
        results: List[Dict[str, Any]] = []
        for rec in self.db.list_workflows():
            if not rec.get("enabled"):
                continue
            defn = rec.get("definition") or {}
            if defn.get("trigger") != event_name:
                continue
            try:
                results.append(self.run_workflow(rec["id"], context=context))
            except Exception as exc:
                logger.warning("[WORKFLOW-EVENT] Trigger '%s' failed for '%s': %s", event_name, rec["id"], exc)
        return results

    def run_workflow(
        self,
        workflow_id: str,
        context: Optional[Dict[str, Any]] = None,
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> Dict[str, Any]:
        rec = self.db.get_workflow(workflow_id)
        if not rec:
            raise KeyError(f"Workflow not found: {workflow_id}")
        defn = WorkflowDefinition.from_dict(rec["definition"])
        run_id = "run_" + uuid.uuid4().hex[:12]
        ctx: Dict[str, Any] = dict(context or {})
        logs: List[Dict[str, Any]] = []
        ev = cancel_event or threading.Event()
        with self._cancel_lock:
            self._cancel_events[run_id] = ev

        self.db.save_workflow_run(run_id, workflow_id, "running", ctx, logs)
        overall_status = "completed"
        overall_error = ""

        try:
            for step in defn.steps:
                if ev.is_set():
                    overall_status = "cancelled"
                    overall_error = "Cancelled by request"
                    logs.append({"step_id": step.id, "action": step.action, "status": "cancelled"})
                    break
                if not evaluate_condition(step.when, ctx):
                    logs.append({"step_id": step.id, "action": step.action, "status": "skipped", "reason": f"when={step.when}"})
                    continue
                handler = self._actions.get(step.action)
                if handler is None:
                    err = f"Unknown action: {step.action}"
                    logs.append({"step_id": step.id, "action": step.action, "status": "failed", "error": err})
                    overall_status = "failed"
                    overall_error = err
                    if step.on_error != "continue":
                        break
                    continue

                attempt = 0
                succeeded = False
                last_err = ""
                output: Dict[str, Any] = {}
                while attempt <= step.retries:
                    if ev.is_set():
                        break
                    attempt += 1
                    t0 = time.monotonic()
                    try:
                        output = handler(step.params, ctx)
                        succeeded = True
                        logs.append({
                            "step_id": step.id,
                            "action": step.action,
                            "status": "ok",
                            "attempt": attempt,
                            "duration_ms": round((time.monotonic() - t0) * 1000, 2),
                            "output": output,
                        })
                        ctx[step.id] = output
                        ctx.update({k: v for k, v in output.items() if k not in ("status",)})
                        break
                    except Exception as exc:
                        last_err = str(exc)
                        logger.warning("[WORKFLOW-%s] Step '%s' attempt %d failed: %s", workflow_id, step.id, attempt, exc)

                if ev.is_set() and not succeeded:
                    overall_status = "cancelled"
                    overall_error = "Cancelled by request"
                    logs.append({"step_id": step.id, "action": step.action, "status": "cancelled"})
                    break

                if not succeeded:
                    logs.append({
                        "step_id": step.id,
                        "action": step.action,
                        "status": "failed",
                        "attempts": attempt,
                        "error": last_err,
                    })
                    if step.on_error != "continue":
                        overall_status = "failed"
                        overall_error = last_err
                        break
        finally:
            with self._cancel_lock:
                self._cancel_events.pop(run_id, None)

        self.db.save_workflow_run(run_id, workflow_id, overall_status, ctx, logs, finished=True, error_msg=overall_error)
        return {
            "run_id": run_id,
            "workflow_id": workflow_id,
            "status": overall_status,
            "error_msg": overall_error,
            "logs": logs,
        }

    # -- Allowlisted step handlers --
    def _act_resolve_url(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        url = str(params.get("url") or ctx.get("url") or "").strip()
        probe = bool(params.get("probe", False))
        plan = self.router.plan(url, probe=probe)
        if not plan.allowed:
            raise ValueError(plan.error or "URL rejected")
        return plan.to_dict()

    def _act_expand_batch(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        pattern = str(params.get("pattern") or ctx.get("pattern") or "")
        urls = expand_batch_pattern(pattern, max_items=int(params.get("max_items") or 100))
        return {"urls": urls, "count": len(urls)}

    def _act_queue_download(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        if self.manager is None:
            raise RuntimeError("No DownloadManager attached to WorkflowEngine.")
        url = str(params.get("url") or ctx.get("url") or "").strip()
        if not _validate_url(url):
            raise ValueError("URL rejected by SSRF guard")
        eng = str(params.get("engine") or ctx.get("selected_engine") or "requests")
        tid = self.manager.add_task(url, filename=params.get("filename"), engine=eng)
        if params.get("start", True):
            self.manager.start_task(tid)
        return {"task_id": tid, "engine": eng}

    def _act_verify_hash(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        fp = str(params.get("filepath") or ctx.get("filepath") or "")
        algo = normalize_algo(str(params.get("algo") or "sha256"))
        actual = hash_file(fp, algo)
        expected = str(params.get("expected") or ctx.get("expected_hash") or "").strip().lower()
        ok = (actual == expected) if expected else True
        if not ok:
            raise ValueError(f"Checksum mismatch: expected {expected}, got {actual}")
        return {"algo": algo, "actual": actual, "verified": ok}

    def _act_extract_archive(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        from engine.archive_extractor import extract_archive
        fp = str(params.get("filepath") or ctx.get("filepath") or "")
        out = extract_archive(fp, dest_dir=params.get("dest_dir"))
        return {"extracted_to": str(out)}

    def _act_probe_media(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        from engine.media_processor import probe_media
        fp = str(params.get("filepath") or ctx.get("filepath") or "")
        return probe_media(fp)

    def _act_index_library(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        if self.library is None:
            raise RuntimeError("No ResourceLibrary attached to WorkflowEngine.")
        fp = str(params.get("filepath") or ctx.get("filepath") or "")
        item = self.library.index_file(
            fp,
            source_url=str(params.get("source_url") or ctx.get("url") or ""),
            task_id=ctx.get("task_id"),
            tags=list(params.get("tags") or []),
            compute_hash=bool(params.get("compute_hash", True)),
        )
        return {"library_item_id": item["id"], "category": item.get("category")}

    def _act_log_note(self, params: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
        return {"note": str(params.get("message") or ctx.get("note") or "")}


__all__ = ["VALID_TRIGGERS", "WorkflowStep", "WorkflowDefinition", "evaluate_condition", "WorkflowEngine"]
