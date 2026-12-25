# Web Content Discovery

## What it does

Paste a webpage URL and the app analyzes the page, then shows every
downloadable resource it found. You select what to download — the app never
silently downloads everything.

## How analysis works (cheap → expensive)

1. **Static HTML** — `<a>` links (external links only with explicit
   download intent)
2. **DOM structure** — `<video>`, `<audio>`, `<source>`, `<img>`, `<iframe>`
3. **Structured metadata** — OpenGraph (og:video/audio/image) and JSON-LD
   (VideoObject contentUrl/contentSize)
4. **Browser-assisted** — only when the cheap layers find nothing: the page
   is rendered in headless Chromium and its network traffic is observed
   (requires Allow browser analysis; Playwright)

Every candidate URL passes the same SSRF security policy as normal
downloads (private/localhost IPs blocked). Only same-site links by default.

## Classification

MIME type (server headers/metadata) beats file extension:
`video.mp4` served as `application/zip` is classified as an archive.
Confidence levels: high (MIME), medium (structured metadata), low
(extension only), none.

## The selection dialog

- Columns: name, type, size (probed via bounded HEAD when unknown),
  source domain, discovery method
- Select All / None / by category (Videos, Documents, …)
- Search filter across name/type/domain
- Details pane explains WHY each resource was classified
- Navigation links/embeds are listed but never pre-selected

## Limits (anti-abuse)

300 resources max, 80 images max, 2 MB HTML parse cap, 12 HEAD probes,
one page per analysis (no crawling).

## Authentication

If probes return 401/403 or the page has a login form, a sign-in prompt
appears (see docs/AUTHENTICATION.md). After sign-in the page is re-analyzed
with your session.
