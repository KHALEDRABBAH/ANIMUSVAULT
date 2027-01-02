# Feature Inventory (Phase 0 Baseline — `3bdb0d9`)

## Existing Verified Subsystems (Preserved)
- **Segmented HTTP/HTTPS Downloader** (`engine/downloader.py`, `engine/transfer_core.py`): dynamic work-stealing splits, atomic finalization, shared `BandwidthLimiter`, signed URL refresh, SHA-256/MD5 integrity verification.
- **Multi-Engine Helpers**: `engine/aria2_engine.py`, `engine/n_m3u8dl.py`, `engine/gallery.py`, `engine/video_formats.py`, `engine/whisper_subs.py` (optional), `engine/protocols.py`.
- **Cloud & Site Resolvers**: `engine/sharepoint.py`, `engine/site_handlers.py`, `engine/link_resolver.py`, `engine/debrid.py`, `engine/browser_handler.py`.
- **Discovery Engine**: `discovery/` (`canonical`, `classifier`, `engine`, `html_strategy`, `browser_strategy`, `models`).
- **Automation Helpers**: `engine/scheduler.py`, `engine/post_actions.py`, `engine/feeds.py`, `engine/batch_patterns.py`.
- **Security & Auth**: `authentication/credentials.py`, `authentication/browser_session.py` (Windows DPAPI), `engine/downloader.py:_validate_url`, `engine/archive_extractor.py` (Zip-Slip/bomb guards), `bridge/bridge_protocol.py` (HMAC-SHA256 challenge-response v2).
- **Desktop UI**: PySide6 Fluent Workbench (`ui/gui_fluent.py`), Command Palette, Drop Basket, Smart LinkGrabber, Segment Map, Speed Graph, Diagnostics, Help Center, 4-tab Settings, 6-language i18n with Arabic RTL.
- **Browser Extension**: Chrome/Edge MV3 (`browser_extension/`) with `media_sniffer.js` v2, YouTube button script, Native Messaging auto-launch.
- **Packaging & CI**: `ANIMUSVAULT.spec` (PyInstaller onedir verified at 24.82 MB), `installer/ANIMUSVAULT.iss`, `.github/workflows/ci.yml`.
