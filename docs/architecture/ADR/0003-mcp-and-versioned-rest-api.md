# ADR-0003: MCP 2025-03-26, Versioned REST API `/api/v1/`, and Shared CLI

- **Status:** Accepted
- **Date:** 2026-12-28

## Context
AI agents (MCP), local automation clients (REST), and terminal users (CLI) need access to real ANIMUSVAULT state without duplicating business logic or bypassing security checks.

## Decision
1. Upgrade `bridge/mcp_server.py` to MCP `2025-03-26` (backward-compatible with `2024-11-05`), returning both `TextContent` and `structuredContent`, exposing read-only `resources/*`, and enforcing JSON-RPC error codes and `_validate_url`.
2. Add versioned `/api/v1/` routes in `bridge/rest_api.py` (preserving legacy `/api/*` aliases), Bearer HMAC auth, per-IP rate limiting, explicit localhost CORS, and secret-redacted logging.
3. Add `bridge/cli.py` + `animus.py` calling the exact same core services with `--json` output.

## Consequences
- Single source of truth for discovery, transfers, media, plugins, workflows, and library.
- Localhost-by-default binding prevents accidental public exposure.
