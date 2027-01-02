# Component Diagram

```mermaid
flowchart TD
    subgraph Discovery["discovery/"]
        DM["models.py (ResourceKind, Confidence)"]
        RG["resource_graph.py (ResourceGraph, StrategyRegistry)"]
        DE["engine.py + strategies"]
    end

    subgraph Engine["engine/"]
        Router["router.py (IntelligentAcquisitionRouter)"]
        Adapters["adapters/ (http, ytdlp, aria2, stream, gallery)"]
        SM["state_machine.py (TransferStateMachine)"]
        TC["transfer_core.py (AdaptiveConcurrencyController, BandwidthLimiter)"]
        DL["downloader.py (_validate_url, If-Range, DownloadTask)"]
        MP["media_processor.py (FFmpeg shell=False)"]
        WF["workflows.py (WorkflowEngine)"]
        LIB["library.py (ResourceLibrary)"]
        PL["plugins.py (Manifest, SHA-256, Subprocess Runner)"]
        DB["database.py (SQLite WAL v2)"]
    end

    subgraph Auth["authentication/"]
        ST["storage.py (SecretStorageBackend / DPAPI)"]
        CR["credentials.py & browser_session.py"]
    end

    subgraph Bridge["bridge/"]
        MCP["mcp_server.py (MCP 2025-03-26)"]
        API["rest_api.py (/api/v1/)"]
        CLI["cli.py (animus)"]
        EXT["extension_bridge.py / native_messaging.py"]
    end

    DE --> RG
    Router --> Adapters
    Router --> DL
    DL --> SM
    DL --> TC
    DL --> DB
    WF --> Router
    WF --> MP
    WF --> LIB
    WF --> DB
    LIB --> DB
    CR --> ST
    MCP --> Router
    MCP --> WF
    MCP --> LIB
    MCP --> PL
    API --> Router
    API --> WF
    API --> LIB
    API --> PL
    CLI --> Router
    CLI --> MP
    CLI --> LIB
    CLI --> PL
```
