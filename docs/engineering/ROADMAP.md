# ANIMUSVAULT — Engineering Roadmap

| Batch | Directive Phases | Scope | Status |
|---|---|---|---|
| **Batch 1** | Phases 0–1 | Baseline audit, Competitive Intelligence, Target Architecture, ADRs, License Recommendation | **Done** |
| **Batch 2** | Phases 2–3 | `ResourceGraph` + `DiscoveryStrategyRegistry`, `Confidence` fix, `TransferStateMachine`, `AdaptiveConcurrencyController`, RFC 9110 `ETag`/`If-Range`, `engine/adapters/*`, `IntelligentAcquisitionRouter` | **Done** |
| **Batch 3** | Phases 4, 5, 7, 10, 12 | `engine/media_processor.py`, `authentication/storage.py`, manifest/SHA-256/subprocess `engine/plugins.py` + example plugin, SQLite v2 migration, `engine/workflows.py`, `engine/library.py` | **Done** |
| **Batch 4** | Phases 6, 8, 9 | MCP 2025-03-26 server (`structuredContent`, `resources/*`, full tool families), `/api/v1/` REST API with rate limiting & CORS, `animus.py` CLI, Browser Extension 2.0 (`contextMenus` + Firefox MV3) | **Done** |
| **Batch 5** | Phases 11, 13–16 | Resource Inspector UI + Command Palette wiring, `docs/security/*`, expanded automated tests, `ANIMUSVAULT.spec`/docs sync, full verification gate | **Done** |

## Deferred / Future Milestones (Honest Scope)
- Native macOS Keychain & Linux Secret Service implementations (interface added; Windows DPAPI active).
- Code signing & notarization certificates (requires owner-supplied signing certificate).
- Public plugin marketplace UI (core manifest, validation, registry, and subprocess runner implemented).
- Visual drag-and-drop Automation Studio GUI (declarative workflow engine & persistence implemented).
- Legal license selection (requires owner authorization — see `LICENSE_RECOMMENDATION.md`).
