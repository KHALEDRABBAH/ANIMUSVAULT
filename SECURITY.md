# Security Policy

## Supported Version

| Version | Supported |
|---|---|
| `1.3.x` (`main` branch) | Yes |
| `< 1.3.0` | No |

## Security Controls in This Repository

- **SSRF protection:** All HTTP/HTTPS fetches and manual redirects pass through the single canonical validator `engine.downloader._validate_url`, which blocks private, loopback, link-local, reserved, unspecified, multicast, and IPv4-mapped IPv6 targets.
- **Safe redirect handling:** `allow_redirects=False` is enforced across engine, resolver, discovery, site handlers, and UI probe paths so every redirect hop is re-validated.
- **Local secrets at rest:** Saved credentials and browser sessions are stored in separate Windows DPAPI-encrypted files (`credentials.bin`, `sessions.bin`), with `.corrupt.<timestamp>` backups created before overwriting unreadable stores.
- **Log redaction:** Query strings, access tokens, and signed URLs are redacted before logging (`engine.integrity.redact_url`, `redact_text_urls`).
- **Safe subprocesses:** External tools (`aria2c`, `yt-dlp`, `ffmpeg`) are invoked with argument lists (`shell=False`).
- **Archive safety:** `engine/archive_extractor.py` enforces path-traversal checks plus maximum extracted file count and byte limits.
- **Localhost bridge hardening:** `bridge/extension_bridge.py` and `bridge/bridge_protocol.py` enforce loopback binding, origin checks, HMAC challenge-response authentication (v2), payload limits, and rate limiting.
- **Filename sanitization:** `engine.utils.sanitize_filename` strips path traversal segments and guards against reserved Windows device names.

## Reporting a Vulnerability

Please **do not** open a public issue containing credentials, private URLs, session cookies, or working exploit payloads.

1. Open a private report via GitHub **Security Advisories** if enabled on this repository, or contact the repository maintainer directly.
2. Include the affected component/path, reproduction steps using non-sensitive test URLs, expected vs. actual behavior, and impact.
3. Redact all tokens, cookies, and personal paths from logs and screenshots before sharing.

For deeper threat-model notes, see [docs/security.md](docs/security.md).
