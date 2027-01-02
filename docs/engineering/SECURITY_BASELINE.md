# Security Baseline (Phase 0 — `3bdb0d9`)

- **SSRF Defense:** Canonical validation in `engine/downloader.py:_validate_url` checks scheme (`http`/`https` only), resolves DNS, blocks loopback/private/link-local/multicast/reserved/IPv4-mapped-IPv6 ranges, and enforces `allow_redirects=False` with per-hop revalidation.
- **XSS Defense:** `bridge/rest_api.py` Mobile Web UI uses safe DOM APIs (`createElement`/`textContent`/`replaceChildren`) instead of `innerHTML`.
- **Bridge Authentication:** `bridge/bridge_protocol.py` uses HMAC-SHA256 challenge-response protocol v2 so clients verify the server before sending tokens, URLs, or cookies.
- **REST API Authentication:** Bearer token verified via `hmac.compare_digest`, bound to `127.0.0.1` by default.
- **Credential Storage:** Windows DPAPI (`CryptProtectData`/`CryptUnprotectData`, user scope) under `%LOCALAPPDATA%\ANIMUSVAULT\`. Refuses plaintext fallback on non-Windows.
- **Archive Safety:** `engine/archive_extractor.py` checks path traversal, symlinks, and expansion ratios.
- **Subprocess Safety:** `yt-dlp`, `ffmpeg`, and `aria2c` are invoked with argument arrays (`shell=False`).
- **Known Gaps at Baseline:** No REST rate limiting, no explicit CORS policy, no plugin manifest/SHA-256/subprocess isolation, no formal `THREAT_MODEL.md`.
