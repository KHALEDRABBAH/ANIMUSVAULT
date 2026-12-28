# Changelog

All notable changes to **ANIMUSVAULT** (`Assaclimi Downloader`) are recorded here.

## [1.3.0] — 2026-12-28

### Architecture & Organization
- Reorganized root Python modules into clean domain packages: `engine/`, `ui/`, `bridge/`, `scripts/`, `installer/`, and `assets/icons/` (`b4f007b`).
- Split monolithic modules into focused units: `engine/transfer_core.py`, `engine/download_manager.py`, `ui/app_helpers.py`, `ui/components/{metric_card,segment_map}.py`, and `ui/dialogs/{settings,video_format,playlist,discovery,transfer_prompts,torrent_selection}.py` (`94969f8`).
- Decomposed `MainWindow._resolve_and_add` into 9 cohesive methods and moved `inspect_sharepoint_file` into `engine/sharepoint.py` (`6a39803`).
- Extracted pure-stdlib `engine/paths.py` to eliminate all 7 lower-layer → `ui/` boundary violations and keep `bridge/native_host.py` free of `PySide6` (`e697dfa`).
- Synchronized `APP_VERSION` (`1.3.0`) across `engine/paths.py`, `installer/version_info.txt`, `installer/ANIMUSVAULT.iss`, and `browser_extension/manifest.json` (`e697dfa`).
- Added automated architecture dependency-boundary verification to `.github/workflows/ci.yml` (`e697dfa`).

### Security & Reliability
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
