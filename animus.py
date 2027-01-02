"""Root launcher for the ANIMUSVAULT CLI (``python animus.py <command>``)."""
from __future__ import annotations

from bridge.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
