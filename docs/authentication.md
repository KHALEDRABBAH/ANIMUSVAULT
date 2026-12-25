# Authentication

## Supported workflows (all user-authorized)

1. **Open Isolated Sign-In Window** — a headful browser window opens at the
   site. You sign in yourself (the app never sees your password). When the
   session cookies stabilize, the browser closes and the session is captured.
2. **Open in Default Browser** (SharePoint) — sign in in your usual browser,
   then click **Send current SharePoint session** in the ANIMUSVAULT extension
   popup on the recording page. The extension sends the current tenant's
   cookies only after that explicit click.
3. **Use Existing Browser Session** — reuse a previously captured session.
4. **Enter Credentials** — for HTTP Basic authentication. Stored only if you
   explicitly tick *Remember*, encrypted with Windows DPAPI.

## Storage

- Credentials: `%LOCALAPPDATA%\ANIMUSVAULT\credentials.bin` (DPAPI)
- Sessions: `%LOCALAPPDATA%\ANIMUSVAULT\sessions.bin` (DPAPI)
- Existing installations keep using their existing encrypted store so saved
  sign-ins remain available after the product rename.
- Both are opt-in, write-then-replace, and unreadable outside your Windows
  account (verified by tests: raw files contain no plaintext).

## Guarantees

- Passwords/cookies never appear in logs (only `<redacted>` summaries)
- Never in URLs, never passed through shell commands
- Not in exception text or repr() output
- In-memory copies wiped after use (`Credential.wipe()`)
- The browser is ALWAYS closed before results are returned — downloads
  never depend on a browser page staying open

## Session expiry

If a task fails mid-download with an authentication error, stop and restart
it — you'll be prompted to sign in again. Partial data is preserved and the
download resumes from where it stopped.
