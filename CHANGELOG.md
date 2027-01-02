# Changelog

All notable changes to **ANIMUSVAULT** (`Assaclimi Downloader`) are recorded here.

## [1.3.0] — 2026-12-28

### Evolution Directive — End-to-End Platform Integration
- Added authenticated local-only IPC `"control"` channel on `ExtensionBridge` (empty WebSocket `Origin` enforced so browser extensions cannot control tasks) + headless `bridge/ipc_client.py` (`ANIMUSVAULT_BRIDGE_INFO` aware), wired into `ui/gui_fluent.py` (`manager=self.mgr`), standalone stdio `bridge/mcp_server.py`, and `bridge/cli.py`.
- Upgraded `bridge/cli.py` from placeholders to real live commands (`download`, `batch`, `list`, `get`, `pause`, `resume`, `cancel`, `retry`, `delete`, `media {inspect,validate,extract-audio,trim,convert,embed-metadata}`, `extensions {list,validate,verify,install,enable,disable,uninstall}`, `workflow {list,run,status}`, `library {search,duplicates}`).
- Hardened `engine/plugins.py` (`require_sha256`, `verify_all()`, atomic staging install, `resolve_url()`) and wired isolated resolver plugins into `engine/link_resolver.py:_try_plugins` with default-DENY policy for legacy in-process `.py` plugins (`allow_legacy_inprocess_plugins=False`).
- Hardened `engine/media_processor.py` against symlinks and in-place overwrites + added cooperative `cancel_event`, and exposed media ops across MCP, REST `/api/v1/media/*`, and CLI.
- Added `engine/adapters/base.py:prepare()`, `DownloadManager.plan_download()`, adaptive concurrency cap on dynamic segment splitting in `engine/downloader.py`, cooperative `WorkflowEngine.cancel_run()` & `trigger_event("post_download", ...)`, and reproducible benchmark harness `scripts/benchmark_engine.py` (`docs/engineering/BENCHMARKS.md`).
- Added RTL-aware desktop dialogs wired into Command Palette (`Ctrl+K`): `LibraryBrowserDialog`, `AutomationStudioDialog`, and `PluginManagerDialog`.
- Added `docs/engineering/{EVOLUTION_GAP_AUDIT,BENCHMARKS,CROSS_PLATFORM_MATRIX}.md` and 6 new test suites (including real stdio MCP + CLI + live `ExtensionBridge` E2E verification).

### Universal Acquisition Platform (Master Engineering Directive Phases 0–16)
- Added `COMPETITIVE_INTELLIGENCE.md`, `LICENSE_RECOMMENDATION.md` (owner decision pending — no `LICENSE` committed), `docs/engineering/*`, `docs/architecture/*` + `ADR/0001..0004.md`, and `docs/security/{THREAT_MODEL,SECURITY_ARCHITECTURE,PRIVACY_POLICY,SECURITY_AUDIT}.md`.
- Added `discovery/resource_graph.py` (`ResourceGraph`, `DiscoveryStrategyRegistry`) and fixed inverted `Confidence` string ordering in `discovery/models.py` (`Confidence.rank`).
- Added `engine/state_machine.py` (`TransferStateMachine`), `AdaptiveConcurrencyController` in `engine/transfer_core.py`, RFC 9110 `ETag`/`Last-Modified`/`If-Range` stale-segment recovery in `engine/downloader.py`, `engine/adapters/*` (`http`, `yt-dlp`, `aria2`, `stream`, `gallery`), and `engine/router.py` (`IntelligentAcquisitionRouter`).
- Added `engine/media_processor.py` (`shell=False` FFmpeg/FFprobe probe/trim/extract/convert/metadata/validate) and `authentication/storage.py` (`SecretStorageBackend`, `WindowsDPAPIBackend`, `UnsupportedPlatformBackend`).
- Upgraded `engine/plugins.py` with `PluginManifest` (`plugin.json`, permission allowlist, entry-point path containment, SHA-256 check), `PluginRegistry`, and `run_plugin_isolated()` (`python -I` subprocess, scrubbed env, timeout, stdout cap) plus `plugins/examples/sample_resolver/`.
- Added additive SQLite v1→v2 migration in `engine/database.py` (`workflows`, `workflow_runs`, `library_items`, `library_tags`), declarative `engine/workflows.py` (no `eval()`), and local-first `engine/library.py` with non-destructive auto-indexing on download completion.
- Upgraded `bridge/mcp_server.py` to MCP `2025-03-26` (`structuredContent`, `resources/*`, 30+ state-backed tools, `-32601`/`-32602`), `bridge/rest_api.py` to versioned `/api/v1/` (legacy `/api/*` aliases, per-IP rate limiting, explicit localhost CORS, redacted logging), and added `bridge/cli.py` + `animus.py`.
- Upgraded Browser Extension 2.0 with `contextMenus` (`manifest.json`, `background.js`) and `browser_extension/manifest.firefox.json`.
- Added `ui/dialogs/resource_inspector.py` wired into the Command Palette (`ui/gui_fluent.py`) and updated `ANIMUSVAULT.spec` hiddenimports.

### Architecture & Organization
- Reorganized root Python modules into clean domain packages: `engine/`, `ui/`, `bridge/`, `scripts/`, `installer/`, and `assets/icons/` (`b4f007b`).
- Split monolithic modules into focused units: `engine/transfer_core.py`, `engine/download_manager.py`, `ui/app_helpers.py`, `ui/components/{metric_card,segment_map}.py`, and `ui/dialogs/{settings,video_format,playlist,discovery,transfer_prompts,torrent_selection}.py` (`94969f8`).
- Decomposed `MainWindow._resolve_and_add` into 9 cohesive methods and moved `inspect_sharepoint_file` into `engine/sharepoint.py` (`6a39803`).
- Extracted pure-stdlib `engine/paths.py` to eliminate all 7 lower-layer → `ui/` boundary violations and keep `bridge/native_host.py` free of `PySide6` (`e697dfa`).
- Synchronized `APP_VERSION` (`1.3.0`) across `engine/paths.py`, `installer/version_info.txt`, `installer/ANIMUSVAULT.iss`, and `browser_extension/manifest.json` (`e697dfa`).
- Added automated architecture dependency-boundary verification to `.github/workflows/ci.yml` (`e697dfa`).

### Security & Reliability
- Added `fastapi`, `uvicorn`, and `httpx` to `requirements.txt` so CI and fresh installs include Remote API & test dependencies.
- Eliminated DOM XSS (`innerHTML`) in `bridge/rest_api.py` Mobile Web UI by rendering task rows with safe DOM APIs (`textContent` + `encodeURIComponent`).
- Closed remaining SSRF/redirect gaps in `discovery/engine.py:_fetch`, `discovery/browser_strategy.py`, `engine/site_handlers.py`, `engine/link_resolver.py` (Spotify), and `engine/downloader.py` (HTTP 308).
- Fixed `UnboundLocalError` on `final_path` in `_run_ytdlp` when Whisper is enabled, added `ytdlp_sponsorblock` to FFmpeg guard, fixed `Aria2Engine` startup readiness loop and added 60s streaming timeout on `aria2c.exe` fetch, persisted DB/history records on `aria2` task completion, guarded `DownloadManager.tasks` iteration with `_tasks_lock`, made `DatabaseManager.update_task_metadata` atomic under `_lock`, and closed `DownloadTask._session` on completion/removal.
- Wired all power modules into live execution paths (`Debrid`, `N_m3u8DL-RE`, `gallery-dl`, `Plugins`, `RSS/Atom` polling in `Scheduler` + Settings UI, `curl_cffi` 403 fallback, and non-destructive SHA-256 content-duplicate tagging).
- Refactored `SettingsDialog` into 4 organized tabs and removed 6 unused legacy UI draft files.
- Hardened `engine/downloader.py:_validate_url` to block IPv4-mapped, unspecified, and multicast addresses; enforced `allow_redirects=False` across engine, resolver, discovery, site handlers, and UI probe requests (`e89eeaf`).
- Switched `engine/aria2_engine.py` to dynamic loopback ports and writable AppData `bin/` fallback (`e89eeaf`).
- Added DPAPI-encrypted archive password storage, `.corrupt.<ts>` store backups, Zip-Bomb extraction limits, persisted schedule pause state, and SharePoint `/:v:/` unique filenames (`2331bd4`).
- Fixed dynamic segment-splitting race conditions with `segments_json` crash recovery, unified armed post-download power action confirmation, and added HMAC challenge-response bridge protocol v2 (`45e38e1`).

### Features & UI
- Added **Smart LinkGrabber** & batch URL pattern expansion (`[001-050]`, `[1-10:2]`, `[a-z]`) (`engine/batch_patterns.py`, `ui/dialogs/link_grabber.py`).
- Added **Command Palette (`Ctrl+K`)** (`ui/dialogs/command_palette.py`) and always-on-top **Floating Drop Basket** (`ui/components/drop_basket.py`).
- Added **SponsorBlock** segment removal and optional local offline **Whisper AI** `.srt` transcription hooks (`engine/whisper_subs.py`, `ui/dialogs/video_format.py`).
- Added optional **Debrid** client (Real-Debrid / AllDebrid / TorBox, DPAPI-encrypted tokens), **RSS/Atom auto-download feed store**, **`N_m3u8DL-RE` sidecar**, **`gallery-dl` adapter**, **Plugin Loader**, **`curl_cffi` TLS impersonation + `deno`/`node` JS runtime + `bgutil` PO-token hooks**, **content-hash dedup**, and **FTP/SFTP/WebDAV classifier** (`engine/`).
- Added opt-in authenticated **FastAPI REST API & Mobile Web UI** (`bridge/rest_api.py`, `127.0.0.1:9910`, Bearer token) and stdio **MCP JSON-RPC 2.0 server** (`bridge/mcp_server.py`).
- Upgraded `browser_extension/media_sniffer.js` with `cat-catch`-style kind filter chips (`ALL`/`HLS`/`DASH`/`VIDEO`/`AUDIO`), regex filter, **Copy**, and **Send All**.
- Extended `engine/updater.py` to upgrade `yt-dlp`, `yt-dlp-ejs`, `gallery-dl`, and `curl-cffi`.
- Added video start/end clip trimming via `yt-dlp` `download_ranges` and FFmpeg (`a990cfb`).
- Redesigned Obsidian & Crimson Fluent Workbench UI with inline quick-add bar, compact KPI cards, smooth Bezier `SpeedGraph`, and mini segment progress strips (`9733cca`).
- Added universal source support (Google Drive/Docs, Dropbox, OneDrive, GitHub, HuggingFace, Gofile v2, social media, HLS/DASH, SharePoint view-only DASH) plus `media_sniffer.js`, Native Messaging host, archive extraction, post-actions, and updater (`88337a4`, `6c5f2fc`, `3e10f2f`, `7bf6964`).

### Verification & Showcase
- Added real UI screenshots captured on an isolated demo database (`docs/assets/`), source-controlled Mermaid diagrams (`docs/diagrams/`), `SECURITY.md`, `CONTRIBUTING.md`, issue/PR templates, and `docs/codebase-audit.md`.
- Verified `220 passed` automated pytest tests and PyInstaller `ANIMUSVAULT.exe` build.
