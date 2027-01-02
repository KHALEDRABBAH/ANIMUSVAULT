# Unified Acquisition Data Flow

```mermaid
flowchart TD
    A["User / Extension / CLI / MCP / REST Input"] --> B["Canonical URL Normalization & SSRF Guard (_validate_url)"]
    B --> C["Discovery & ResourceGraph Construction"]
    C --> D["IntelligentAcquisitionRouter (Inspect + Select Adapter)"]
    D --> E["Auth / Session Handoff (DPAPI / Browser Cookies)"]
    E --> F["Transfer Execution (StateMachine + AdaptiveConcurrency + If-Range)"]
    F --> G["Integrity Verification (SHA-256 / MD5 / Size)"]
    G --> H["Optional Processing (FFmpeg / Archive Extract / Whisper)"]
    H --> I["Atomic Finalization & Local ResourceLibrary Indexing"]
    I --> J["Workflow Post-Actions & Diagnostics History"]
```
