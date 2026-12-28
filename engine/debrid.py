"""Optional Debrid cloud integration (Real-Debrid, AllDebrid, TorBox).

Converts supported hoster links or cached magnets into direct HTTPS URLs
using the user's own API token (stored via DPAPI in authentication/).
All outbound requests validate targets and disallow automatic redirects.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urljoin

import requests

logger = logging.getLogger(__name__)

SUPPORTED_PROVIDERS = ("real_debrid", "alldebrid", "torbox")


@dataclass(frozen=True)
class DebridResult:
    provider: str
    download_url: str
    filename: str = ""
    filesize: int = 0


def _safe_request(method: str, url: str, **kwargs) -> requests.Response:
    from engine.downloader import _validate_url

    cur = url
    kwargs["allow_redirects"] = False
    kwargs.setdefault("timeout", 20)
    for _ in range(4):
        if not _validate_url(cur):
            raise ValueError("Debrid endpoint rejected by SSRF guard.")
        resp = requests.request(method, cur, **kwargs)
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location")
            resp.close()
            if not loc:
                raise OSError("Redirect missing Location header.")
            cur = urljoin(cur, loc)
            continue
        return resp
    raise OSError("Too many redirects from Debrid provider.")


class DebridClient:
    """Thin API client for user-configured Debrid providers."""

    def __init__(self, provider: str, api_token: str) -> None:
        prov = str(provider or "").strip().lower()
        if prov not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unsupported Debrid provider: {provider!r}")
        token = str(api_token or "").strip()
        if not token:
            raise ValueError("Debrid API token is required.")
        self.provider = prov
        self._token = token

    def __repr__(self) -> str:
        return f"DebridClient(provider={self.provider!r}, token=<redacted>)"

    def unrestrict_link(self, url: str) -> Optional[DebridResult]:
        """Unrestrict a supported hoster URL into a direct HTTPS download URL."""
        if not url or not url.startswith(("http://", "https://")):
            return None
        if self.provider == "real_debrid":
            resp = _safe_request(
                "POST",
                "https://api.real-debrid.com/rest/1.0/unrestrict/link",
                headers={"Authorization": f"Bearer {self._token}"},
                data={"link": url},
            )
            try:
                if resp.status_code != 200:
                    raise OSError(f"Real-Debrid returned HTTP {resp.status_code}")
                data = resp.json()
                dl = str(data.get("download") or "")
                if not dl:
                    return None
                return DebridResult(
                    provider=self.provider,
                    download_url=dl,
                    filename=str(data.get("filename") or ""),
                    filesize=int(data.get("filesize") or 0),
                )
            finally:
                resp.close()

        if self.provider == "alldebrid":
            resp = _safe_request(
                "GET",
                "https://api.alldebrid.com/v4/link/unlock",
                headers={"Authorization": f"Bearer {self._token}"},
                params={"agent": "ANIMUSVAULT", "link": url},
            )
            try:
                if resp.status_code != 200:
                    raise OSError(f"AllDebrid returned HTTP {resp.status_code}")
                payload = resp.json()
                if payload.get("status") != "success":
                    return None
                info = payload.get("data") or {}
                dl = str(info.get("link") or "")
                if not dl:
                    return None
                return DebridResult(
                    provider=self.provider,
                    download_url=dl,
                    filename=str(info.get("filename") or ""),
                    filesize=int(info.get("filesize") or 0),
                )
            finally:
                resp.close()

        # TorBox webdl create-link
        resp = _safe_request(
            "POST",
            "https://api.torbox.app/v1/api/webdl/createwebdownload",
            headers={"Authorization": f"Bearer {self._token}"},
            data={"link": url},
        )
        try:
            if resp.status_code not in (200, 201):
                raise OSError(f"TorBox returned HTTP {resp.status_code}")
            data = (resp.json() or {}).get("data") or {}
            dl = str(data.get("download_url") or "")
            if not dl:
                return None
            return DebridResult(
                provider=self.provider,
                download_url=dl,
                filename=str(data.get("name") or ""),
                filesize=int(data.get("size") or 0),
            )
        finally:
            resp.close()


def save_debrid_token(provider: str, token: str) -> bool:
    """Persist a Debrid API token encrypted with Windows DPAPI."""
    from authentication.credentials import CredentialStore
    prov = str(provider or "").strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        return False
    store = CredentialStore()
    key = f"debrid.{prov}"
    if not token.strip():
        store.delete(key)
        return True
    store.save(key, prov, token.strip())
    return True


def load_debrid_token(provider: str) -> str:
    """Load a DPAPI-encrypted Debrid API token (returns empty string if absent)."""
    from authentication.credentials import CredentialStore
    prov = str(provider or "").strip().lower()
    if prov not in SUPPORTED_PROVIDERS:
        return ""
    cred = CredentialStore().get(f"debrid.{prov}")
    if cred is None:
        return ""
    token = cred.password or ""
    cred.wipe()
    return token


__all__ = [
    "SUPPORTED_PROVIDERS",
    "DebridResult",
    "DebridClient",
    "save_debrid_token",
    "load_debrid_token",
]
