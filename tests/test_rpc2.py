import os
import urllib.request
import json

port = os.environ.get("ARIA2_RPC_PORT", "6822")
secret = os.environ.get("ARIA2_RPC_SECRET", "")
params = [f"token:{secret}"] if secret else []
payload = {"jsonrpc": "2.0", "id": "qwer", "method": "aria2.getVersion", "params": params}
req = urllib.request.Request(
    f"http://127.0.0.1:{port}/jsonrpc",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    with urllib.request.urlopen(req, timeout=5) as r:
        print(r.read())
except Exception as e:
    print("error", e.read() if hasattr(e, "read") else e)

