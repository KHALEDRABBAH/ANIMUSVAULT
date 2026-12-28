# ANIMUSVAULT Documentation

Navigate the project documentation by topic:

| Guide | Purpose |
|---|---|
| [architecture.md](architecture.md) | Package layout, single-responsibility ownership, and data/auth flows |
| [codebase-audit.md](codebase-audit.md) | Evidence-based engineering audit, boundary check results, and issue register |
| [user_guide.md](user_guide.md) | End-user guide for downloads, queues, media, and settings |
| [developer_guide.md](developer_guide.md) | Local development setup, conventions, and extending modules |
| [security.md](security.md) | Threat model, SSRF guard, DPAPI storage, and URL redaction |
| [authentication.md](authentication.md) | Browser session handoff and credential store architecture |
| [web_discovery.md](web_discovery.md) | Multi-layer webpage resource discovery pipeline |
| [troubleshooting.md](troubleshooting.md) | Common issues and diagnostic steps |
| [P0_NOTES.md](P0_NOTES.md) | Reliability invariants (range validation, segment integrity, crash recovery) |
| [showcase/SHOWCASE_PLAN.md](showcase/SHOWCASE_PLAN.md) | Repository presentation plan and evidence inventory |

## Architecture Diagrams (Mermaid)

- [diagrams/system-context.mmd](diagrams/system-context.mmd) — Users, desktop app, browser extension, and external services
- [diagrams/engine-pipeline.mmd](diagrams/engine-pipeline.mmd) — End-to-end extraction, verification, and post-action pipeline
- [diagrams/architecture-layers.mmd](diagrams/architecture-layers.mmd) — Strict DAG module dependency boundaries
