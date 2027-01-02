# Target Architecture — ANIMUSVAULT Universal Acquisition Platform

ANIMUSVAULT evolves as a **strictly layered modular monolith** preserving existing working packages while introducing unified contracts for resource graphs, transfer engine adapters, acquisition routing, workflows, local library indexing, AI/MCP control, versioned REST API, and a shared CLI.

## Enforced 5-Layer Dependency DAG

| Layer | Directory | Owns | Allowed Imports |
|---|---|---|---|
| **Core Engine** | `engine/` | Transfers, state machine, adaptive concurrency, engine adapters, router, media processor, plugins, workflows, library, DB, SSRF guard, `paths.py` | stdlib, third-party, `engine.*`, lazy `authentication.*` |
| **Auth** | `authentication/` | Secret storage backend abstraction, DPAPI credential & session stores | stdlib, third-party, `engine.*` |
| **Discovery** | `discovery/` | Canonical URL normalization, MIME classifier, strategies, `ResourceGraph` | stdlib, third-party, `engine.*` |
| **Integrations** | `bridge/` | WS bridge v2, Native Messaging, REST API `/api/v1/`, MCP 2025 server, CLI | stdlib, third-party, `engine.*`, `authentication.*`, `discovery.*` |
| **Desktop UI** | `ui/` | PySide6 Fluent Workbench, dialogs, components, themes, 6-language i18n (Arabic RTL) | `engine.*`, `authentication.*`, `discovery.*`, `bridge.*`, `pyside6_fluent_ui.*` |

> **Hard CI Rule:** Lower layers (`engine/`, `authentication/`, `discovery/`, `bridge/`) **never** import `ui/`. `engine/` **never** imports `bridge/`.
