# ADR-0004: Manifest-Driven Subprocess Plugin Isolation

- **Status:** Accepted
- **Date:** 2026-12-28

## Context
`engine/plugins.py` previously imported arbitrary `.py` files directly inside the main desktop process without manifests, permission declarations, integrity checks, or timeouts.

## Decision
Add `PluginManifest` (`plugin.json` with allowlisted permissions, entry-point path containment, version check, and SHA-256 verification), `PluginRegistry` (discover/enable/disable/install/uninstall), and `run_plugin_isolated()` executing untrusted plugins in a separate `python -I` subprocess with scrubbed environment variables, strict timeout, and JSON-stdio output limits. Preserve legacy in-process `load_plugins_from_dir()` only for backward compatibility with explicit opt-in plugins.

## Consequences
- Eliminates silent hangs and accidental secret leakage via environment variables.
- Honestly documented as **process isolation**, NOT OS kernel sandboxing.
