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
main.py                 Entry point, single-instance lock, theme & app startup
downloader.py           DownloadTask / DownloadManager, SSRF guard, range validation
database.py             SQLite persistence (WAL mode) and versioned migrations
aria2_engine.py         aria2 RPC wrapper with SHA-256 binary verification
extension_bridge.py     Authenticated localhost WebSocket bridge for browser extension
link_resolver.py        URL classification and resolver pipeline
browser_handler.py      Playwright extraction fallback
site_handlers.py        Host-specific direct-link extractors
discovery/              Multi-layer webpage resource discovery & input normalization
authentication/         DPAPI-encrypted credential and browser session stores
integrity.py            Streaming hashing, checksum validation, and URL redaction
scheduler.py            Queue windows and time-based bandwidth scheduling
video_formats.py        Validated yt-dlp format selection helpers
sharepoint.py           SharePoint Stream viewer URL parser
gui_fluent.py           Main PySide6 Fluent Workbench window
ui_components.py        Dialogs and dashboard widgets
ui/                     Modular UI components (including live speed graph)
pyside6_fluent_ui/      Bundled Fluent 2 design token and theme system
browser_extension/      Manifest V3 Chrome/Edge companion extension
assets/branding/        Icons, emblem, and brand QSS
tests/                  pytest regression suite (local mock servers, no live network)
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

You can also launch using `Start ANIMUSVAULT.bat` or `Start Manager.vbs`.

> **Note:** On first torrent/magnet use, `aria2_engine.py` automatically downloads `aria2c.exe` into `bin/` and verifies its SHA-256 checksum.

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

- Single canonical SSRF validator (`downloader._validate_url`) blocks loopback, private, link-local, and reserved IPs.
- Logs redact query strings, tokens, and signed URLs (`integrity.redact_url`).
- Filenames are sanitized against path traversal and reserved Windows device names.
- Subprocesses (`aria2c`, `yt-dlp`) use argument lists (`shell=False`).
- Localhost WebSocket bridge enforces origin checks, per-install auth tokens, payload limits, and rate limiting.

See [docs/security.md](docs/security.md) and [docs/architecture.md](docs/architecture.md) for full details.
