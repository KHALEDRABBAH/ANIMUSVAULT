"""Manifest-driven Plugin System with Subprocess Isolation (Phase 7).

Preserves legacy in-process ``ExtractorPlugin`` / ``load_plugins_from_dir`` APIs
for backward compatibility while adding:
  - ``PluginManifest`` (``plugin.json`` schema, allowlisted permissions, SHA-256 check)
  - ``validate_plugin_dir`` (path traversal containment + schema + integrity)
  - ``run_plugin_isolated`` (separate ``python -I`` subprocess, scrubbed env, timeout,
    JSON-stdio cap — explicitly *process isolation*, NOT OS kernel sandboxing)
  - ``PluginRegistry`` (discover, enable, disable, install, uninstall)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from engine.paths import APP_VERSION, resolve_app_data_dir

logger = logging.getLogger(__name__)

VALID_PERMISSIONS = frozenset({"network:http", "resolver:url", "postprocess:read", "notify"})
VALID_PLUGIN_TYPES = frozenset({"resolver", "post_processor", "metadata", "notifier"})
_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._\-]{1,63}$")
_MAX_PLUGIN_STDOUT_BYTES = 512 * 1024


# ---------------------------------------------------------------------------
# Legacy in-process extractor API (preserved for backward compatibility)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ExtractorPlugin:
    name: str
    match: Callable[[str], bool]
    resolve: Callable[[str, Optional[dict]], Optional[dict]]
    source_path: str = ""


def default_plugins_dir() -> str:
    return os.path.join(resolve_app_data_dir(), "plugins")


def load_plugins_from_dir(plugins_dir: Optional[str] = None) -> List[ExtractorPlugin]:
    """Load validated legacy extractor plugins exposing ``PLUGIN_NAME``, ``match(url)``, ``resolve(url, headers)``."""
    target = plugins_dir or default_plugins_dir()
    if not os.path.isdir(target):
        return []
    loaded: List[ExtractorPlugin] = []
    for entry in sorted(os.listdir(target)):
        if not entry.endswith(".py") or entry.startswith("_"):
            continue
        full_path = os.path.join(target, entry)
        try:
            spec = importlib.util.spec_from_file_location(f"animusvault_plugin_{entry[:-3]}", full_path)
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            match_fn = getattr(mod, "match", None)
            resolve_fn = getattr(mod, "resolve", None)
            if callable(match_fn) and callable(resolve_fn):
                name = str(getattr(mod, "PLUGIN_NAME", entry[:-3]))
                loaded.append(ExtractorPlugin(name=name, match=match_fn, resolve=resolve_fn, source_path=full_path))
                logger.info("[PLUGIN] Loaded extractor plugin: %s", name)
        except Exception as exc:
            logger.warning("[PLUGIN] Skipped %s: %s", entry, exc)
    return loaded


def match_plugin(url: str, plugins: List[ExtractorPlugin]) -> Optional[ExtractorPlugin]:
    """Return the first plugin whose ``match(url)`` returns True."""
    for plugin in plugins:
        try:
            if plugin.match(url):
                return plugin
        except Exception as exc:
            logger.debug("[PLUGIN] %s match() failed: %s", plugin.name, exc)
    return None


# ---------------------------------------------------------------------------
# Phase 7: Manifest-driven plugins + subprocess JSON-stdio isolation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PluginManifest:
    id: str
    name: str
    version: str
    entry_point: str
    plugin_type: str = "resolver"
    description: str = ""
    author: str = ""
    min_app_version: str = "1.0.0"
    permissions: Tuple[str, ...] = field(default_factory=tuple)
    config_schema: Dict[str, Any] = field(default_factory=dict)
    sha256: str = ""
    isolated: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "plugin_type": self.plugin_type,
            "description": self.description,
            "author": self.author,
            "entry_point": self.entry_point,
            "min_app_version": self.min_app_version,
            "permissions": list(self.permissions),
            "config_schema": dict(self.config_schema),
            "sha256": self.sha256,
            "isolated": self.isolated,
            "isolation_note": "Subprocess isolation (python -I, scrubbed env, timeout); NOT an OS kernel sandbox.",
        }


def _parse_version(v: str) -> Tuple[int, ...]:
    parts = []
    for chunk in str(v or "0").split("."):
        m = re.match(r"(\d+)", chunk.strip())
        parts.append(int(m.group(1)) if m else 0)
    return tuple(parts or [0])


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def _contained_entry_path(plugin_dir: str, entry_point: str) -> Optional[str]:
    base = os.path.abspath(plugin_dir)
    if not entry_point or os.path.isabs(entry_point):
        return None
    candidate = os.path.abspath(os.path.join(base, entry_point))
    try:
        common = os.path.commonpath((base, candidate))
    except ValueError:
        return None
    if os.path.normcase(common) != os.path.normcase(base):
        return None
    if os.path.islink(candidate):
        return None
    return candidate


def validate_plugin_dir(plugin_dir: str, *, require_sha256: bool = False) -> Tuple[bool, List[str], Optional[PluginManifest]]:
    """Validate a manifest-driven plugin directory without executing any plugin code."""
    errors: List[str] = []
    if not plugin_dir or not os.path.isdir(plugin_dir):
        return False, ["Plugin directory does not exist."], None
    manifest_path = os.path.join(plugin_dir, "plugin.json")
    if not os.path.isfile(manifest_path):
        return False, ["Missing plugin.json manifest."], None
    try:
        with open(manifest_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError) as exc:
        return False, [f"Invalid plugin.json: {exc}"], None
    if not isinstance(raw, dict):
        return False, ["plugin.json root must be a JSON object."], None

    pid = str(raw.get("id") or "").strip()
    name = str(raw.get("name") or "").strip()
    version = str(raw.get("version") or "").strip()
    entry_point = str(raw.get("entry_point") or "").strip()
    plugin_type = str(raw.get("plugin_type") or "resolver").strip()
    min_ver = str(raw.get("min_app_version") or "1.0.0").strip()
    perms_raw = raw.get("permissions") or []
    sha_expected = str(raw.get("sha256") or "").strip().lower()

    if not _SAFE_ID_RE.match(pid):
        errors.append(f"Invalid plugin id: {pid!r}")
    if not name:
        errors.append("Missing required field: name")
    if not version:
        errors.append("Missing required field: version")
    if plugin_type not in VALID_PLUGIN_TYPES:
        errors.append(f"Unsupported plugin_type: {plugin_type!r}")
    if not isinstance(perms_raw, list):
        errors.append("permissions must be a list")
        perms_raw = []
    unknown_perms = [p for p in perms_raw if p not in VALID_PERMISSIONS]
    if unknown_perms:
        errors.append(f"Unknown permissions requested: {unknown_perms}")
    if _parse_version(min_ver) > _parse_version(APP_VERSION):
        errors.append(f"Plugin requires app >= {min_ver}, current is {APP_VERSION}")

    entry_abs = _contained_entry_path(plugin_dir, entry_point)
    if entry_abs is None:
        errors.append(f"Unsafe or invalid entry_point path: {entry_point!r}")
    elif not os.path.isfile(entry_abs):
        errors.append(f"entry_point file does not exist: {entry_point!r}")
    elif require_sha256 and not sha_expected:
        errors.append("Manifest is missing required sha256 integrity digest.")
    elif sha_expected:
        actual = _sha256_file(entry_abs)
        if actual.lower() != sha_expected:
            errors.append(f"SHA-256 mismatch for {entry_point}: expected {sha_expected[:12]}..., got {actual[:12]}...")

    manifest = PluginManifest(
        id=pid,
        name=name,
        version=version,
        entry_point=entry_point,
        plugin_type=plugin_type,
        description=str(raw.get("description") or ""),
        author=str(raw.get("author") or ""),
        min_app_version=min_ver,
        permissions=tuple(str(p) for p in perms_raw),
        config_schema=raw.get("config_schema") if isinstance(raw.get("config_schema"), dict) else {},
        sha256=sha_expected,
        isolated=bool(raw.get("isolated", True)),
    )
    return (len(errors) == 0), errors, manifest


def run_plugin_isolated(
    manifest: PluginManifest,
    plugin_dir: str,
    action: str,
    payload: Dict[str, Any],
    *,
    timeout: float = 10.0,
) -> Dict[str, Any]:
    """Run a plugin entry point in an isolated ``python -I`` subprocess over JSON stdio.

    NOTE: Provides process separation, environment scrubbing, timeout, and output
    size caps. It is NOT an OS kernel sandbox (no seccomp/AppContainer).
    """
    entry_abs = _contained_entry_path(plugin_dir, manifest.entry_point)
    if entry_abs is None or not os.path.isfile(entry_abs):
        raise ValueError(f"Plugin entry point missing or unsafe: {manifest.entry_point!r}")
    if manifest.sha256:
        actual = _sha256_file(entry_abs)
        if actual.lower() != manifest.sha256.lower():
            raise ValueError(f"Plugin integrity check failed for {manifest.id}")

    # Scrubbed environment: inherit only minimal OS essentials, never API tokens/secrets.
    safe_env: Dict[str, str] = {"PYTHONIOENCODING": "utf-8", "ANIMUS_PLUGIN_ID": manifest.id}
    for key in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP"):
        if key in os.environ:
            safe_env[key] = os.environ[key]

    request_doc = json.dumps({"action": action, "payload": payload, "permissions": list(manifest.permissions)})
    proc = subprocess.run(
        [sys.executable, "-I", entry_abs],
        input=request_doc,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        shell=False,
        cwd=os.path.abspath(plugin_dir),
        env=safe_env,
    )
    if len(proc.stdout.encode("utf-8", errors="ignore")) > _MAX_PLUGIN_STDOUT_BYTES:
        raise RuntimeError(f"Plugin '{manifest.id}' exceeded stdout size limit.")
    if proc.returncode != 0:
        raise RuntimeError(f"Plugin '{manifest.id}' exited {proc.returncode}: {proc.stderr.strip()[:300]}")
    try:
        result = json.loads(proc.stdout or "{}")
    except ValueError as exc:
        raise RuntimeError(f"Plugin '{manifest.id}' returned invalid JSON: {exc}") from exc
    if not isinstance(result, dict):
        raise RuntimeError(f"Plugin '{manifest.id}' JSON response must be an object.")
    return result


class PluginRegistry:
    """Manages manifest-driven plugins and persisted enable/disable state."""

    def __init__(
        self,
        plugins_dir: Optional[str] = None,
        state_file: Optional[str] = None,
        *,
        require_sha256: bool = False,
    ) -> None:
        self.plugins_dir = os.path.abspath(plugins_dir or default_plugins_dir())
        self.state_file = os.path.abspath(state_file or os.path.join(self.plugins_dir, ".registry_state.json"))
        self.require_sha256 = bool(require_sha256)
        self._state: Dict[str, Dict[str, Any]] = self._load_state()
        self._discovered: Dict[str, Tuple[PluginManifest, str]] = {}

    def _load_state(self) -> Dict[str, Dict[str, Any]]:
        if not os.path.isfile(self.state_file):
            return {}
        try:
            with open(self.state_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._state, fh, indent=2)
        os.replace(tmp, self.state_file)

    def discover(self) -> List[PluginManifest]:
        self._discovered.clear()
        if not os.path.isdir(self.plugins_dir):
            return []
        found: List[PluginManifest] = []
        for entry in sorted(os.listdir(self.plugins_dir)):
            sub = os.path.join(self.plugins_dir, entry)
            if not os.path.isdir(sub) or entry.startswith("_"):
                continue
            ok, errors, manifest = validate_plugin_dir(sub, require_sha256=self.require_sha256)
            if ok and manifest is not None:
                self._discovered[manifest.id] = (manifest, sub)
                found.append(manifest)
            else:
                logger.warning("[PLUGIN] Invalid plugin '%s': %s", entry, "; ".join(errors))
        return found

    def list_plugins(self) -> List[Dict[str, Any]]:
        self.discover()
        items: List[Dict[str, Any]] = []
        for pid, (manifest, pdir) in sorted(self._discovered.items()):
            entry = manifest.to_dict()
            entry["enabled"] = bool(self._state.get(pid, {}).get("enabled", True))
            entry["path"] = pdir
            items.append(entry)
        return items

    def get_plugin(self, plugin_id: str) -> Optional[Dict[str, Any]]:
        self.discover()
        rec = self._discovered.get(plugin_id)
        if not rec:
            return None
        manifest, pdir = rec
        data = manifest.to_dict()
        data["enabled"] = bool(self._state.get(plugin_id, {}).get("enabled", True))
        data["path"] = pdir
        return data

    def enable_plugin(self, plugin_id: str) -> bool:
        self.discover()
        if plugin_id not in self._discovered:
            return False
        self._state.setdefault(plugin_id, {})["enabled"] = True
        self._save_state()
        return True

    def disable_plugin(self, plugin_id: str) -> bool:
        self.discover()
        if plugin_id not in self._discovered:
            return False
        self._state.setdefault(plugin_id, {})["enabled"] = False
        self._save_state()
        return True

    def verify_all(self) -> Dict[str, Any]:
        """Re-validate schema, path containment, and SHA-256 hashes without executing any plugin."""
        results: List[Dict[str, Any]] = []
        if os.path.isdir(self.plugins_dir):
            for entry in sorted(os.listdir(self.plugins_dir)):
                sub = os.path.join(self.plugins_dir, entry)
                if not os.path.isdir(sub) or entry.startswith("_") or ".staging" in entry or ".bak" in entry:
                    continue
                ok, errors, manifest = validate_plugin_dir(sub, require_sha256=self.require_sha256)
                results.append({
                    "dir": entry,
                    "id": manifest.id if manifest else entry,
                    "valid": ok,
                    "errors": errors,
                    "has_sha256": bool(manifest and manifest.sha256),
                })
        return {"count": len(results), "all_valid": all(r["valid"] for r in results), "results": results}

    def install_plugin(self, source_dir: str) -> Tuple[bool, List[str], Optional[PluginManifest]]:
        ok, errors, manifest = validate_plugin_dir(source_dir, require_sha256=self.require_sha256)
        if not ok or manifest is None:
            return False, errors, manifest
        os.makedirs(self.plugins_dir, exist_ok=True)
        dest = os.path.join(self.plugins_dir, manifest.id)
        staging = os.path.join(self.plugins_dir, f".{manifest.id}.staging")
        backup = os.path.join(self.plugins_dir, f".{manifest.id}.bak")
        if os.path.exists(staging):
            shutil.rmtree(staging)
        shutil.copytree(source_dir, staging)
        # Re-validate staged copy before swapping into place.
        s_ok, s_errors, _ = validate_plugin_dir(staging, require_sha256=self.require_sha256)
        if not s_ok:
            shutil.rmtree(staging, ignore_errors=True)
            return False, s_errors, manifest
        try:
            if os.path.exists(backup):
                shutil.rmtree(backup)
            if os.path.exists(dest):
                os.replace(dest, backup)
            os.replace(staging, dest)
            if os.path.exists(backup):
                shutil.rmtree(backup, ignore_errors=True)
        except OSError as exc:
            if os.path.exists(backup) and not os.path.exists(dest):
                os.replace(backup, dest)
            shutil.rmtree(staging, ignore_errors=True)
            return False, [f"Atomic install failed: {exc}"], manifest
        self._state.setdefault(manifest.id, {})["enabled"] = True
        self._save_state()
        self.discover()
        return True, [], manifest

    def resolve_url(self, url: str, *, timeout: float = 10.0) -> Optional[Dict[str, Any]]:
        """Query enabled isolated resolver plugins with ``resolver:url`` permission."""
        from engine.downloader import _validate_url
        self.discover()
        for pid, (manifest, pdir) in sorted(self._discovered.items()):
            if manifest.plugin_type != "resolver":
                continue
            if "resolver:url" not in manifest.permissions:
                continue
            if not bool(self._state.get(pid, {}).get("enabled", True)):
                continue
            try:
                match_res = run_plugin_isolated(manifest, pdir, "match", {"url": url}, timeout=timeout)
                if not match_res.get("matched"):
                    continue
                out = run_plugin_isolated(manifest, pdir, "resolve", {"url": url}, timeout=timeout)
                direct = str(out.get("direct_url") or out.get("url") or "").strip()
                if direct and _validate_url(direct):
                    out["direct_url"] = direct
                    out["plugin_id"] = pid
                    return out
            except Exception as exc:
                logger.warning("[PLUGIN] Isolated resolver '%s' failed: %s", pid, exc)
        return None

    def uninstall_plugin(self, plugin_id: str) -> bool:
        self.discover()
        rec = self._discovered.get(plugin_id)
        if not rec:
            return False
        _, pdir = rec
        if os.path.isdir(pdir):
            shutil.rmtree(pdir)
        self._state.pop(plugin_id, None)
        self._save_state()
        self._discovered.pop(plugin_id, None)
        return True

    def execute(self, plugin_id: str, action: str, payload: Dict[str, Any], *, timeout: float = 10.0) -> Dict[str, Any]:
        self.discover()
        rec = self._discovered.get(plugin_id)
        if not rec:
            raise KeyError(f"Plugin not found: {plugin_id}")
        if not bool(self._state.get(plugin_id, {}).get("enabled", True)):
            raise RuntimeError(f"Plugin '{plugin_id}' is disabled.")
        manifest, pdir = rec
        return run_plugin_isolated(manifest, pdir, action, payload, timeout=timeout)


__all__ = [
    "ExtractorPlugin",
    "default_plugins_dir",
    "load_plugins_from_dir",
    "match_plugin",
    "VALID_PERMISSIONS",
    "VALID_PLUGIN_TYPES",
    "PluginManifest",
    "validate_plugin_dir",
    "run_plugin_isolated",
    "PluginRegistry",
]
