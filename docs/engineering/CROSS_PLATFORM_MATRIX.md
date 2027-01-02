# Cross-Platform Capability Matrix

> **Honest Status:** Only **Windows 10/11** is built, packaged, and verified on real hardware/CI today. Linux and macOS entries reflect actual code readiness — **never** untested build claims.

| Capability | Windows 10/11 (Verified) | Linux (Planned) | macOS (Planned) |
|---|---|---|---|
| **Core Python Engine / CLI / MCP / REST** | Supported & tested (Python 3.14) | Should run (stdlib + requests/fastapi); untested on Linux CI | Should run; untested on macOS CI |
| **Encrypted Secret Storage** (`authentication/storage.py`) | **Active:** Windows DPAPI (`CryptProtectData`) | **Refuses plaintext** (`UnsupportedPlatformBackend`); Secret Service planned | **Refuses plaintext** (`UnsupportedPlatformBackend`); Keychain planned |
| **App Data Paths** (`engine/paths.py`) | `%LOCALAPPDATA%\ANIMUSVAULT` | XDG path fallback planned | `~/Library/Application Support` planned |
| **Browser Native Messaging Registration** | Supported (Windows Registry) | Not implemented (`.mozilla` / Chrome JSON manifest path) | Not implemented (`~/Library/Application Support/...`) |
| **Desktop UI (PySide6 Fluent)** | Supported & screenshot-verified | Untested | Untested |
| **Packaging / Installer** | PyInstaller `.spec` (`onedir`) + Inno Setup `.iss` (`ISCC.exe` external) | AppImage / `.deb` not implemented | `.dmg` / notarization not implemented |
| **Code Signing** | Unsigned (requires owner cert) | N/A | Requires Apple Developer ID |
