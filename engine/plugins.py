"""Lightweight extractor plugin loader (opt-in user plugins directory)."""
from __future__ import annotations

import importlib.util
import logging
import os
from dataclasses import dataclass
from typing import Callable, List, Optional

from engine.paths import resolve_app_data_dir

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtractorPlugin:
    name: str
    match: Callable[[str], bool]
    resolve: Callable[[str, Optional[dict]], Optional[dict]]
    source_path: str = ""


def default_plugins_dir() -> str:
    return os.path.join(resolve_app_data_dir(), "plugins")


def load_plugins_from_dir(plugins_dir: Optional[str] = None) -> List[ExtractorPlugin]:
    """Load validated extractor plugins exposing ``PLUGIN_NAME``, ``match(url)``, ``resolve(url, headers)``."""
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


__all__ = ["ExtractorPlugin", "default_plugins_dir", "load_plugins_from_dir", "match_plugin"]
