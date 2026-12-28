# ANIMUSVAULT — Repository Showcase Plan

> Prepared with `github-showcase-orchestrator` against commit `e697dfa`.

## 1. Archetype & Reader Journey
- **Primary archetype:** Windows desktop application (Python + PySide6 Fluent UI)
- **Secondary archetype:** Browser extension companion (Manifest V3)
- **Visitor goal:** Understand what ANIMUSVAULT does in 5 seconds, preview the real interface, trust its security/architecture boundaries, copy-paste a working Quickstart, and inspect tests/internals.

## 2. Evidence Inventory

| Claim / Artifact | Status | Evidence |
|---|---|---|
| Segmented HTTP/HTTPS engine (`206`, `Content-Range`, `.part`, dynamic splitting, recovery) | `verified` | `engine/downloader.py`, `tests/test_range_validation.py`, `tests/test_segments.py`, `tests/test_recovery.py` |
| Video quality/audio/subtitles + start/end clip trimming via `yt-dlp` + FFmpeg | `verified` | `engine/video_formats.py`, `ui/dialogs/video_format.py`, `tests/test_video_clip.py`, `tests/test_video_dialog.py` |
| Torrent & magnet engine via `aria2` RPC (loopback-only, SHA-256 binary verify) | `verified` | `engine/aria2_engine.py`, `tests/test_aria2.py` |
| SharePoint Stream / view-only DASH session handoff | `verified` | `engine/sharepoint.py`, `ui/gui_fluent.py` |
| DPAPI-encrypted credential & session stores | `verified` | `authentication/credentials.py`, `authentication/browser_session.py`, `tests/test_credentials.py` |
| Authenticated localhost WebSocket bridge v2 (HMAC challenge-response) + Native Host | `verified` | `bridge/bridge_protocol.py`, `bridge/extension_bridge.py`, `bridge/native_host.py`, `tests/test_extension_bridge.py` |
| Strict DAG architecture (0 lower-layer → `ui/` violations) | `verified` | Automated AST boundary check in `.github/workflows/ci.yml` |
| Automated pytest suite | `verified` | `220 passed in 52.16s` (isolated local DB & mock HTTP servers) |
| PyInstaller Windows desktop bundle | `verified` | `ANIMUSVAULT.spec` → `dist/ANIMUSVAULT/ANIMUSVAULT.exe` (`14.3 MB`, smoke-tested) |
| Inno Setup installer (`.exe` setup) | `partially verified` | `installer/ANIMUSVAULT.iss` ready; `ISCC.exe` not installed locally |
| Open-source LICENSE | `unknown` | No license file exists yet — explicitly flagged for maintainer decision |

## 3. Showcase Artifacts
- Real screenshots (isolated DB + synthetic demo tasks):
  - `docs/assets/01-overview.png` — Main Fluent Workbench dashboard
  - `docs/assets/02-video-format-dialog.png` — Format, audio, subtitle, and clip-trim dialog
  - `docs/assets/03-settings-dialog.png` — Settings, concurrency profiles, and browser bridge
- Source-controlled Mermaid diagrams:
  - `docs/diagrams/system-context.mmd`
  - `docs/diagrams/engine-pipeline.mmd`
  - `docs/diagrams/architecture-layers.mmd`
- Documentation & GitHub readiness:
  - Visual-first `README.md` landing page
  - `docs/README.md` navigable hub
  - `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`
  - `.github/ISSUE_TEMPLATE/{bug_report,feature_request}.yml`
  - `.github/PULL_REQUEST_TEMPLATE.md`
