# Security

## Network policy (one canonical implementation)

`downloader._validate_url` is the ONLY URL gate:
- http/https only (plus `magnet:` and local `.torrent` files for the torrent path)
- hostname resolved via getaddrinfo; private/loopback/link-local/reserved
  IPs blocked (SSRF) — including public-looking names that resolve to
  private IPs (DNS rebinding)
- injected into the discovery engine; every discovered/observed URL passes it
- test-only escape hatch `DOWNLOADER_ALLOW_PRIVATE=1` (never set in production)

## Discovery scope (not an SSRF engine)

- one page per analysis, no crawling
- same-site links by default; external links need `download` attribute or
  structured-metadata endorsement
- browser strategy observes only requests made by the user-requested page
- hard caps: 300 resources / 80 images / 2 MB HTML / 12 HEAD probes / 200
  observed responses

## Filesystem

- `_sanitize_filename`: path traversal stripped, reserved device names
  renamed, length capped — for BOTH the URL-derived and user-supplied names
- `.part` staging: never writes directly to the final path
- pre-existing files: never overwritten silently (duplicate dialog; explicit
  "Download Anyway" keeps the old file as `.stale`)
- write-then-replace for credential/session stores and final downloads

## Secrets

- DPAPI encryption for credentials + sessions (opt-in persistence)
- `redact_url()` strips query strings (signed URLs) before logging
- `redact_domain()` / `BrowserSession.summary()` are the only log-safe forms
- no headers (Authorization/Cookie) are ever logged (audited by grep + tests)

## Subprocess safety

- aria2/yt-dlp invoked with argument lists (no shell=True, no os.system)
- IPC token for the WebSocket bridge: generated per-install secret, checked
  on every message

## Known limitations (documented, not hidden)

- re-resolution of expired signed URLs re-validates through the same policy
  but cannot prove the new URL serves the identical resource — checksums
  (when provided) are the definitive check
- browser extraction for file-host sites is inherently site-specific;
  handlers may break when sites change
