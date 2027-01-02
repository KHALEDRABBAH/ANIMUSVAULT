# Privacy Policy — ANIMUSVAULT

ANIMUSVAULT is **local-first by design**:

- **No mandatory accounts.**
- **No mandatory telemetry or analytics.**
- **No silent outbound calls** other than user-initiated downloads, probes, discovery, RSS checks, or explicit update checks.
- **No external upload of credentials, cookies, or downloaded content.** Credentials and browser sessions stay encrypted under local user-scope OS storage (Windows DPAPI).
- **Least-privilege browser extension.** The extension requests only the permissions required to detect media on active tabs, offer right-click context menu handoff, read cookies strictly for the requested download/SharePoint URL when transferring to the local app, and communicate with localhost / Native Messaging. It does not collect browsing history.
- **Local Resource Library.** Downloaded file metadata, tags, and SHA-256 digests are stored strictly in the local SQLite database inside the user's app-data folder.
