# ANIMUSVAULT (Assaclimi Downloader)

A Windows desktop download and media extraction manager built with **Python**, **PySide6**, and **Fluent UI**, featuring a companion **Manifest V3 browser extension**.

> **Tagline:** *EXTRACT ANYTHING. LEAVE NO TRACE.*

## Key Features

- **Segmented HTTP/HTTPS engine** with strict `206 Partial Content` and `Content-Range` validation, `.part` staging, atomic finalization, and crash recovery.
- **Resilience & integrity**: expired signed-URL refresh (with redacted event logging), optional SHA-256 / SHA-1 / MD5 checksum verification, Metalink mirror rotation, and safe duplicate handling (auto-rename on mismatched size, prompt with *Use Existing* / *Download Anyway* preserving `.stale` / *Rename* / *Cancel*).
- **Media & torrent support**:
  - `yt-dlp` integration with validated source-format selection and optional FFmpeg merging (`imageio-ffmpeg`).
  - `aria2` RPC daemon for magnets and `.torrent` files (auto-downloaded with SHA-256 verification and dynamic per-run RPC secret).
  - SharePoint Stream session handoff via the browser extension (uses user-approved sign-in cookies only).
- **Webpage discovery & authentication**: multi-layer resource discovery (static HTML, media DOM, OpenGraph/JSON-LD metadata, optional Playwright rendering) with DPAPI-encrypted opt-in credential and session stores.
- **Bandwidth control & scheduling**: shared global `BandwidthLimiter`, per-site concurrency limits, queue priorities, and time-window bandwidth schedules.
- **Multi-language UI**: English, Arabic (with RTL layout), French, Spanish, Russian, and Chinese.
- **Browser extension**: Chrome/Edge Manifest V3 bridge (`browser_extension/`) communicating over authenticated localhost WebSockets (`ws://127.0.0.1:9898-9909`) with YouTube quick-download button and automatic download routing.

## Project Structure

```text
.github/                GitHub Actions CI (must stay at repo root)
main.py                 Entry point, single-instance lock, theme & app startup
Start ANIMUSVAULT.bat   One-click Windows launcher
ANIMUSVAULT.spec        PyInstaller build spec
engine/                 Download engine & backend modules
  downloader.py         DownloadTask, SSRF guard, range validation
  download_manager.py   DownloadManager, queue limits, scheduler hooks
  transfer_core.py      TaskState, SegmentSpec, shared BandwidthLimiter
  database.py           SQLite persistence (WAL mode) and migrations
  aria2_engine.py       aria2 RPC wrapper with SHA-256 binary verification
  link_resolver.py      URL classification and resolver pipeline
  browser_handler.py    Playwright extraction fallback
  site_handlers.py      Host-specific direct-link extractors
  sharepoint.py         SharePoint Stream viewer parser & safe probe
  video_formats.py      Validated yt-dlp format selection & clip trimming
  scheduler.py          Queue windows and time-based bandwidth scheduling
  integrity.py          Streaming hashing, checksum validation, URL redaction
  archive_extractor.py  Safe archive extraction (Zip-Bomb guarded)
  post_actions.py       Post-download power actions
  updater.py            Self-update checker
  signals.py / utils.py Qt signals & shared helpers
ui/                     UI / UX layer (views, dialogs, widgets, theme, i18n)
  gui_fluent.py         Main PySide6 Fluent Workbench window
  ui_components.py      Backward-compatible dialog/widget re-export barrel
  card_ui.py            Download card with live mini segment strip
  diagnostics_ui.py     Diagnostics dialog
  help_center_ui.py     Help Center dialog
  app_brand.py          App branding & Fluent token repository
  app_helpers.py        Pure GUI helpers (resource_path, categories, etc.)
  translations.py       6-language localization (incl. Arabic RTL)
  components/           SpeedGraph, MetricCard, SegmentMapWidget, drafts
  dialogs/              Settings, VideoFormat, Playlist, Discovery, Torrent, Prompts
bridge/                 Browser extension WebSocket & Native Messaging host
discovery/              Multi-layer webpage resource discovery & input normalization
authentication/         DPAPI-encrypted credential and browser session stores
browser_extension/      Manifest V3 Chrome/Edge companion extension
pyside6_fluent_ui/      Bundled Fluent 2 design token and theme system
assets/                 Branding icons, emblem, brand QSS, and SVG icons
installer/              Inno Setup script, version_info.txt, legacy launchers
scripts/                Developer asset generator scripts
tests/                  pytest regression suite (220 local tests, no live network)
docs/                   Architecture, security, user, developer, and troubleshooting docs
```

## Quick Start

### Requirements

- Windows 10/11 (DPAPI stores and `.bat`/`.vbs` launchers target Windows)
- Python 3.11+ (tested on Python 3.14)

### Install & Run

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

You can also launch using `Start ANIMUSVAULT.bat` (or legacy launchers in `installer/launchers/`).

> **Note:** On first torrent/magnet use, `engine/aria2_engine.py` automatically downloads `aria2c.exe` into `bin/` and verifies its SHA-256 checksum.

### Browser Extension Setup

1. Start ANIMUSVAULT.
2. Open `chrome://extensions` (or `edge://extensions`) and enable **Developer mode**.
3. Click **Load unpacked** and select the `browser_extension/` folder.
4. Open the extension popup, paste the bridge token from **ANIMUSVAULT → Settings**, save, and click **Test Connection**.

## Running Tests

The pytest suite uses isolated temporary SQLite databases and local mock HTTP servers (no external websites are contacted):

```powershell
python -m pytest tests -q
```

Legacy manual scripts in `tests/` are ignored automatically via `tests/conftest.py`.

## Packaging (Windows)

```powershell
pyinstaller ANIMUSVAULT.spec
```

## Security Highlights

- Single canonical SSRF validator (`engine.downloader._validate_url`) blocks loopback, private, link-local, and reserved IPs.
- Logs redact query strings, tokens, and signed URLs (`engine.integrity.redact_url`).
- Filenames are sanitized against path traversal and reserved Windows device names.
- Subprocesses (`aria2c`, `yt-dlp`) use argument lists (`shell=False`).
- Localhost WebSocket bridge enforces origin checks, per-install auth tokens, payload limits, and rate limiting.

See [docs/security.md](docs/security.md) and [docs/architecture.md](docs/architecture.md) for full details.
