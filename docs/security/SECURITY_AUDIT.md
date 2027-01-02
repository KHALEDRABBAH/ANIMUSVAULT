# Security Audit Report

- **Date:** 2026-12-28
- **Scope:** Full Master Directive implementation (Phases 0–16)

## Controls Audited & Covered by Automated Tests
1. **SSRF guard** rejected private/loopback/file schemes across `IntelligentAcquisitionRouter`, `ResourceGraph`, `REST /api/v1/resolve|inspect|discover|tasks`, and `MCP resolve_url|inspect_resource|create_download`.
2. **If-Range stale resume safety** verified against a local HTTP mock server returning `200 OK` on changed ETag.
3. **Plugin security** verified: path traversal rejected, SHA-256 mismatch rejected, invalid permission rejected, subprocess execution isolated with scrubbed env (`SECRET_TOKEN` not visible to plugin) and timeout enforced.
4. **Workflow security** verified: unsupported actions rejected; `when` condition evaluator contains zero `eval()`/`exec()`.
5. **REST API security** verified: missing/wrong Bearer returns `401`, rate limiter returns `429` with `Retry-After`, CORS restricts origins to localhost.
6. **Media subprocess safety** verified: `shell=False` and codec/bitrate regex validation.
7. **Auth storage safety** verified: Windows DPAPI round-trip works; `UnsupportedPlatformBackend` refuses plaintext persistence.

## Residual Risks (Honest Disclosure)
- Subprocess plugin isolation (`python -I`) does **not** restrict filesystem or network syscalls at the OS kernel level. Users should only install plugins from trusted authors.
- Same-user local processes on Windows can access DPAPI-encrypted stores and `.bridge_info`.
- DNS rebinding remains theoretically possible in the microsecond window between `_validate_url` DNS check and socket connect.
- Release binaries are unsigned unless the owner supplies a code-signing certificate.
