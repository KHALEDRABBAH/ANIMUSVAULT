# ANIMUSVAULT — Codebase Discovery & Architecture Audit

> Generated using the `codebase-discovery-audit`, `repository-structure-and-boundaries`, and `solid-and-design-principles` skills against commit `b4f007b` (and updated with the immediate P1/P2 fixes).

## 1. Architecture Map (As-Built)

| Area | Entry points | Owns | Depends on | Status |
|---|---|---|---|---|
| Root / Bootstrap | `main.py`, `ANIMUSVAULT.spec`, `Start ANIMUSVAULT.bat` | Single-instance lock, logging, theme init, app startup, PyInstaller packaging | `engine`, `bridge`, `ui`, `pyside6_fluent_ui` | Clean |
| `engine/` | `downloader.py`, `download_manager.py`, `transfer_core.py`, `paths.py` | Segmented HTTP engine, SSRF validator, queue scheduler, SQLite DB, aria2, yt-dlp formats, SharePoint probe, archive extraction, integrity, post-actions, app-data paths | stdlib, third-party, lazy `authentication` | Clean (P1 fixed) |
| `authentication/` | `credentials.py`, `browser_session.py` | DPAPI-encrypted opt-in credential & browser session stores | `engine.paths` | Clean (P1 fixed) |
| `discovery/` | `engine.py`, `input.py`, `classifier.py`, `strategies.py`, `browser_strategy.py` | Canonical input parser, MIME classifier, multi-layer page discovery | `engine` | Clean |
| `bridge/` | `extension_bridge.py`, `bridge_protocol.py`, `native_messaging.py`, `native_host.py` | Authenticated localhost WebSocket bridge (v2 HMAC) & Chrome/Edge Native Messaging host | `engine.paths` | Clean (P1 fixed) |
| `ui/` | `gui_fluent.py`, `ui_components.py`, `app_brand.py`, `dialogs/`, `components/` | PySide6 Fluent Workbench UI, dialogs, widgets, theme overrides, 6-language i18n | `engine`, `authentication`, `discovery`, `bridge`, `pyside6_fluent_ui` | Functional; large `gui_fluent.py` |
| `browser_extension/` | `manifest.json`, `background.js`, `popup.js`, `media_sniffer.js` | Manifest V3 Chrome/Edge companion extension | `bridge` localhost protocol | Validated |
| `tests/` | `conftest.py`, 220 automated pytest cases | Regression, security, SSRF, P0 range/segment/recovery/checksum, l10n, UI dialog tests | All packages | 220/220 green |

## 2. Dependency Direction Diagram

```mermaid
flowchart TD
    Main["main.py"] --> UI["ui/"]
    Main --> Bridge["bridge/"]
    Main --> Engine["engine/"]
    UI --> Auth["authentication/"]
    UI --> Discovery["discovery/"]
    UI --> Bridge
    UI --> Engine
    Auth --> Engine
    Discovery --> Engine
    Bridge --> Engine
```

## 3. Health Assessment (0–5, Evidence-Based)

| Dimension | Score | Evidence |
|---|---|---|
| Architecture clarity & boundaries | **4.5 / 5** | Clean domain folders (`engine/`, `ui/`, `bridge/`, `discovery/`, `authentication/`, `assets/`, `installer/`, `scripts/`); **0** upward `-> ui` violations after extracting `engine/paths.py`. |
| Cohesion / coupling | **3.5 / 5** | `ui_components.py` and `_resolve_and_add` cleanly split; remaining large units: `ui/gui_fluent.py` (2,779L), `engine/downloader.py` (2,174L), `ui/dialogs/settings.py::__init__` (493L). |
| Test confidence | **4.5 / 5** | 220/220 passing locally against isolated SQLite DBs & local HTTP fixtures; no live-network flakiness. |
| Data integrity & migrations | **4.0 / 5** | SQLite WAL + `PRAGMA user_version` migrations + DPAPI stores + `.corrupt.<ts>` backups + atomic `.part` finalization. |
| Security posture | **4.5 / 5** | Single `_validate_url()` SSRF guard (blocks IPv4-mapped/unspecified/multicast), `allow_redirects=False` everywhere, HMAC bridge v2, URL redaction, Zip-Bomb limits, `shell=False`. |
| Operational readiness | **3.5 / 5** | GitHub Actions CI + PyInstaller build verified; Inno Setup (`ISCC.exe`) not installed locally; `APP_VERSION` synced to `1.3.0`. |
| Documentation accuracy | **4.5 / 5** | `README.md`, `docs/architecture.md`, `AGENTS.md`, and this audit match current tree and test count. |

## 4. Issue Register

| ID | Severity | Status | Evidence (Path / Symbol) | Finding | Fix / Next Step |
|---|---|---|---|---|---|
| AUD-01 | **P1** | **Fixed** | `authentication/*.py`, `bridge/*.py`, `engine/{aria2_engine,database}.py` → `ui/app_brand.py:resolve_app_data_dir` | 7 illegal upward dependencies forced lower layers (and standalone `bridge/native_host.py`) to import `ui.app_brand`, pulling in `pyside6_fluent_ui` just to compute a data path. | Extracted pure-stdlib `engine/paths.py`; re-exported from `ui/app_brand.py`; updated all 7 imports & `ANIMUSVAULT.spec`. Result: **0 boundary violations**. |
| AUD-02 | **P2** | **Fixed** | `ui/app_brand.py:APP_VERSION`, `installer/version_info.txt` vs `installer/ANIMUSVAULT.iss` & `browser_extension/manifest.json` | App version was stale (`"1.0.0"`) while installer & extension declare `"1.3.0"`. | Aligned `APP_VERSION = "1.3.0"` in `engine/paths.py` and `1.3.0.0` in `installer/version_info.txt`. |
| AUD-03 | **P2** | Open | `ui/gui_fluent.py` (2,779L; `_build_ui` 387L), `ui/dialogs/settings.py::__init__` (493L) | Large UI construction methods increase review/edit friction. | Extract per-tab builder methods in `SettingsDialog` and per-section builders (`_build_sidebar`, `_build_header`, `_build_contracts_view`) in `MainWindow`. |
| AUD-04 | **P2** | Open | `engine/downloader.py` (2,174L; `_run_ytdlp` 227L, `_download_segment` 176L, `_run_aria2` 145L) | Single `DownloadTask` class houses 3 distinct transport backends (`requests`, `yt-dlp`, `aria2`). | Optionally split transport runners into `engine/runners/` (`http_runner.py`, `ytdlp_runner.py`, `aria2_runner.py`) with shared progress callbacks. |
| AUD-05 | **P3** | Open | `ui/components/{drawer,segment_strip,sidebar,status_pill,topbar}.py`, `ui/dialogs/add_download.py` | Unused future-migration draft widgets exist alongside active `ui/gui_fluent.py` shell. | Either wire them incrementally into `MainWindow` views or archive/remove once target shell decision is finalized. |
| AUD-06 | **P3** | **Fixed** | `.github/workflows/ci.yml` | CI did not enforce architecture dependency boundaries automatically. | Added automated AST boundary check rejecting lower-layer → `ui` and `engine` → `bridge` imports. |

## 5. Recommended Next Steps (Sequenced)
1. *(Low-risk, high value)* Add the automated boundary-direction check into `.github/workflows/ci.yml` (**AUD-06**).
2. Decompose `SettingsDialog.__init__` into tab builder methods (**AUD-03**).
3. Gradually extract `yt-dlp` and `aria2` runners out of `engine/downloader.py` when adding new backend features (**AUD-04**).
4. Decide whether to wire or prune unused `ui/` draft components (**AUD-05**).
