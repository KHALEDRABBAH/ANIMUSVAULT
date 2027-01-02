# LICENSE_RECOMMENDATION.md

> **Owner Action Required:** No `LICENSE` file has been created or modified automatically. Selecting a legal license for ANIMUSVAULT requires explicit authorization from the repository owner (`KHALEDRABBAH`).

---

## 1. Current Dependency License Inventory

| Dependency | Version / Role | License | Linking / Usage Mode | Distribution Implication |
|---|---|---|---|---|
| **PySide6** | `6.11.2` (Desktop UI) | **LGPL-3.0-only** | Imported dynamically / bundled via PyInstaller | Requires keeping users able to relink/replace LGPL library (standard PyInstaller onedir satisfies practical dynamic replacement better than onefile) and preserving LGPL notices |
| **requests** | `2.33.1` (HTTP) | **Apache-2.0** | Python import | Permissive; requires preserving copyright & NOTICE |
| **httpx** | `0.28.1` (HTTP) | **BSD-3-Clause** | Python import | Permissive |
| **aiohttp** | `3.14.3` (async HTTP) | **Apache-2.0** | Python import | Permissive |
| **FastAPI** | `0.141.1` (REST API) | **MIT** | Python import | Permissive |
| **Uvicorn** | `0.53.0` (ASGI server) | **BSD-3-Clause** | Python import | Permissive |
| **websockets** | `16.0` (Bridge WS) | **BSD-3-Clause** | Python import | Permissive |
| **psutil** | `7.2.2` (system stats) | **BSD-3-Clause** | Python import | Permissive |
| **yt-dlp** | Core media extractor | **Unlicense** | Python import / CLI | Public domain dedication |
| **yt-dlp-ejs** | JS challenge solver | **Unlicense** | Bundled JS assets | Public domain dedication |
| **beautifulsoup4** | HTML discovery | **MIT** | Python import | Permissive |
| **cloudscraper** | Anti-bot HTTP helper | **MIT** | Python import | Permissive |
| **imageio-ffmpeg** | Bundled FFmpeg binary wrapper | **BSD-2-Clause** (wrapper) / **LGPL or GPL** (binary) | Subprocess execution | **Verify bundled FFmpeg build flags (`ffmpeg -L`):** GPL builds trigger GPL obligations if redistributed inside the installer |
| **playwright** | Optional browser discovery | **Apache-2.0** | Python import (optional) | Permissive |
| **aria2c** | External torrent engine (not bundled) | **GPL-2.0-or-later** | Subprocess JSON-RPC | Safe when user-installed/invoked as a separate executable over RPC; verify notices if ever bundled |

---

## 2. Candidate Project Licenses

| License | Compatibility with Current Stack | Pros | Trade-offs / Risks |
|---|---|---|---|
| **GPL-3.0-or-later** (Recommended for open-source desktop apps bundling GPL FFmpeg) | **High** — cleanly compatible with LGPL-3.0 (PySide6), GPL binaries (if bundled FFmpeg is GPL), Apache-2.0, MIT, BSD, Unlicense | Prevents proprietary forks; zero ambiguity when shipping PyInstaller `onedir` bundles containing GPL-compiled `ffmpeg.exe` | Commercial/proprietary reuse requires separate dual-licensing from owner |
| **Apache-2.0** | **Medium-High** — compatible with LGPL-3.0 dynamic linking (NOT compatible with GPL-2.0-only binaries) | Strong contributor patent grant; enterprise-friendly; permissive | Must ensure any bundled FFmpeg binary is **LGPL-only** (not GPL) and PyInstaller bundle respects LGPL-3.0 relinking/notices |
| **MIT** | **Medium** — simple permissive terms | Minimal friction, widely understood | No explicit patent grant; same LGPL/GPL bundled-binary caveat as Apache-2.0 |

---

## 3. Recommended Decision Steps for Owner

1. Run `ffmpeg -version` and `ffmpeg -L` on the exact binary bundled via `imageio-ffmpeg` before publishing installers.
2. Decide between **GPL-3.0-or-later** (simplest compliance for bundled GPL binaries + open-source protection) or **Apache-2.0** (if permissive adoption + LGPL-only FFmpeg is preferred).
3. Once decided, authorize adding the chosen `LICENSE` file and corresponding third-party `NOTICES.md` attribution file.
