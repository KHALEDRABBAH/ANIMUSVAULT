"""Reference isolated plugin speaking ANIMUSVAULT JSON-stdio protocol."""
from __future__ import annotations

import json
import sys


def main() -> None:
    req = json.loads(sys.stdin.read() or "{}")
    action = req.get("action")
    payload = req.get("payload") or {}
    if action == "match":
        url = str(payload.get("url") or "")
        out = {"ok": True, "matched": url.startswith("https://example.invalid/")}
    elif action == "resolve":
        url = str(payload.get("url") or "")
        out = {"ok": True, "url": url, "filename": "sample.bin", "plugin": "sample-resolver"}
    else:
        out = {"ok": False, "error": f"Unknown action: {action}"}
    sys.stdout.write(json.dumps(out))
    sys.stdout.flush()


if __name__ == "__main__":
    main()
