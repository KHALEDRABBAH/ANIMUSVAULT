# ANIMUSVAULT — Architecture

## Package map (current, wired into main.py)

```
downloader.py          DownloadTask — segmented HTTP engine,
                       P0 reliability (range validation, .part resume, segment
                       integrity, recovery, checksums, duplicates, signed-URL
                       refresh, mirror rotation), configurable retries/timeouts,
                       SSRF validator (_validate_url)
transfer_core.py       TaskState, SegmentSpec, shared BandwidthLimiter
download_manager.py    DownloadManager — persistent queue priorities, fair
                       global/per-host limits, scheduler hooks, task lifecycle
app_helpers.py         Pure GUI shell helpers (resource_path, categories,
                       clipboard fingerprint, dark titlebar, URL basename)
video_formats.py       Validated yt-dlp source-format choices and quality preselection
link_resolver.py       URL classification -> engine choice (requests/yt-dlp/
                       playwright), site handlers
browser_handler.py     Playwright extraction (datanodes + generic), lifecycle-safe
site_handlers.py       per-site handlers
sharepoint.py          SharePoint / Stream view-only DASH extraction
scheduler.py           start/stop window + time-based bandwidth schedule
database.py            SQLite persistence + PRAGMA user_version migrations
discovery/             content discovery package
  models.py            DiscoveredResource / DiscoveryResult / ResourceKind / Confidence
  classifier.py        MIME-first classification (extensions are lowest trust)
  input.py             universal input normalization (canonical parser)
  strategies.py        Layer 1 StaticHTML / Layer 2 MediaDOM / Layer 3 Metadata
  browser_strategy.py  Layers 4+5 BrowserDiscovery (network observation + render)
  engine.py            DiscoveryEngine — orchestrator (fetch, caps, dedupe, policy)
authentication/        auth package
  credentials.py       DPAPI-encrypted opt-in credential store + redaction
  browser_session.py   BrowserSession / SessionStore / harvest_browser_session
integrity.py           hashing, checksum normalization, URL redaction
gui_fluent.py          MainWindow (active UI) — wiring, workers, signals
ui_components.py       Backward-compatible re-export barrel for ui/ dialogs & widgets
ui/                    Modular UI package (canonical dialogs & widgets):
  _shared.py           Shared LiveTranslator instance
  components/          speed_graph.py, metric_card.py, segment_map.py, drafts
  dialogs/             settings.py, video_format.py, playlist.py, discovery.py,
                       transfer_prompts.py, torrent_selection.py
tests/                 pytest suite (220 tests, including local HTTP and media-tool fixtures)
```

## One responsibility → one canonical implementation

- URL extraction/detection: ONLY `discovery/input.py` (paste, drop, extension,
  IPC forward in main.py all route through `normalize_input`)
- Resource classification: ONLY `discovery/classifier.py`
- Page analysis orchestration: ONLY `discovery/engine.py`
- Credential storage: ONLY `authentication/credentials.py` (DPAPI)
- Session storage: ONLY `authentication/browser_session.py` (DPAPI)
- URL security validation: ONLY `downloader._validate_url` — injected into the
  discovery engine as `url_validator`; every candidate URL passes it
- Filename sanitization: ONLY `downloader._sanitize_filename`
- Mirror list semantics: Metalink document is the identity evidence
  (same name+checksum per file element)

## Discovery layers (section 6)

| Layer | Status | Where |
|---|---|---|
| 1 static HTML | done | `StaticHTMLStrategy` |
| 2 DOM media | done | `MediaDOMStrategy` |
| 3 metadata | done | `MetadataStrategy` (OpenGraph + JSON-LD) |
| 4 network observation | done | `BrowserDiscoveryStrategy` (response listener) |
| 5 Playwright render | done | `BrowserDiscoveryStrategy` (only when cheap layers find nothing AND caller passes allow_browser) |
| 6 site handlers | existing | site_handlers.SITE_HANDLERS (resolver path) |

Strategies are isolated: a crashing strategy is logged and skipped
(`BaseStrategy._try_run`), never kills the analysis.

## Input flow (section 4)

```
paste / drop / extension link / IPC forward
        ↓
normalize_input()  (discovery/input.py)  — ONE canonical parser
        ↓  shows "Detected: 2 direct url · 1 webpage · 1 magnet"
InputEntry(kind, url, filename, size, expected_checksum, mirrors…)
        ↓ worker thread (never the GUI thread)
metalink entries → tasks WITH checksums + mirrors (P0-E + §12 pipeline)
webpage URLs     → DiscoveryEngine → (auth if needed) → DiscoveryDialog (user selects)
magnet/torrent   → existing aria2 path
everything else  → LinkResolver path (unchanged)
```

## Authentication flow (sections 8-9)

```
discovery detects 401/403 probe or login form
        ↓ (GUI thread via auth_query_requested signal)
AuthPromptDialog: [Open Sign-In] [Use Existing Session] [Enter Credentials]
        ↓
Open Sign-In     → harvest_browser_session() (headful, user types password on
                   the REAL site) → cookies → SessionStore (DPAPI, opt-in)
Use Session      → SessionStore lookup → Cookie header
Enter Credentials→ CredentialStore (DPAPI) or one-shot → HTTP Basic header
        ↓
re-run discovery with cookies → user selects → tasks carry auth headers
```

Invariants (verified by tests): no plaintext at rest, no credentials/cookies
in logs or reprs, browser always closed before returning, stores are separate.

## Metalink / mirrors (section 12)

Metalink `<file>` expands to InputEntry with all `<url>` mirrors (https
preferred), expected size + checksum. Mirrors persist in task metadata and
rotate on retry-exhaustion (`_try_next_mirror`) using a mirror-epoch so
parallel segments share rotations; partial bytes are preserved and range
requests resume on the new mirror. Metalink identity (same name+checksum)
is the required evidence — arbitrary URLs are never combined.

## GUI / core separation (section 24) — migration plan

Current state: gui_fluent.py remains the active shell (helpers extracted to
`app_helpers.py` and `TorrentSelectionDialog` to `ui/dialogs/torrent_selection.py`);
all dialogs and dashboard widgets now live under `ui/dialogs/` and `ui/components/`
with `ui_components.py` kept as a backward-compatible re-export barrel; a modular
`ui/` shell (app_shell, sidebar, topbar, dashboard, drawer) exists as the future
migration target. `ui/components/speed_graph.py` is wired into the main window.
Plan: migrate MainWindow views into `ui/views/` one view at a time, keeping
signals/contracts; AppShell stays a draft until feature parity.

## Tests

`tests/` — 220 passing in the latest full run:
- P0 regression: range_validation (6), segments (7), recovery (5), reresolve (5),
  checksum (5), duplicates (6), scheduler (6)
- input (9), classifier (13), discovery engine (13), strategies (6),
  mirrors (4), credentials (8), auth flows (9), security (10), l10n (5)
- Video formats/dialogs, exact yt-dlp selector routing, missing-FFmpeg handling,
  shared bandwidth allocation, single-stream HTTP, simultaneous transfers,
  and no-Range fallback are covered with representative metadata and local fixtures;
  no live YouTube test.
- conftest: collect_ignore for legacy ad-hoc scripts (real-site experiments);
  isolated DB per test; DOWNLOADER_ALLOW_PRIVATE=1 test-only escape hatch

## Postponed

- backend capability abstraction (FTP/SFTP/WebDAV) — P1
- adaptive segment counts based on measured throughput, latency, and retries — P1
- P2SP range distribution across mirrors — P1
- subtitle selection, audio transcoding (such as MP3), and recurring queue schedules — P1
- download-list import and drag-to-reorder queue rows — P1
- command palette, per-task speed graphs — P1 UI
- full ui/ package migration — incremental
