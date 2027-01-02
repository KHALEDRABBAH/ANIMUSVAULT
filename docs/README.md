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

## Universal Acquisition Platform Documentation

| Area | Documents |
|---|---|
| **Strategy & Governance** | [COMPETITIVE_INTELLIGENCE.md](../COMPETITIVE_INTELLIGENCE.md) · [LICENSE_RECOMMENDATION.md](../LICENSE_RECOMMENDATION.md) |
| **Target Architecture & ADRs** | [TARGET_ARCHITECTURE.md](architecture/TARGET_ARCHITECTURE.md) · [SYSTEM_CONTEXT.md](architecture/SYSTEM_CONTEXT.md) · [COMPONENT_DIAGRAM.md](architecture/COMPONENT_DIAGRAM.md) · [DATA_FLOW.md](architecture/DATA_FLOW.md) · [ADR/](architecture/ADR/) |
| **Security & Privacy** | [THREAT_MODEL.md](security/THREAT_MODEL.md) · [SECURITY_ARCHITECTURE.md](security/SECURITY_ARCHITECTURE.md) · [PRIVACY_POLICY.md](security/PRIVACY_POLICY.md) · [SECURITY_AUDIT.md](security/SECURITY_AUDIT.md) |
| **Engineering Audit & Status** | [EVOLUTION_GAP_AUDIT.md](engineering/EVOLUTION_GAP_AUDIT.md) · [BENCHMARKS.md](engineering/BENCHMARKS.md) · [CROSS_PLATFORM_MATRIX.md](engineering/CROSS_PLATFORM_MATRIX.md) · [BASELINE_AUDIT.md](engineering/BASELINE_AUDIT.md) · [TECHNICAL_DEBT.md](engineering/TECHNICAL_DEBT.md) · [FEATURE_INVENTORY.md](engineering/FEATURE_INVENTORY.md) · [SECURITY_BASELINE.md](engineering/SECURITY_BASELINE.md) · [TEST_BASELINE.md](engineering/TEST_BASELINE.md) · [ROADMAP.md](engineering/ROADMAP.md) · [IMPLEMENTATION_STATUS.md](engineering/IMPLEMENTATION_STATUS.md) · [KNOWN_LIMITATIONS.md](engineering/KNOWN_LIMITATIONS.md) |

## Architecture Diagrams (Mermaid)

- [diagrams/system-context.mmd](diagrams/system-context.mmd) — Users, desktop app, browser extension, and external services
- [diagrams/engine-pipeline.mmd](diagrams/engine-pipeline.mmd) — End-to-end extraction, verification, and post-action pipeline
- [diagrams/architecture-layers.mmd](diagrams/architecture-layers.mmd) — Strict DAG module dependency boundaries
