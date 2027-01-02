# ADR-0001: Modular Monolith with Enforced 5-Layer DAG

- **Status:** Accepted
- **Date:** 2026-12-28

## Context
ANIMUSVAULT started as flat Python scripts and evolved into domain packages (`engine/`, `authentication/`, `discovery/`, `bridge/`, `ui/`). Microservices or heavy IPC splits would add unnecessary deployment overhead for a local-first Windows desktop application.

## Decision
Retain a **modular monolith** with a strict 5-layer dependency DAG enforced by an AST check in `.github/workflows/ci.yml`:
- `engine/`, `authentication/`, `discovery/`, `bridge/` MUST NOT import `ui/`.
- `engine/` MUST NOT import `bridge/`.
- App-data path resolution lives only in `engine/paths.py`.
- SSRF validation lives only in `engine/downloader.py:_validate_url`.

## Consequences
- Fast startup, straightforward PyInstaller packaging, easy headless CLI/MCP/API reuse.
- New features must obey layer ownership instead of taking shortcuts through `ui/`.
