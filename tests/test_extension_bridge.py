"""Batch A: bridge challenge-response authentication regression tests.

The core gate: a client must never send the token or any payload to a
local service that cannot prove it knows the token, and the bridge must
reject raw-token messages, bad proofs, bad origins and bad URL schemes.
"""
import asyncio
import json
import os

import pytest

import bridge.bridge_protocol as bridge_protocol
from bridge.bridge_protocol import (
    BridgeAuthError,
    client_handshake,
    client_proof,
    is_valid_nonce,
    new_nonce,
    server_proof,
    verify_client_proof,
    verify_server_proof,
)

TOKEN = "test-bridge-token-0123456789abcdef"


def test_proofs_round_trip_and_are_context_separated():
    client_nonce, server_nonce = new_nonce(), new_nonce()
    assert is_valid_nonce(client_nonce) and is_valid_nonce(server_nonce)
    assert verify_server_proof(
        TOKEN, client_nonce, server_nonce,
        server_proof(TOKEN, client_nonce, server_nonce))
    assert verify_client_proof(
        TOKEN, client_nonce, server_nonce,
        client_proof(TOKEN, client_nonce, server_nonce))
    # Server proof must not be replayable as a client proof.
    assert not verify_client_proof(
        TOKEN, client_nonce, server_nonce,
        server_proof(TOKEN, client_nonce, server_nonce))
    # Wrong token / wrong nonce fail.
    assert not verify_server_proof(
        "wrong-token-0123456789abcdef", client_nonce, server_nonce,
        server_proof(TOKEN, client_nonce, server_nonce))
    assert not is_valid_nonce("xyz")
    assert not is_valid_nonce(None)


class _FakeSocket:
    """Minimal WebSocket stand-in recording everything the client sends."""

    def __init__(self, replies):
        self._replies = list(replies)
        self.sent = []

    async def send(self, message):
        self.sent.append(json.loads(message))

    async def recv(self):
        return json.dumps(self._replies.pop(0))


def test_client_sends_nothing_secret_to_unproven_service():
    """A squatter on a probed port learns only a random nonce."""
    fake = _FakeSocket([{
        "status": "challenge",
        "server_nonce": new_nonce(),
        "proof": "0" * 64,  # squatter does not know the token
    }])
    with pytest.raises(BridgeAuthError):
        asyncio.run(client_handshake(fake, TOKEN))
    assert len(fake.sent) == 1
    hello = fake.sent[0]
    assert hello["type"] == "hello"
    assert set(hello) == {"type", "protocol", "client_nonce"}
    assert TOKEN not in json.dumps(fake.sent)


def test_client_handshake_accepts_real_bridge_proof():
    holder = {}

    class EchoSocket(_FakeSocket):
        async def send(self, message):
            await super().send(message)
            hello = self.sent[-1]
            server_nonce = new_nonce()
            holder["server_nonce"] = server_nonce
            self._replies = [{
                "status": "challenge",
                "server_nonce": server_nonce,
                "proof": server_proof(TOKEN, hello["client_nonce"], server_nonce),
            }]

    fake = EchoSocket([])
    auth = asyncio.run(client_handshake(fake, TOKEN))
    hello = fake.sent[0]
    assert verify_client_proof(
        TOKEN, hello["client_nonce"], holder["server_nonce"], auth)


# ----------------------------------------------------------------------
# Bridge handler behaviour
# ----------------------------------------------------------------------

class _FakeConnection:
    def __init__(self, messages, origin="chrome-extension://abc123"):
        self._messages = list(messages)
        self.sent = []
        self.request = type("Req", (), {
            "headers": {"Origin": origin} if origin else {},
            "path": "/",
        })()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._messages:
            raise StopAsyncIteration
        message = self._messages.pop(0)
        if callable(message):  # build from replies received so far
            message = message(self.sent)
        return json.dumps(message)

    async def send(self, message):
        self.sent.append(json.loads(message))


def _bridge(qapp):
    from bridge.extension_bridge import ExtensionBridge
    return ExtensionBridge(auth_token=TOKEN)


def _session(verify_token=TOKEN):
    """Return (hello, auth_for) for one connection.

    The server nonce is only known after the challenge reply, so payload
    messages are built by a callback that reads it from sent replies.
    """
    client_nonce = new_nonce()
    hello = {"type": "hello", "protocol": 2, "client_nonce": client_nonce}

    def auth_for(payload):
        def build(sent):
            challenge = sent[0]
            assert challenge["status"] == "challenge"
            if verify_token is not None:
                assert verify_server_proof(
                    verify_token, client_nonce, challenge["server_nonce"],
                    challenge["proof"])
            return {**payload, "auth": client_proof(
                TOKEN, client_nonce, challenge["server_nonce"])}
        return build

    return hello, auth_for


def test_bridge_rejects_raw_token_and_unauthenticated_payload(qapp):
    bridge = _bridge(qapp)
    conn = _FakeConnection([
        {"type": "ping", "token": TOKEN},
        {"type": "ping"},
        {"type": "download", "url": "https://example.com/f.zip",
         "cookies": "session=secret"},
    ])
    asyncio.run(bridge._handle_client(conn))
    assert [m["status"] for m in conn.sent] == ["error", "error", "error"]


def test_bridge_accepts_authenticated_ping_and_rejects_bad_scheme(qapp):
    bridge = _bridge(qapp)
    hello, auth_for = _session()
    conn = _FakeConnection([
        hello,
        auth_for({"type": "ping"}),
        auth_for({"type": "download", "url": "file:///C:/Windows/win.ini"}),
        auth_for({"type": "link", "url": "javascript:alert(1)"}),
    ])
    asyncio.run(bridge._handle_client(conn))
    assert conn.sent[0]["status"] == "challenge"
    assert conn.sent[1]["status"] == "ok"
    assert conn.sent[2]["status"] == "error"
    assert conn.sent[3]["status"] == "error"


def test_bridge_rejects_wrong_proof_and_bad_origin(qapp):
    bridge = _bridge(qapp)
    hello, _auth_for = _session()
    conn = _FakeConnection([hello, {"type": "ping", "auth": "f" * 64}])
    asyncio.run(bridge._handle_client(conn))
    assert conn.sent[-1]["status"] == "error"

    web = _FakeConnection([hello], origin="https://evil.example.com")
    asyncio.run(bridge._handle_client(web))
    assert web.sent == []  # connection refused before any reply


def test_bridge_pins_extension_id_when_configured(qapp):
    from bridge.extension_bridge import ExtensionBridge
    bridge = ExtensionBridge(
        auth_token=TOKEN, allowed_extension_ids=["goodid123"])
    hello, _auth_for = _session()
    other = _FakeConnection(
        [hello], origin="chrome-extension://otherid456")
    asyncio.run(bridge._handle_client(other))
    assert other.sent == []
    # No-Origin IPC (native host) still works via proof alone.
    ipc = _FakeConnection([hello], origin="")
    asyncio.run(bridge._handle_client(ipc))
    assert ipc.sent[0]["status"] == "challenge"


def test_bridge_rate_limit_is_global(qapp):
    bridge = _bridge(qapp)
    bridge._RATE_LIMIT_PER_MINUTE = 3
    for _ in range(3):
        assert not bridge._rate_limit_exceeded()
    assert bridge._rate_limit_exceeded()


def test_rotate_token_invalidates_old_proofs(qapp):
    bridge = _bridge(qapp)
    hello, auth_for = _session(verify_token=None)
    bridge.rotate_token("rotated-token-0123456789abcdef")
    # auth_for still proves with the old TOKEN, so it must now fail.
    conn = _FakeConnection([hello, auth_for({"type": "ping"})])
    asyncio.run(bridge._handle_client(conn))
    assert conn.sent[-1]["status"] == "error"


def test_extension_js_never_sends_token_or_payload_before_proof():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "browser_extension", "background.js"),
              encoding="utf-8") as fh:
        js = fh.read()
    assert "{ ...payload, token }" not in js
    assert 'type: "hello"' in js
    assert "animusvault-bridge-v2:server:" in js
    # Payload is sent only in the challenge branch, with auth attached.
    assert "{ ...payload, auth }" in js
