"""
Integrity helpers — checksum hashing, URL redaction for safe logging,
and signed-URL detection (P0-D / P0-E).
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit, urlunsplit


class IntegrityStatus:
    VERIFIED = "verified"
    FAILED = "failed"
    UNVERIFIED = "unverified"
    NOT_AVAILABLE = "not_available"


_HASHERS = {
    "sha256": hashlib.sha256,
    "sha1": hashlib.sha1,
    "md5": hashlib.md5,
}

_HEX_LENGTHS = {"sha256": 64, "sha1": 40, "md5": 32}

# Query-parameter names that strongly indicate a signed / expiring URL
SIGNATURE_PARAM_KEYS = frozenset([
    "signature", "sig", "expires", "expiry", "expire", "expireson",
    "key-pair-id", "policy", "awsaccesskeyid", "x-amz-signature",
    "x-amz-credential", "x-amz-date", "x-amz-expires", "x-goog-signature",
    "x-goog-date", "x-goog-expires", "goog-calendar", "hmac", "token",
    "accesstoken", "access_token", "authtoken", "auth_token",
])

_EXPIRY_BODY_MARKERS = (
    "request has expired", "requesttimetoskewed", "expired_token",
    "token expired", "url expired", "has expired", "expired signature",
    "signature does not match",
)


def normalize_algo(algo: str) -> str:
    """Normalize a checksum algorithm name; raises ValueError if unsupported."""
    key = (algo or "sha256").strip().lower().replace("-", "").replace("_", "")
    if key == "sha256":
        return "sha256"
    if key in ("sha1", "sha"):
        return "sha1"
    if key == "md5":
        return "md5"
    raise ValueError(f"Unsupported checksum algorithm: {algo!r}")


def normalize_checksum(value: str, algo: str) -> str:
    """Normalize a hex checksum; raises ValueError if malformed for the algo."""
    algo = normalize_algo(algo)
    v = (value or "").strip().lower().replace(" ", "")
    if not re.fullmatch(r"[0-9a-f]+", v):
        raise ValueError("Checksum must be a hexadecimal string")
    if len(v) != _HEX_LENGTHS[algo]:
        raise ValueError(
            f"{algo} checksum must be {_HEX_LENGTHS[algo]} hex characters, got {len(v)}"
        )
    return v


def hash_file(path: str, algo: str = "sha256", chunk_size: int = 1024 * 1024) -> str:
    """Stream-hash a file without loading it into memory."""
    algo = normalize_algo(algo)
    h = _HASHERS[algo]()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def redact_url(url: str) -> str:
    """Strip query string and fragment so signed URLs can be logged safely."""
    if not url:
        return url
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url) and "://" not in url:
        return "<non-http>"
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https", "file"):
            return f"{parts.scheme or 'unknown'}://<redacted>"
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    except ValueError:
        return "<invalid-url>"


_URL_IN_TEXT = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def redact_text_urls(text: str) -> str:
    """Redact query strings from URLs embedded in user-visible error text."""
    if not text:
        return text

    def _redact(match: re.Match) -> str:
        candidate = match.group(0)
        url = candidate.rstrip(".,;:!?)]}")
        return redact_url(url) + candidate[len(url):]

    return _URL_IN_TEXT.sub(_redact, str(text))


def url_has_signature_params(url: str) -> bool:
    """True if the URL's query string contains signature/expiry parameters."""
    if not url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if not parts.query:
        return False
    for pair in parts.query.split("&"):
        key = pair.split("=", 1)[0].strip().lower()
        if key in SIGNATURE_PARAM_KEYS:
            return True
    return False


def response_indicates_expiry(response) -> bool:
    """Best-effort check of an error response body for expiry markers."""
    try:
        body = response.content[:4096]
        text = body.decode("utf-8", "ignore").lower()
    except Exception:
        return False
    return any(marker in text for marker in _EXPIRY_BODY_MARKERS)
