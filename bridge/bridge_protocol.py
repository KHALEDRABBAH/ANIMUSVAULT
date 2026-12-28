"""Challenge-response authentication for the ANIMUSVAULT extension bridge.

Protocol v2 exists so the browser extension never sends the bridge token
(or site cookies) to whatever local process happens to be listening on a
probed port. The client first sends a random nonce; the server must prove
it knows the token with an HMAC over both nonces before the client sends
any payload. The payload itself carries an HMAC proof instead of the
token, so the token never crosses the wire in either direction.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets

PROTOCOL_VERSION = 2
_NONCE_HEX_LEN = 64  # 32 random bytes, hex encoded
_SERVER_CONTEXT = "animusvault-bridge-v2:server:"
_CLIENT_CONTEXT = "animusvault-bridge-v2:client:"


def new_nonce() -> str:
    return secrets.token_hex(32)


def is_valid_nonce(value) -> bool:
    if not isinstance(value, str) or len(value) != _NONCE_HEX_LEN:
        return False
    try:
        bytes.fromhex(value)
    except ValueError:
        return False
    return True


def _proof(token: str, context: str, client_nonce: str, server_nonce: str) -> str:
    message = f"{context}{client_nonce}:{server_nonce}".encode("utf-8")
    return hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()


def server_proof(token: str, client_nonce: str, server_nonce: str) -> str:
    """Proof the server sends so the client knows it reached ANIMUSVAULT."""
    return _proof(token, _SERVER_CONTEXT, client_nonce, server_nonce)


def client_proof(token: str, client_nonce: str, server_nonce: str) -> str:
    """Proof the client attaches to each payload instead of the token."""
    return _proof(token, _CLIENT_CONTEXT, client_nonce, server_nonce)


def verify_server_proof(token: str, client_nonce: str, server_nonce: str, proof) -> bool:
    if not isinstance(proof, str):
        return False
    return secrets.compare_digest(
        proof, server_proof(token, client_nonce, server_nonce))


def verify_client_proof(token: str, client_nonce: str, server_nonce: str, proof) -> bool:
    if not isinstance(proof, str):
        return False
    return secrets.compare_digest(
        proof, client_proof(token, client_nonce, server_nonce))


class BridgeAuthError(Exception):
    """The peer could not prove it knows the bridge token."""


async def client_handshake(websocket, token: str) -> str:
    """Run the client side of the handshake on an open WebSocket.

    Sends only a random nonce. Raises BridgeAuthError without sending the
    token or any payload if the peer's proof does not verify. Returns the
    ``auth`` proof to attach to payloads on this connection.
    """
    client_nonce = new_nonce()
    await websocket.send(json.dumps({
        "type": "hello",
        "protocol": PROTOCOL_VERSION,
        "client_nonce": client_nonce,
    }))
    raw = await websocket.recv()
    try:
        reply = json.loads(raw)
    except (ValueError, TypeError):
        raise BridgeAuthError("Bridge returned an invalid handshake reply.")
    if not isinstance(reply, dict) or reply.get("status") != "challenge":
        raise BridgeAuthError("Bridge did not issue an authentication challenge.")
    server_nonce = reply.get("server_nonce", "")
    if not is_valid_nonce(server_nonce):
        raise BridgeAuthError("Bridge issued an invalid server nonce.")
    if not verify_server_proof(token, client_nonce, server_nonce, reply.get("proof")):
        raise BridgeAuthError(
            "Local service could not prove it is ANIMUSVAULT; nothing was sent.")
    return client_proof(token, client_nonce, server_nonce)
