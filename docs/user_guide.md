# ANIMUSVAULT — Field Guide

**EXTRACT ANYTHING. LEAVE NO TRACE.**

ANIMUSVAULT resolves video, audio, image, playlist, document, archive, torrent,
and direct-file targets into clear, controllable extraction contracts.

## Start an extraction

Choose **New Extraction** or drag links onto the window. Paste one target per
line, or paste text containing several links. ANIMUSVAULT identifies direct
files, media, playlists, webpages, magnets, torrents, and Metalinks.
Use **Load File / Torrent** in the dialog to import a UTF-8 text list, torrent,
or Metalink container; imported local files are capped at 5 MiB.

- **Media and playlists** are resolved through the installed media extractor.
- **Videos** show a source-specific format chooser before queueing. It lists
  available resolutions and stream details; a saved quality preference only
  preselects a matching format. Separate video/audio streams require FFmpeg.
- **Playlists** open a video picker. Selected videos are added to one folder
  named after the playlist, and each filename keeps its original playlist
  position (for example, selecting items 1 and 20 produces `01 - …` and
  `20 - …`).
  Choose the actual format for each selected video. Playlist numbers stay tied
  to the source playlist even when you select only some entries.
- **Webpage targets** open **Target Intel**, which lists extractable videos,
  documents, images, archives, and their sizes. Filter the list, select the
  items you want, then choose **Extract Selected**.
- **Magnets and torrent files** use the torrent engine and its file-selection
  dialog.
- **Metalinks** expand into files with checksums and verified mirrors. The
  extracted files are checked automatically and can switch mirrors if one
  fails.
- An optional expected checksum (SHA-256, SHA-1, or MD5) verifies a single
  extracted file. The contract shows Verified, Verification failed, or
  Unverified.

Nothing is extracted from a webpage until you select its resources.

## Sign-in targets

When a target requires authentication, ANIMUSVAULT offers three choices:

1. **Open Sign-In Page** — a browser opens for you to sign in. The session is
   captured and encrypted only if you choose to keep it.
2. **Use Existing Browser Session** — reuse a session you previously saved.
3. **Enter Credentials** — used for HTTP Basic authentication; Windows DPAPI
   encrypts credentials only when you select **Remember**.

Passwords are never stored in plain text or written to logs.

## Manage contracts

- Pause, resume, stop, retry, or remove a contract from its card or context
  menu. Segmented transfers show which parts are active, complete, or failed.
- Expiring links refresh automatically and resume from the last verified byte.
- If a file already exists, choose Use Existing, Extract Anyway (the old file
  is kept as a `.stale` backup), Choose Another Name, or Cancel. Files are never
  silently overwritten.
- Completed files are available from the **Vault** by opening their location.

## Settings

Choose **Balanced** or **Maximum throughput** from the dashboard, or choose
**Custom** in Settings. Maximum throughput uses up to 6 simultaneous downloads
and 16 connections per file, with up to 6 files from the same source host.
Balanced uses 3 simultaneous downloads and 4 connections per file, with up to
3 files from one host. In Custom mode, set a separate per-host file limit to
avoid overloading one site while other sites continue downloading. These are
concurrency presets; actual speed still depends on the server and your
connection. Custom also controls segmented downloads, retries, and connection
timeouts. The global cap is shared across HTTP, yt-dlp, and aria2;
limits are in KiB/s (1 KiB/s = 1024 bytes/s), with 0 meaning unlimited.

You can also set time windows, category folders, browser-bridge access,
copied-link detection, and interface language. These settings apply live where
possible. When copied-link detection
is enabled, copying supported links shows an in-app prompt; choose **Add to
queue** to add them. The prompt never starts a download by itself.

Right-click one or more queued files to set **Normal**, **High**, or **Urgent**
priority. Higher-priority queued files start first; the choice survives an app
restart. Per-site limits still apply, so a busy source cannot occupy every
download slot.

## Browser integration

1. Keep ANIMUSVAULT open and open `chrome://extensions` in Chrome (or
   `edge://extensions` in Edge).
2. Turn on **Developer mode**, choose **Load unpacked**, and select the
   `browser_extension` folder shipped beside ANIMUSVAULT.
3. Open the extension popup. Copy the token from **ANIMUSVAULT → Settings →
   Browser Bridge**, paste it into the popup, then choose **Test connection**
   and **Save settings**.
4. Reload any YouTube tab that was already open. A **تحميل الفيديو** button
   appears on supported video pages. Clicking it starts the download in
   ANIMUSVAULT. With browser routing enabled, regular Chrome downloads are
   handed to ANIMUSVAULT too; if the app is unavailable, Chrome resumes its
   original download.

## Command line

`ANIMUSVAULT.exe <url|magnet|file.torrent>` forwards targets to an open
ANIMUSVAULT window.

## Troubleshooting

See [Troubleshooting](troubleshooting.md), or open **Help & Intel** in the app.

For full YouTube support, the packaged build includes `yt-dlp-ejs` and FFmpeg
data. A supported JavaScript runtime such as Node.js is still required and is
not bundled with the application.
