# Troubleshooting

## An extraction stops with "server ignored the resume request"

The server answered `200 OK` instead of `206 Partial Content` for a resume.
Your partial data was preserved. Delete the entry and re-add, or just retry —
if the server doesn't support resume the download restarts cleanly.

## "Verification failed"

The downloaded file's checksum doesn't match the expected one. The file is
kept (never auto-deleted). Compare sizes; if you got it from a mirror,
try another one.

## Signed URL expired and refresh failed

The page that generated the link must be re-visited. Your partial download
is preserved — re-add the original page URL and the download resumes.

## Webpage analysis finds nothing

- The page may load content only via JavaScript — retry and allow browser
  analysis when prompted, or
- the resources may be behind sign-in (see the sign-in prompt), or
- the site may block automated requests.

## Magnet/torrent doesn't start

aria2 must be available (bundled `bin\`). Check Diagnostics (Help →
Diagnostics) for its status.

## Downloads from one site are waiting

Settings has a separate **Concurrent downloads per site** limit. Lower it to
reduce load on a host, or raise it when the server allows more simultaneous
files. Files from other hosts can continue while one host is at its limit.

## Settings dialog too small / huge

The dialog scrolls and is capped at 80% of screen height; it can be resized
down to 560×380.

## App won't start a second instance

Single instance is enforced via a lock file; new URLs are forwarded to the
running instance automatically.

## Logs

`%APPDATA%\ANIMUSVAULT\logs\downloader.log` (rotating, 5 MB × 3).
Existing installations may continue writing logs to their original folder.
Logs never contain passwords, cookies, tokens or signed URLs.

## Database

The SQLite database is stored in `nexload.db` beside the application module and
uses WAL mode. Schema migrations run automatically via PRAGMA user_version.
