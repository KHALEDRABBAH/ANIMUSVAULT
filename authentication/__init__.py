"""Authentication package: secure per-domain credential and session handling
(sections 8/9).

Guarantees enforced here:
  - passwords/cookies are never logged, never in URLs, never in exceptions
  - storage is opt-in and encrypted with Windows DPAPI (user+machine scope)
  - in-memory copies can be wiped via Credential.wipe()
"""
from authentication.credentials import (
    Credential, CredentialStore, redact_domain,
)
from authentication.browser_session import (
    BrowserSession, SessionStore, harvest_browser_session,
)

__all__ = [
    "Credential", "CredentialStore", "redact_domain",
    "BrowserSession", "SessionStore", "harvest_browser_session",
]
