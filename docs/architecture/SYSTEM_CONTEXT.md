# System Context Diagram

```mermaid
flowchart LR
    User["Desktop User (GUI / RTL)"] --> UI["PySide6 Fluent UI (ui/)"]
    Dev["Developer / Script"] --> CLI["CLI (animus.py / bridge/cli.py)"]
    AI["AI Agent (Claude / Cursor / Antigravity)"] --> MCP["MCP Server 2025 (bridge/mcp_server.py)"]
    Browser["Chrome / Edge / Firefox Extension"] --> WS["WS Bridge v2 + Native Host (bridge/)"]
    Remote["Authorized Local Client / Mobile Web"] --> REST["REST API /api/v1/ (bridge/rest_api.py)"]

    UI --> Core["Core Acquisition Platform (engine/, discovery/, authentication/)"]
    CLI --> Core
    MCP --> Core
    WS --> Core
    REST --> Core

    Core --> DB[("SQLite WAL DB v2")]
    Core --> Creds[("Windows DPAPI Store")]
    Core --> Tools["External Tools (yt-dlp / FFmpeg / aria2 / N_m3u8DL-RE)"]
    Core --> Net["Internet (guarded by _validate_url + allow_redirects=False)"]
```
