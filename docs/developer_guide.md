# Developer Guide

## Running

```
python main.py                # app
python -m pytest tests -q     # full suite (local mock servers only)
python tests\test_chrome.py   # legacy real-site experiments (manual, not collected)
```

Test isolation: every test gets a temp SQLite DB; `DOWNLOADER_ALLOW_PRIVATE=1`
is a test-only escape hatch letting mock servers run on 127.0.0.1 — never
set it in production code.

## Architecture

See docs/architecture.md. Key invariants:
- ONE canonical implementation per responsibility (input parsing, URL
  validation, classification, credential storage, filename sanitization)
- GUI thread never blocks: worker threads + queued Signal marshalling
  (`duplicate_query_requested`, `discovery_query_requested`,
  `auth_query_requested` — all follow the query-dict-with-Event pattern)
- adding a feature means adding a strategy/module, not editing the engine

## Adding a discovery strategy

Subclass `discovery.strategies.BaseStrategy`, implement `run(ctx)` using
only `ctx.add_resource / is_allowed / spend_image`, and append it to
`DiscoveryEngine._strategies`. Failures are auto-isolated.

## Adding a cleanup/verification step to downloads

Everything lives in `downloader.DownloadTask`. Order of operations is:
probe → duplicate gate → segmented/single download (strict 206
validation) → verify-and-merge → checksum verification → complete.

The shared `BandwidthLimiter` applies one aggregate cap to requests and
yt-dlp streams. Active aria2 jobs receive a weighted share through aria2's
daemon-wide cap. `DownloadTask` instances also receive the persisted retry,
timeout, segmentation, and connection settings when they are created.

Video format choice logic is isolated in `video_formats.py`; it validates
source format IDs before building yt-dlp selectors. `VideoFormatDialog` keeps
the exact selected selector and output template on the queued task metadata.

## Database migrations

`database.py::_migrate` — add `PRAGMA user_version` steps; never ALTER in
place without a version guard; keep old rows readable.

## GUI separation plan

gui_fluent.py stays the shell. New widgets go to `ui/components/`, dialogs
to `ui_components.py` (migrating to `ui/dialogs/`), views to `ui/views/`.
`ui/app_shell.py` is the future shell — do not delete, do not wire until
feature parity.

## Conventions

- No secrets in logs — use `redact_url()` / `redact_domain()`
- No bare `except:` — handle explicitly or re-raise
- File writes: `.part`/`.tmp` then atomic replace
- Windows paths may contain spaces + non-ASCII (username does) — always
  `-LiteralPath` in PowerShell, quoted strings in batch, `os.path` join
