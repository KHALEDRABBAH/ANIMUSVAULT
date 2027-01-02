# ADR-0002: Transfer Engine Adapters and Intelligent Acquisition Router

- **Status:** Accepted
- **Date:** 2026-12-28

## Context
`DownloadTask` in `engine/downloader.py` directly knows about HTTP, aria2, yt-dlp, N_m3u8DL-RE, and gallery-dl. Engine selection logic was scattered across UI dialogs, bridge handlers, and downloader branches.

## Decision
Introduce a lightweight `TransferEngineAdapter` interface and `AdapterRegistry` under `engine/adapters/` plus `IntelligentAcquisitionRouter` in `engine/router.py`. Keep existing `DownloadTask` execution intact while routing decisions emit structured, explainable `AcquisitionPlan` objects separating `verified_fields` from `estimated_fields`.

## Consequences
- UI, CLI, MCP, and REST API share identical resource inspection and engine selection logic.
- Optional engines (`aria2c`, `N_m3u8DL-RE`, `gallery-dl`) degrade cleanly via explicit capability checks.
- No speculative rewrite of working HTTP segmented download code.
