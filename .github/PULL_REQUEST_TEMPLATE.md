## Summary
- What changed and why?

## Affected Areas
- [ ] `engine/`
- [ ] `ui/`
- [ ] `bridge/` / `browser_extension/`
- [ ] `discovery/` / `authentication/`
- [ ] `docs/` / `installer/` / CI

## Verification
- [ ] `python -m pytest tests -q --tb=short` passed (paste summary below)
- [ ] Architecture boundary check passed (0 lower-layer → `ui/` imports)
- [ ] `node --check` run if `browser_extension/*.js` changed
- [ ] No secrets, private URLs, cookies, `*.db*`, or build artifacts included
- [ ] Updated `ANIMUSVAULT.spec` / `docs/architecture.md` / `README.md` if paths or contracts changed

```text
Paste exact command output here
```
