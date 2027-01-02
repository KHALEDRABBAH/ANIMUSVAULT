# ANIMUSVAULT — Repository Engineering Instructions

These instructions apply to AI coding agents working in this repository. Use the installed engineering skills in `.agents/skills/` when their triggers match the task.

## Stack & Entry Points
- **Runtime:** Windows 10/11 desktop app (Python 3.11+, tested on 3.14) + PySide6 + bundled `pyside6_fluent_ui` + Manifest V3 Chrome/Edge/Firefox extension (`browser_extension/`) + CLI (`animus.py`).
- **Entry points:** `main.py` (GUI), `animus.py` (CLI), `bridge/mcp_server.py` (MCP 2025-03-26 stdio), `bridge/rest_api.py` (REST API `/api/v1/`).
- **Packaging:** `ANIMUSVAULT.spec` (PyInstaller) + `installer/ANIMUSVAULT.iss` (Inno Setup 6).
- **CI:** `.github/workflows/ci.yml` (must stay at repository root).

## Strict Dependency Boundaries (Verified DAG)
| Layer | Owns | Allowed imports |
|---|---|---|
| `engine/` | Transfers, queue manager, DB, resolvers, SSRF guard, media/archive tools, `engine/paths.py` | stdlib, third-party, `engine.*`, lazy `authentication.*` |
| `authentication/` | DPAPI-encrypted credential & browser session stores | stdlib, third-party, `engine.*` |
| `discovery/` | Canonical URL normalization, MIME classifier, page discovery strategies | stdlib, third-party, `engine.*` |
| `bridge/` | Authenticated localhost WebSocket bridge & Native Messaging host | stdlib, third-party, `engine.*` |
| `ui/` | Fluent Workbench window, dialogs, cards, widgets, theme, 6-language i18n | `engine.*`, `authentication.*`, `discovery.*`, `bridge.*`, `pyside6_fluent_ui.*` |

**Non-negotiable boundary rules:**
- Lower layers (`engine/`, `authentication/`, `discovery/`, `bridge/`) **MUST NOT** import from `ui/`.
- `engine/` **MUST NOT** import from `bridge/`.
- Product app-data path resolution lives only in `engine/paths.py`.
- SSRF validation lives only in `engine/downloader.py:_validate_url` (never bypass redirects or re-enable `allow_redirects=True`).
- Never commit secrets, personal URLs/tokens, `*.db*`, `logs/`, `.bridge_info`, `credentials.bin`, `sessions.bin`, `.venv/`, `build/`, or `dist/`.

## Default Behavior & Quality Gate
1. Inspect actual code before changing it; preserve working behavior and public contracts.
2. Prefer the simplest modular fix that solves an observed problem — avoid speculative layers.
3. Update `ANIMUSVAULT.spec`, `docs/architecture.md`, `README.md`, and tests whenever paths or contracts change.
4. Keep `APP_VERSION` in `engine/paths.py`, `installer/ANIMUSVAULT.iss`, `installer/version_info.txt`, and `browser_extension/manifest.json` aligned.
5. Before finishing, run:
   - Python AST syntax check across tracked `.py` files
   - `node --check` on `browser_extension/*.js` when JS files change
   - `python -m pytest tests -q --tb=short` (must stay green — currently 271 tests)
   - Dependency boundary check confirming 0 lower-layer → `ui/` imports
6. Report exact commands run and observed results; never claim unrun checks passed.

## Skill Routing (`.agents/skills/`)
- Broad/multi-area task: `engineering-project-orchestrator`
- Repository audit before edits: `codebase-discovery-audit`
- Folder layout / ownership: `repository-structure-and-boundaries`
- Class/module design: `solid-and-design-principles`
- Restructuring existing code: `safe-refactoring-and-technical-debt`
- Security & threat checks: `secure-software-engineering`
- Testing & CI gates: `testing-and-quality-engineering`
- Pre-push / release review: `code-review-and-release-verification`
