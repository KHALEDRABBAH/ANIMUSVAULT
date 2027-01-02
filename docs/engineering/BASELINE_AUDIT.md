# Baseline Audit (Phase 0)

- **Commit:** `3bdb0d9` (`main`, clean working tree)
- **Date:** 2026-12-28
- **Python runtime:** Python 3.14.2 (global environment with `pytest`)
- **OS:** Windows 11 (PowerShell 5.1)

## Repository Code Footprint

| Layer / Directory | Python Files | Total Lines | Responsibility |
|---|---:|---:|---|
| `engine/` | 27 | 7,981 | Transfers, DB, resolvers, SSRF guard, media/archive tools, `engine/paths.py` |
| `discovery/` | 7 | 1,434 | Canonical URL normalization, MIME classification, HTML/browser discovery |
| `authentication/` | 3 | 533 | Windows DPAPI credential & browser session stores |
| `bridge/` | 7 | 1,083 | Challenge-response WS bridge, Native Messaging, REST API, MCP server |
| `ui/` | 26 | 7,624 | PySide6 Fluent Workbench, dialogs, cards, components, 6-language i18n |
| `tests/` | 45 | 4,446 | Automated unit & integration test suite |

## Verified Runtime Dependencies
- **Installed:** `PySide6 6.11.2`, `requests 2.33.1`, `httpx 0.28.1`, `aiohttp 3.14.3`, `fastapi 0.141.1`, `uvicorn 0.53.0`, `websockets 16.0`, `psutil 7.2.2`, `yt_dlp`, `yt_dlp_ejs`, `imageio_ffmpeg 0.6.0`, `beautifulsoup4`, `cloudscraper`, `playwright`.
- **CLI tools present:** `node.exe`, `ffmpeg.exe`, `yt-dlp.exe`.
- **Optional (not installed locally):** `curl_cffi`, `gallery_dl`, `faster_whisper`, `whisper`, `paramiko`, `deno`, `N_m3u8DL-RE`, `ISCC.exe` (Inno Setup 6).

## Architecture Boundary Baseline
- Lower layers (`engine/`, `authentication/`, `discovery/`, `bridge/`) → `ui/`: **0 violations** (enforced by `.github/workflows/ci.yml`).
- `engine/` → `bridge/`: **0 violations**.
- Canonical SSRF guard: `engine/downloader.py:_validate_url` with `allow_redirects=False` and per-hop redirect revalidation.
- App-data root resolver: `engine/paths.py:resolve_app_data_dir`.
