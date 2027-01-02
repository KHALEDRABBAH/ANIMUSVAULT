# Known Limitations

1. **Cross-platform credential storage:** Encrypted persistence is implemented via Windows DPAPI only. On Linux and macOS, `UnsupportedPlatformBackend` intentionally refuses plaintext persistence until Secret Service / Keychain backends are added.
2. **Plugin isolation boundary:** Untrusted plugins executed via `run_plugin_isolated()` run in an isolated Python subprocess (`python -I`) with scrubbed environment variables, timeout, and output size limits. This provides process-level isolation, **not** an OS kernel sandbox (no seccomp/AppContainer/chroot).
3. **Optional external tools:** `aria2c`, `N_m3u8DL-RE`, `gallery-dl`, `faster-whisper`/`whisper`, `curl_cffi`, and `ISCC.exe` (Inno Setup 6) are optional and gracefully disabled when not installed.
4. **Windows packaging:** Binaries are unsigned unless the owner provides a code-signing certificate.
5. **Legal license:** Pending owner selection from `LICENSE_RECOMMENDATION.md`.
6. **Live internet regression testing:** Automated tests use local mock HTTP servers and synthetic FFmpeg media, never live third-party websites.
