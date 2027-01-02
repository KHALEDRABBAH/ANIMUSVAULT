# Security Architecture — ANIMUSVAULT

## Defense-in-Depth Control Map

| Control | Canonical Implementation |
|---|---|
| SSRF validation | `engine/downloader.py:_validate_url` (no `allow_redirects=True` anywhere in production HTTP paths) |
| Filename & path containment | `engine/utils.py:sanitize_filename`, `DownloadTask.filepath`, `engine/plugins.py:_contained_entry_path` |
| HTTP validator integrity | `engine/downloader.py:_record_validators` + `If-Range` handling in `_download_segment` |
| Secret storage | `authentication/storage.py` (`WindowsDPAPIBackend` / `UnsupportedPlatformBackend`), `authentication/credentials.py`, `authentication/browser_session.py` |
| Log redaction | `engine/utils.py:redact_url`, `redact_text_urls`, `authentication/credentials.py:redact_domain` |
| Browser bridge & IPC auth | `bridge/bridge_protocol.py` (HMAC-SHA256 v2 mutual challenge-response), `bridge/extension_bridge.py` (`control` verb requires empty `Origin`), `bridge/ipc_client.py` |
| REST API security | `bridge/rest_api.py` (Bearer `hmac.compare_digest`, `_RateLimiter`, explicit localhost CORS, safe DOM Mobile UI) |
| MCP input validation | `bridge/mcp_server.py` (required schema checks, `-32602`, `_validate_url`) |
| Plugin isolation | `engine/plugins.py` (`PluginManifest`, permission allowlist, SHA-256 check, atomic install, `python -I` subprocess, scrubbed env, timeout, stdout cap) + `engine/link_resolver.py` (legacy in-process plugins default-DENY) |
| Safe media invocation | `engine/media_processor.py` (`shell=False`, codec/bitrate regex allowlist, symlink & in-place overwrite rejection, cooperative cancel) |
| Safe workflow conditions | `engine/workflows.py:evaluate_condition` (no `eval()`) |
| Architecture boundary enforcement | `.github/workflows/ci.yml` AST check (0 lower→`ui/`, 0 `engine`→`bridge`) |
