# Contributing to ANIMUSVAULT

Thank you for helping improve ANIMUSVAULT. Before submitting changes, please follow the repository engineering rules documented in [AGENTS.md](AGENTS.md).

## Local Development Setup

```powershell
git clone https://github.com/KHALEDRABBAH/assaclimi-downloader.git
cd assaclimi-downloader
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt pytest
python main.py
```

## Architecture Boundaries (Required)

- Lower layers (`engine/`, `authentication/`, `discovery/`, `bridge/`) **must not** import from `ui/`.
- `engine/` **must not** import from `bridge/`.
- App-data path resolution lives only in `engine/paths.py`.
- SSRF validation lives only in `engine/downloader.py:_validate_url` — never bypass redirect checks or pass `allow_redirects=True`.
- Never commit secrets, personal URLs, tokens, `*.db*`, `logs/`, `.bridge_info`, `credentials.bin`, `sessions.bin`, `.venv/`, `build/`, or `dist/`.

## Verification Checklist Before Opening a PR

Run all checks from the repository root:

```powershell
# 1. Automated test suite (uses isolated local DB & mock HTTP servers)
python -m pytest tests -q --tb=short

# 2. Browser extension JS syntax (if browser_extension/*.js changed)
node --check browser_extension/background.js
node --check browser_extension/popup.js
node --check browser_extension/media_sniffer.js
node --check browser_extension/youtube_content.js
```

CI (`.github/workflows/ci.yml`) also validates Python AST syntax, `browser_extension/manifest.json`, and architecture dependency boundaries.

## Keeping Metadata Aligned

When changing the release version or module layout, update:
- `engine/paths.py` (`APP_VERSION`)
- `installer/ANIMUSVAULT.iss` (`MyAppVersion`)
- `installer/version_info.txt`
- `browser_extension/manifest.json`
- `ANIMUSVAULT.spec` (if modules or data files are added/moved)
- `docs/architecture.md` and `README.md` (if structure or contracts change)
