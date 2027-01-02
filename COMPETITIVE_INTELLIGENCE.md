# ANIMUSVAULT — Competitive Intelligence & Reference Architecture Study

> **Baseline commit:** `3bdb0d9` · **Study date:** 2026-12-28  
> **Rule:** Engineering quality is assessed strictly by architecture, protocol correctness, maintainability, security posture, and extensibility — never by GitHub star counts.

---

## 1. Comparative Matrix

| Dimension | ANIMUSVAULT Today (`3bdb0d9`) | Best Reference Implementation | Required Improvement |
|---|---|---|---|
| **Download Engine** | Multi-segment HTTP/HTTPS (`engine/downloader.py`, ~2,288 LOC), dynamic work-stealing splits, atomic finalize, plus aria2/yt-dlp/N_m3u8DL-RE/gallery-dl wrappers | **Gopeed** (`GopeedLab/gopeed`) & **aria2** (`aria2/aria2`) | Extract formal `TransferEngineAdapter` interface, add `IntelligentAcquisitionRouter`, decouple engine orchestration from monolithic `DownloadTask` |
| **Resource Discovery** | Flat `DiscoveredResource` list (`discovery/models.py`), HTML/OG/JSON-LD/browser strategies, canonical URL normalization, MIME classification | **XDM v8** (`subhra74/xdm`) & **Gopeed** | Add `ResourceGraph` (typed edges linking video, audio, subtitles, thumbnails, chapters, alternates), fix `Confidence` ordering bug, add `DiscoveryStrategyRegistry` |
| **Video Extraction** | `yt-dlp` + `yt-dlp-ejs` + `video_formats.py` + `n_m3u8dl.py` + `sharepoint.py` + `site_handlers.py` + SponsorBlock guard | **yt-dlp** (`yt-dlp/yt-dlp`) & **MeTube** (`alexta69/metube`) | Pair extraction with safe FFmpeg post-processing (`media_processor.py`), probe/trim/convert/metadata embedding, optional local Whisper |
| **HTTP Performance** | Multi-segment Range downloads, shared `BandwidthLimiter`, exponential backoff, dynamic splitting | **aria2** (`aria2/aria2`) & **XDM** | Add RFC 9110 `ETag` / `Last-Modified` / `If-Range` resume validator check, `AdaptiveConcurrencyController` reacting to 429/503/errors |
| **Torrent Support** | `engine/aria2_engine.py` daemon wrapper (magnet + `.torrent`, selective files, DB history) | **Motrix** (`agalwood/Motrix`) & **aria2** | Keep reusing `aria2` via RPC rather than reimplementing BitTorrent; expose capability status and route cleanly via `Aria2EngineAdapter` |
| **Browser Integration** | Chrome/Edge MV3 (`browser_extension/`), challenge-response HMAC v2 WS bridge, Native Messaging auto-launch, `media_sniffer.js` v2, YouTube content script | **XDM** & **AB Download Manager** (`amir1376/ab-download-manager`) | Add right-click context menus (`contextMenus`) and Firefox MV3 manifest (`manifest.firefox.json`) with least privilege |
| **Plugin System** | In-process `engine/plugins.py` (`PLUGIN_NAME`, `match`, `resolve`) without manifests, integrity hashes, or process isolation | **Gopeed** (Goja JS sandbox) & **Motrix** | Add `plugin.json` manifest schema, permission allowlist, SHA-256 verification, `PluginRegistry`, and **subprocess JSON-stdio isolation** (never claim in-process Python is sandboxed) |
| **MCP (AI Control)** | Minimal stdio server (`bridge/mcp_server.py`) with 3 tools (`add_download`, `expand_batch_pattern`, `grab_links`) | **MCP 2025-03-26 Spec** & **Gopeed MCP** | Upgrade to MCP 2025 (`structuredContent`, `resources/list`, `resources/read`, JSON-RPC error codes `-32601`/`-32602`) and full state-backed tool families |
| **REST API** | Unversioned FastAPI (`/api/status`, `/api/tasks`, `/api/tasks/{id}/{action}`), Bearer HMAC auth, XSS-safe Mobile UI | **Gopeed** REST API | Add versioned `/api/v1/` router (keeping `/api/*` aliases), health/capabilities/resolve/inspect/discover/batch/plugins/workflows/library routes, rate limiting, explicit CORS, secret-redacted logging |
| **CLI** | No dedicated CLI entry point | **Gopeed CLI** & **aria2c** | Add `animus.py` + `bridge/cli.py` sharing core services with `--json` output |
| **Security** | Canonical SSRF guard (`_validate_url`, `allow_redirects=False`), DPAPI secrets, HMAC WS v2, XSS-safe UI, archive path traversal guards | Defense-in-depth (OWASP / RFC 9110) | Add formal `THREAT_MODEL.md`, `SECURITY_ARCHITECTURE.md`, `PRIVACY_POLICY.md`, `SECURITY_AUDIT.md`, REST rate limiting, plugin path-containment + SHA-256 checks |
| **Recovery** | SQLite WAL, persisted segment bounds, signed URL refresh (`REFRESHING`), integrity records (`VERIFYING`/`VERIFY_FAILED`), restart recovery | **aria2** `.aria2` control files & **XDM** | Add explicit `TransferStateMachine` transition table + history ring buffer + `If-Range` stale-segment recovery |
| **UI/UX** | PySide6 Fluent Workbench, Command Palette, Drop Basket, LinkGrabber, Segment Map, Speed Graph, tabbed Settings, Diagnostics | **AB Download Manager** | Add **Universal Resource Inspector** dialog wired to Command Palette and router diagnostics |
| **Localization** | 6-language dictionary (`ui/translations.py`) with first-class Arabic RTL support | Native desktop i18n | Preserve Arabic RTL and add new inspector/workflow/library keys across all translations |
| **Automation** | `engine/scheduler.py`, `engine/post_actions.py`, `engine/feeds.py` (RSS/Atom) | **MeTube** subscriptions + workflow engines | Add SQLite v2 declarative `WorkflowEngine` (conditions without `eval`, retries, persisted run logs) |
| **Cross-platform** | Windows-first (`DPAPI`, Inno Setup 6, PyInstaller `.exe`, `LOCALAPPDATA` paths) | **Gopeed** / **AB Download Manager** | Add `authentication/storage.py` (`SecretStorageBackend` abstraction) and honest capability matrix; avoid claiming unverified macOS/Linux parity |
| **Packaging** | `ANIMUSVAULT.spec` (PyInstaller, 24.82 MB build verified) + `installer/ANIMUSVAULT.iss` | **Motrix** / **AB Download Manager** | Keep `ANIMUSVAULT.spec` hiddenimports synced with new modules; document unsigned/ISCC caveats honestly |

---

## 2. Reference Project Evaluations

### A. Gopeed — https://github.com/GopeedLab/gopeed
- **Architecture:** Go download core decoupled from Flutter UI, exposing REST API, CLI, MCP server, and Goja JS extension runtime.
- **Strengths:** Clean core/UI separation; extension-driven URL resolution with a lightweight JS sandbox; unified HTTP/HLS/BitTorrent task model; built-in MCP server.
- **Weaknesses:** JS sandbox limits heavy native/media tooling (still relies on external or bundled helpers for complex site extraction).
- **Decision:** **Adopt** the decoupled API/CLI/MCP/extension concepts and **Improve** by pairing them with Python's `yt-dlp`, SharePoint/cloud session handoff, and a typed `ResourceGraph` + `IntelligentAcquisitionRouter`.

### B. Xtreme Download Manager (XDM) — https://github.com/subhra74/xdm
- **Architecture:** Native desktop core with aggressive multi-segment HTTP downloading and browser extension stream interception (HLS/DASH/MP4).
- **Strengths:** Strong stream capture ergonomics, resume recovery, and queue workflows.
- **Weaknesses:** Less suited to AI agent orchestration and declarative automation workflows.
- **Decision:** **Adopt** robust stream interception + segment recovery lessons; **Improve** with RFC 9110 `If-Range` validation and adaptive concurrency reacting to server throttling.

### C. Motrix — https://github.com/agalwood/Motrix
- **Architecture:** Electron shell supervising an external `aria2` JSON-RPC daemon.
- **Strengths:** Mature BitTorrent/Metalink reuse without rebuilding P2P protocol code; clean process separation between UI and daemon.
- **Weaknesses:** Heavy Electron footprint; relies primarily on `aria2` for acquisition semantics.
- **Decision:** **Adopt** reusing `aria2` via RPC (`engine/aria2_engine.py`) with strict lifecycle management; **Reject** Electron in favor of lighter native PySide6 Fluent UI.

### D. AB Download Manager — https://github.com/amir1376/ab-download-manager
- **Architecture:** Kotlin/Compose Multiplatform desktop app with refined queue management and modern UI.
- **Strengths:** Excellent visual hierarchy, crisp settings layout, and approachable download UX.
- **Weaknesses:** Narrower ecosystem for complex media extraction (yt-dlp/SharePoint) and AI MCP orchestration.
- **Decision:** **Adopt** high-craft desktop UX discipline and queue clarity while keeping ANIMUSVAULT's distinct obsidian-red Fluent identity and Arabic RTL support.

### E. MeTube — https://github.com/alexta69/metube
- **Architecture:** Web wrapper around `yt-dlp` supporting playlists, channels, and headless operation.
- **Strengths:** Pragmatic `yt-dlp` workflow design for media queues and self-hosted operation.
- **Weaknesses:** Narrow scope (primarily media URLs; not a general multi-engine file/cloud/torrent acquisition platform).
- **Decision:** **Adopt** headless media workflow patterns; **Improve** by integrating media extraction into a unified acquisition pipeline with local library indexing and FFmpeg processing.

### F. Foundational Technologies
- **yt-dlp** (https://github.com/yt-dlp/yt-dlp) + **yt-dlp-ejs** (https://github.com/yt-dlp/yt-dlp-ejs): **Adopt** as primary social/video extractor engine with JS challenge solver support.
- **aria2** (https://github.com/aria2/aria2): **Adopt** via supervised subprocess JSON-RPC for BitTorrent/Magnet/Metalink.
- **FFmpeg** (https://github.com/FFmpeg/FFmpeg): **Adopt** via safe `shell=False` subprocess wrapper (`engine/media_processor.py`) for probing, audio extraction, trimming, conversion, metadata embedding, and validation.
- **MCP Specification** (https://modelcontextprotocol.io): **Adopt** JSON-RPC 2.0 `2025-03-26` (negotiating with `2024-11-05`), `structuredContent` + `TextContent`, and `resources/*`.
