<div align="center">
  <img src="docs/assets/animusvault-emblem.png" alt="ANIMUSVAULT emblem" width="84" />
  <h1>ANIMUSVAULT</h1>
  <p><strong>Windows desktop download and media extraction manager with a Manifest V3 browser extension.</strong></p>
  <p><em>EXTRACT ANYTHING. LEAVE NO TRACE.</em></p>

  <p>
    <a href="https://github.com/KHALEDRABBAH/ANIMUSVAULT/actions/workflows/ci.yml"><img src="https://github.com/KHALEDRABBAH/ANIMUSVAULT/actions/workflows/ci.yml/badge.svg" alt="CI workflow status" /></a>
    <img src="https://img.shields.io/badge/Python-3.11%2B%20(tested%203.14)-3776AB?logo=python&logoColor=white" alt="Python 3.11+" />
    <img src="https://img.shields.io/badge/UI-PySide6%20Fluent-41CD52?logo=qt&logoColor=white" alt="PySide6 Fluent UI" />
    <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4?logo=windows&logoColor=white" alt="Windows 10/11" />
    <img src="https://img.shields.io/badge/Extension-Manifest%20V3-4285F4?logo=googlechrome&logoColor=white" alt="Manifest V3 extension" />
    <img src="https://img.shields.io/badge/Tests-264%20passed-2ea44f" alt="264 pytest tests passed" />
  </p>

  <p>
    <a href="#quickstart">Quickstart</a> ·
    <a href="#screenshots">Screenshots</a> ·
    <a href="#how-it-works">Architecture</a> ·
    <a href="#browser-extension">Extension</a> ·
    <a href="docs/README.md">Docs</a> ·
    <a href="SECURITY.md">Security</a>
  </p>
</div>

<p align="center">
  <img src="docs/assets/01-overview.png" alt="ANIMUSVAULT main Fluent Workbench dashboard showing synthetic demo downloads, live Bezier speed graph, KPI cards, and segmented transfer progress bars" width="100%" />
</p>
<p align="center"><sub>Real capture of the desktop UI running on an isolated temporary database with synthetic demo transfers.</sub></p>

---

## What It Is

**ANIMUSVAULT** (`Assaclimi Downloader`) is a local-first Windows download manager built with **Python**, **PySide6**, and a custom **Fluent UI** workbench. It unifies segmented HTTP/HTTPS downloads, `yt-dlp` media extraction and clip trimming, `aria2` torrents/magnets, webpage resource discovery, and SharePoint session handoff behind a single queue with strict security boundaries.

## Key Capabilities

| Area | What Is Implemented |
|---|---|
| **Segmented HTTP Engine** | Multi-segment downloads with strict `206 Partial Content` and `Content-Range` validation, dynamic segment splitting, `.part` staging, atomic finalization, and crash recovery (`engine/downloader.py`). |
| **Universal Extraction** | Handles direct links, Google Drive/Docs, Dropbox, OneDrive, GitHub, HuggingFace, Gofile, social media (via `yt-dlp`), HLS/DASH manifests, and SharePoint Stream recordings including view-only DASH manifests (`engine/link_resolver.py`, `engine/sharepoint.py`). |
| **Video Controls & Trimming** | Choose source resolution, extract audio (MP3/M4A/FLAC), pick subtitles, embed thumbnails/metadata, trim start/end ranges with FFmpeg, remove sponsors (**SponsorBlock**), and optionally generate offline **Whisper AI** `.srt` subtitles (`ui/dialogs/video_format.py`, `engine/whisper_subs.py`). |
| **Next-Gen Power Tools** | **Smart LinkGrabber**, batch URL patterns (`[001-050]`, `[a-z]`), **Command Palette (`Ctrl+K`)**, **Floating Drop Basket**, RSS/Atom auto-download feeds, optional **Debrid** (Real-Debrid / AllDebrid / TorBox), **Plugin Loader**, content-hash dedup, and optional `N_m3u8DL-RE`, `gallery-dl`, `curl_cffi`, and `bgutil` PO-token hooks. |
| **Remote API, MCP & CLI** | Opt-in authenticated **FastAPI REST API `/api/v1/`** (legacy `/api/*` aliases, rate limiting, explicit localhost CORS, Mobile Web UI), **MCP 2025-03-26 stdio server** (`structuredContent`, `resources/*`, 30+ real state-backed tools), and first-class **`animus.py` CLI** (`bridge/rest_api.py`, `bridge/mcp_server.py`, `bridge/cli.py`). |
| **Resource Graph, Router & Inspector** | Typed `ResourceGraph` (`discovery/resource_graph.py`), `TransferEngineAdapter` registry (`engine/adapters/`), `IntelligentAcquisitionRouter` (`engine/router.py`), and desktop **Universal Resource Inspector** dialog separating verified vs estimated metadata. |
| **Workflows, Library & Isolated Plugins** | Declarative SQLite v2 **Workflow Engine** (`engine/workflows.py`), local-first **Resource Library** with SHA-256 duplicate reporting & tags (`engine/library.py`), safe `shell=False` **FFmpeg Media Processor** (`engine/media_processor.py`), and manifest/SHA-256 **subprocess-isolated plugins** (`engine/plugins.py`, `plugins/examples/sample_resolver/`). |
| **Torrents & Magnets** | Loopback-only `aria2` RPC daemon with dynamic free port selection, per-run secret, and SHA-256 binary verification (`engine/aria2_engine.py`). |
| **Integrity & Automation** | Streaming SHA-256 / SHA-1 / MD5 verification, Metalink mirror rotation, safe duplicate handling (preserving `.stale`), Zip-Bomb-guarded archive extraction, time-window scheduling, and post-download power actions. |
| **Browser Companion 2.0** | Manifest V3 Chrome/Edge/Brave + Firefox (`manifest.firefox.json`) extension with media sniffer (`chrome.webRequest`), right-click `contextMenus`, YouTube quick button, authenticated WebSocket v2 bridge (`ws://127.0.0.1:9898-9909`), and Native Messaging auto-launch (`bridge/`, `browser_extension/`). |
| **Security & Privacy** | Single canonical SSRF guard (`engine.downloader._validate_url`) blocking private/loopback/link-local/IPv4-mapped/unspecified/multicast targets, `allow_redirects=False` on manual hops, URL/token redaction in logs, and Windows DPAPI-encrypted credential/session stores. |
| **Localization** | 6 languages: English, Arabic (with RTL layout), French, Spanish, Russian, and Chinese (`ui/translations.py`). |

## Screenshots

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/02-video-format-dialog.png" alt="Video Format Dialog displaying resolution selection, audio conversion, subtitles, metadata embedding, and start/end clip trimming inputs" />
      <p align="center"><strong>Format & Clip Trim Dialog</strong><br/><sub>Pick exact source formats, subtitles, audio conversion, or trim a specific <code>From → To</code> segment (demo metadata).</sub></p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/03-settings-dialog.png" alt="Settings Dialog showing Balanced performance profile, concurrency limits, retry/timeout settings, and masked browser bridge auth token" />
      <p align="center"><strong>Settings & Browser Bridge</strong><br/><sub>Performance profiles, per-site concurrency, retry/timeout limits, and masked extension authentication token.</sub></p>
    </td>
  </tr>
</table>

## Quickstart

### Prerequisites
- Windows 10/11 (DPAPI stores, `.bat` launchers, and PyInstaller bundle target Windows)
- Python 3.11+ (tested on Python 3.14)
- Node.js 20+ *(optional, only for `node --check` on extension JS)*

### 1. Clone and install dependencies

```powershell
git clone https://github.com/KHALEDRABBAH/ANIMUSVAULT.git
cd ANIMUSVAULT
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Run the app

```powershell
python main.py
```

Or double-click `Start ANIMUSVAULT.bat`.

### 3. Verify with the test suite

Tests use isolated temporary SQLite databases and local mock HTTP servers — no external sites are contacted:

```powershell
python -m pytest tests -q --tb=short
```

### 4. Build the Windows executable (PyInstaller)

```powershell
python -m PyInstaller --noconfirm --clean ANIMUSVAULT.spec
```

Output: `dist\ANIMUSVAULT\ANIMUSVAULT.exe` (verified locally: `14.3 MB` executable / `339.69 MB` bundle).

> **Note:** An Inno Setup script is provided at `installer/ANIMUSVAULT.iss`. Compiling `ANIMUSVAULT_Setup.exe` requires Inno Setup 6 (`ISCC.exe`), which is not installed in the default local test environment.

## Browser Extension

1. Start **ANIMUSVAULT**.
2. Open `chrome://extensions` (or `edge://extensions`) and enable **Developer mode**.
3. Click **Load unpacked** and select `browser_extension/`.
4. Open the extension popup, copy the bridge token from **ANIMUSVAULT → Settings**, save it, and click **Test Connection**.
5. Optional: click **Register Native Host** in Settings so the extension can wake the desktop app automatically when closed.

## How It Works

Every URL enters one canonical pipeline with strict DAG package boundaries (`0` lower-layer imports of `ui/`):

```mermaid
flowchart TD
    In["URL / Paste / Extension / Magnet"] --> Norm["discovery/input.py<br/>normalize_input()"]
    Norm --> Classify{"Input Kind"}
    Classify -->|"Direct / Metalink"| Guard["engine/downloader.py<br/>_validate_url() SSRF Guard"]
    Classify -->|"Webpage"| Disc["discovery/engine.py<br/>HTML / DOM / Metadata / Playwright"]
    Classify -->|"SharePoint / Stream"| SP["engine/sharepoint.py<br/>Session Handoff / DASH Probe"]
    Classify -->|"Media / Playlist"| Res["engine/link_resolver.py<br/>yt-dlp Formats"]
    Classify -->|"Magnet / .torrent"| Aria["engine/aria2_engine.py<br/>Loopback RPC"]
    Disc -->|"Fallback"| Res
    Disc --> Guard
    SP --> Guard
    Res --> Trim["ui/dialogs/video_format.py<br/>Quality & Clip Trim"]
    Guard --> Seg["Segmented HTTP<br/>206 + .part + Recovery"]
    Trim --> Media["yt-dlp + FFmpeg"]
    Aria --> Done["Complete"]
    Seg --> Verify["engine/integrity.py<br/>Checksum + Archive + Post-Action"]
    Verify --> Done
    Media --> Done
```

More diagrams (source-controlled `.mmd`): [System Context](docs/diagrams/system-context.mmd) · [Engine Pipeline](docs/diagrams/engine-pipeline.mmd) · [Architecture Layers](docs/diagrams/architecture-layers.mmd).

## Project Structure

```text
.github/                GitHub Actions CI (syntax, JS, AST boundaries, pytest) & templates
main.py                 Entry point, single-instance lock, theme & app startup
Start ANIMUSVAULT.bat   One-click Windows launcher
ANIMUSVAULT.spec        PyInstaller build specification
engine/                 Download engine, DB, resolvers, SSRF guard, paths, integrity
ui/                     Fluent Workbench window, dialogs, components, theme, 6-lang i18n
bridge/                 Authenticated WebSocket v2 bridge & Native Messaging host
discovery/              Canonical URL parser, MIME classifier & page discovery strategies
authentication/         DPAPI-encrypted credential & browser session stores
browser_extension/      Manifest V3 Chrome/Edge/Brave companion extension
pyside6_fluent_ui/      Bundled Fluent 2 design token and theme library
assets/                 Branding emblem, app icon, QSS, and SVG icons
installer/              Inno Setup script, version_info.txt, legacy launchers
scripts/                Developer asset generator scripts
tests/                  264 automated pytest tests (isolated local fixtures)
docs/                   Architecture, audit, security, user/developer guides, diagrams
```

## Documentation

Browse the full documentation hub at **[docs/README.md](docs/README.md)**:

- [Target Architecture](docs/architecture/TARGET_ARCHITECTURE.md) · [Competitive Intelligence](COMPETITIVE_INTELLIGENCE.md) · [ADRs](docs/architecture/ADR/)
- [Threat Model](docs/security/THREAT_MODEL.md) · [Security Architecture](docs/security/SECURITY_ARCHITECTURE.md) · [Privacy Policy](docs/security/PRIVACY_POLICY.md)
- [Engineering Roadmap](docs/engineering/ROADMAP.md) · [Implementation Status](docs/engineering/IMPLEMENTATION_STATUS.md) · [Known Limitations](docs/engineering/KNOWN_LIMITATIONS.md)
- [User Guide](docs/user_guide.md) · [Developer Guide](docs/developer_guide.md)
- [Security Architecture](docs/security.md) · [Authentication](docs/authentication.md) · [Web Discovery](docs/web_discovery.md)
- [Reliability Notes (P0)](docs/P0_NOTES.md) · [Troubleshooting](docs/troubleshooting.md)

## Known Limitations & License Status

- **Windows-only features:** DPAPI-encrypted stores, Native Messaging registry setup, and `.bat`/Inno Setup packaging target Windows 10/11.
- **Installer build:** `installer/ANIMUSVAULT.iss` is verified syntactically, but `ISCC.exe` must be installed separately to build `ANIMUSVAULT_Setup.exe`.
- **Large modules (tracked tech debt):** `ui/gui_fluent.py`, `engine/downloader.py`, and `ui/dialogs/settings.py::__init__` remain candidates for incremental decomposition (see [docs/codebase-audit.md](docs/codebase-audit.md)).
- **License:** No explicit open-source `LICENSE` file has been added yet. See [LICENSE_RECOMMENDATION.md](LICENSE_RECOMMENDATION.md) for the dependency license inventory and options awaiting owner authorization.

## Contributing & Security

- Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request (includes boundary rules and required verification commands).
- Review [SECURITY.md](SECURITY.md) for security guarantees and vulnerability reporting guidance.
- See [CHANGELOG.md](CHANGELOG.md) for version history.
