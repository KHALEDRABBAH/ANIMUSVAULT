# P0 Reliability Release — Developer & User Notes

## What changed (user-facing)

### Resume that never corrupts
The downloader now always writes to a `.part` file first and only moves it to the
final name after the size is verified. When resuming, the server must answer with
`206 Partial Content` and a `Content-Range` that matches exactly what was asked.
If a server ignores the resume request, the download stops safely and your
partial data is kept — a full `200 OK` response is never appended to partial data.

### Segment protection
Multi-part downloads verify every part (existence, size, ordering, no gaps)
before assembling the final file. A failed part no longer deletes the parts that
already succeeded; resuming retries only the missing parts.

### Crash recovery
After a crash, restart, or power loss, the app reconciles the database with what
is actually on disk before resuming. Partial files larger than expected are
treated as corrupt and re-downloaded individually.

### Refreshing expired download links
Signed links (CloudFront-style `Expires`/`Signature` URLs) that expire
mid-download are re-resolved automatically and the download resumes from the
exact byte it stopped at. Not every 403 triggers this — only high-confidence
cases (signature parameters present, or the server explicitly says the request
expired). Refresh attempts are capped at 5 per run. Logs never contain tokens or
query strings.

### Checksum verification
Optional SHA-256 / SHA-1 / MD5 verification. Enter an expected hash when adding
a URL or via right-click → *Set Checksum*. States are honest:
- **Verified** — matches the expected hash
- **Verification failed** — mismatch (file is kept, never auto-deleted)
- **Unverified** — no expected hash was provided

### Duplicate protection
If the target file already exists you choose: **Use Existing File**,
**Download Anyway** (the old file is kept as `.stale`), **Choose Another Name**,
or **Cancel**. Nothing is ever silently overwritten. Without a GUI the default is
a collision-safe rename (`file (1).bin`).

### Bandwidth schedule
Settings → *Bandwidth Schedule*: up to three time windows with their own speed
limits (first match wins; outside all windows the global limit applies).
Midnight-crossing windows (22:00 → 06:00) are supported. The limit is enforced
by the running scheduler thread — it changes live, no restart needed.

### Friendlier statuses
Cards now show plain-language states (Resolving link…, Refreshing download
link…, Verifying file…, Waiting for retry…). Raw details are available via
right-click → *Show Technical Details* (URLs shown there are redacted of query
strings).

## Architecture notes (developer)

- **Schema v1** (`PRAGMA user_version`): new `integrity_records` and
  `resolver_events` tables. `tasks.url` = logical resource identity,
  `tasks.resolved_url` = current transport URL. Old rows had both equal, so
  behavior is unchanged for them.
- **Disk is canonical** for partial progress: `.part` / `.partN` files are the
  source of truth; `reconcile_disk_state()` syncs the DB on load and before
  resume. The legacy `segments` SQL table remains unused by design (documented
  in the P0 audit).
- **SegmentSpec** dataclass carries start/end/expected size; merge re-derives
  the layout and validates it before writing.
- `_validate_range_response()` enforces 206 + exact Content-Range in both
  single and segmented paths.
- Mid-stream network errors (`ChunkedEncodingError` etc.) are retried; note
  `requests` exceptions subclass `OSError`, so disk-error handlers explicitly
  re-raise them.
- Re-resolution flow: `_likely_expired_url()` (high-confidence gate) →
  `_try_refresh_url()` (hook or LinkResolver on `original_url`) → URL passes the
  same SSRF `_validate_url` → resume from preserved bytes. Events recorded via
  `db.record_resolver_event` with redacted details.
- Tests: `tests/` (pytest). Local mock HTTP server with injectable behaviors
  (ignored Range, bad Content-Range, dropped connections, expired tokens,
  per-range failures). No external network. `DOWNLOADER_ALLOW_PRIVATE=1` is a
  test-only escape hatch for the SSRF guard; never set it in production.

## Running the tests

```
python -m pytest tests -q
```

## Postponed (P1+, not implemented)

Dynamic segment splitting, speed graph, protocol abstraction/FTP/SFTP,
HLS/DASH evaluation, Metalink, P2SP multi-source, cloud/MEGA integrations,
RSS, torrent enhancements, Real-Debrid/AllDebrid, HTTP/3, preview mode.
