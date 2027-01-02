# Technical Debt Register (Phase 0 Baseline)

| ID | Area | Severity | Description | Planned Resolution |
|---|---|---|---|---|
| TD-01 | `engine/downloader.py` | High | Monolithic `DownloadTask` (~2,288 LOC) handles HTTP, aria2, yt-dlp, HLS/DASH, gallery-dl without formal adapter interface or transition table | Add `engine/state_machine.py`, `engine/adapters/*`, `engine/router.py` (Batch 2) |
| TD-02 | `discovery/models.py` | Medium | `merge_from()` compares `Confidence.value` strings lexicographically (`"high" < "low"` is inverted) | Replace with explicit `_CONFIDENCE_RANK` map + add `ResourceGraph` (Batch 2) |
| TD-03 | `engine/downloader.py` | High | HTTP resume lacks `ETag`/`Last-Modified`/`If-Range` verification and adaptive concurrency throttling | Persist validator headers, send `If-Range`, add `AdaptiveConcurrencyController` (Batch 2) |
| TD-04 | `engine/plugins.py` | High | In-process plugin loading lacks manifest schema, permissions, SHA-256 verification, and process isolation | Add `PluginManifest`, `PluginRegistry`, and subprocess JSON-stdio runner (Batch 3) |
| TD-05 | `bridge/mcp_server.py` | Medium | Only 3 tools; lacks MCP 2025 `structuredContent`, `resources/*`, and real download/library/workflow state queries | Upgrade to MCP 2025-03-26 with full safe tool families (Batch 4) |
| TD-06 | `bridge/rest_api.py` | Medium | Unversioned `/api/*` with only 4 endpoints; no rate limiting, explicit CORS, or OpenAPI v1 routes | Add `/api/v1/` router (keeping `/api/*` aliases), rate limiter, CORS (Batch 4) |
| TD-07 | CLI | Medium | No headless command-line entry point | Add `animus.py` + `bridge/cli.py` (Batch 4) |
| TD-08 | `engine/database.py` | Medium | Schema v1 lacks persisted workflows, run logs, and local resource library tables | Additive SQLite migration v2 (Batch 3) |
| TD-09 | `authentication/` | Low | DPAPI helper directly coupled to Windows; no abstract storage backend interface | Add `authentication/storage.py` (Batch 3) |
| TD-10 | `browser_extension/` | Low | Missing right-click context menu & Firefox MV3 manifest | Add `contextMenus` + `manifest.firefox.json` (Batch 4) |
| TD-11 | Legal | Owner | No repository `LICENSE` file yet | Deliver `LICENSE_RECOMMENDATION.md` for owner decision |
