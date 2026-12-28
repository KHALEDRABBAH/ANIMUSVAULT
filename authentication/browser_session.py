"""Browser-session authentication (sections 8-9).

Legitimate, user-authorized workflows only:
  1. open a real (headful) browser window for the user to sign in
  2. harvest the resulting session cookies for the domain
  3. attach them to discovery/download requests via the Cookie header

Security invariants:
  - cookie values never appear in logs (redact + <redacted> summaries)
  - persisted sessions are opt-in and DPAPI-encrypted on Windows
  - nothing depends on the browser staying open after harvest
  - no DRM circumvention, no credential interception — the user types
    their own password into the REAL site, we only collect the session
    they thereby establish
"""
from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from typing import Dict, Iterator, Optional
from urllib.parse import urlsplit
from engine.integrity import redact_text_urls
from engine.paths import resolve_app_data_dir

logger = logging.getLogger(__name__)

SESSION_STORE_FILE = os.path.join(resolve_app_data_dir(local=True), "sessions.bin")
_MAX_STORE_BYTES = 512 * 1024
LOGIN_WAIT_TIMEOUT_MS = 300_000  # 5 minutes for the user to sign in


class BrowserSession:
    """One user-authorized browser login for a domain."""

    def __init__(self, domain: str, cookies: Dict[str, str],
                 user_agent: str = ""):
        self.domain = domain
        self.cookies = cookies
        self.user_agent = user_agent

    def cookie_header(self) -> str:
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    def summary(self) -> str:
        """Log-safe representation."""
        return (f"session for {self.domain}: "
                f"{len(self.cookies)} cookie(s), <redacted>")


def harvest_browser_session(url: str, domain_hint: str = "",
                            on_status=None) -> Optional[BrowserSession]:
    """Open a headful browser at `url` and wait for the user to sign in.
    Returns a BrowserSession with the domain's cookies, or None.

    The browser is ALWAYS closed before returning; the session survives
    as plain cookie data.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        logger.warning("[AUTH] Playwright not installed; browser sign-in unavailable")
        return None

    def status(msg):
        if on_status:
            try:
                on_status(msg)
            except Exception:
                pass

    status("Opening sign-in window…")
    browser = None
    try:
        from urllib.parse import urlsplit
        request_host = (urlsplit(url).hostname or "").lower().rstrip(".")

        def belongs_to_request_host(cookie):
            cookie_domain = str(cookie.get("domain", "")).lower().lstrip(".").rstrip(".")
            return bool(
                request_host and cookie_domain
                and (request_host == cookie_domain
                     or request_host.endswith("." + cookie_domain))
            )

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=False)
            context = browser.new_context()
            page = context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded",
                          timeout=45_000)
            except Exception as e:
                logger.info("[AUTH] goto issue: %s", redact_text_urls(str(e)))

            status("Sign in inside the opened window, then come back.")
            # Wait until the user signs in: poll for a session cookie
            # (heuristic: any non-empty cookie jar with >1 cookie, or the
            # page navigating away from /login)
            import time
            deadline = time.monotonic() + LOGIN_WAIT_TIMEOUT_MS / 1000
            harvested: Dict[str, str] = {}
            while time.monotonic() < deadline:
                try:
                    cookies = context.cookies()
                except Exception:
                    break  # browser closed by user
                interesting = [c for c in cookies
                               if not c["name"].startswith("__utm")
                               and c["name"] not in ("cf_chl_prog",)
                               and belongs_to_request_host(c)]
                if len(interesting) >= 2:
                    harvested = {c["name"]: c["value"] for c in interesting}
                    # require a moment of stability — login flows set
                    # cookies progressively
                    time.sleep(2)
                    try:
                        cookies2 = context.cookies()
                    except Exception:
                        break
                    if len(cookies2) == len(cookies):
                        break
                time.sleep(1)

            if not harvested:
                try:
                    harvested = {c["name"]: c["value"]
                                 for c in context.cookies()
                                 if not c["name"].startswith("__utm")
                                 and belongs_to_request_host(c)}
                except Exception:
                    harvested = {}

            ua = ""
            try:
                ua = page.evaluate("navigator.userAgent")
            except Exception:
                pass

            domain = domain_hint or (urlsplit(url).hostname or "")
            if domain.startswith("www."):
                domain = domain[4:]

            try:
                browser.close()
            except Exception:
                pass
            browser = None

            if not harvested:
                status("No session was established.")
                return None
            status("Session captured.")
            return BrowserSession(domain, harvested, ua)
    except Exception as e:
        logger.warning("[AUTH] browser session failed: %s", redact_text_urls(str(e)))
        return None
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass


class SessionStore:
    """Opt-in DPAPI-encrypted persistence for browser sessions."""

    def __init__(self, path: str = SESSION_STORE_FILE):
        self._path = path
        self._cache: Dict[str, BrowserSession] = {}
        self._corrupt_on_load = False
        self._load()

    @property
    def available(self) -> bool:
        return os.name == "nt"

    def _backup_corrupt(self) -> None:
        if not self._corrupt_on_load or not os.path.isfile(self._path):
            return
        import time as _time
        backup = f"{self._path}.corrupt.{int(_time.time())}"
        try:
            os.replace(self._path, backup)
            logger.warning("[AUTH] Backed up unreadable session store to %s", os.path.basename(backup))
        except OSError as exc:
            logger.warning("[AUTH] Could not back up unreadable session store: %s", exc)
        self._corrupt_on_load = False

    def _load(self) -> None:
        if not os.path.isfile(self._path):
            return
        try:
            from authentication.credentials import _dpapi_unprotect
            import json
            with open(self._path, "rb") as f:
                blob = f.read(_MAX_STORE_BYTES)
            data = json.loads(_dpapi_unprotect(blob).decode("utf-8"))
            for domain, entry in data.items():
                self._cache[domain] = BrowserSession(
                    domain, entry.get("cookies", {}),
                    entry.get("user_agent", ""))
        except (OSError, ValueError) as e:
            logger.warning("[AUTH] session store unreadable: %s", e)
            self._cache = {}
            self._corrupt_on_load = True

    def _save(self) -> None:
        if not self.available:
            raise OSError("Encrypted session storage requires Windows DPAPI")
        self._backup_corrupt()
        from authentication.credentials import _dpapi_protect
        import json
        data = {d: {"cookies": s.cookies, "user_agent": s.user_agent}
                for d, s in self._cache.items()}
        blob = _dpapi_protect(json.dumps(data).encode("utf-8"))
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(blob)
        os.replace(tmp, self._path)

    def save(self, session: BrowserSession) -> bool:
        domain = session.domain.strip().lower().removeprefix("www.")
        session.domain = domain
        self._cache[domain] = session
        try:
            self._save()
        except OSError as e:
            logger.warning("[AUTH] could not persist %s: %s",
                           session.summary(), e)
            return False
        return True

    def get(self, domain: str) -> Optional[BrowserSession]:
        return self._cache.get((domain or "").strip().lower().removeprefix("www."))

    def delete(self, domain: str) -> bool:
        domain = (domain or "").strip().lower().removeprefix("www.")
        if domain not in self._cache:
            return False
        self._cache.pop(domain)
        try:
            self._save()
        except OSError as e:
            logger.warning("[AUTH] could not persist removal: %s", e)
        return True

    def domains(self):
        return sorted(self._cache.keys())


def _cookie_domain_for_url(url: str) -> str:
    """Return a safe parent cookie domain for Netscape cookiejar export."""
    host = (urlsplit(url or "").hostname or "").lower().strip(".")
    if not host:
        return ""
    if host.startswith("www."):
        host = host[4:]
    parts = host.split(".")
    # Use the registrable-like parent domain for common multi-subdomain platforms
    # (e.g. m.facebook.com -> .facebook.com, www.instagram.com -> .instagram.com).
    if len(parts) >= 2 and not all(p.isdigit() for p in parts):
        return "." + ".".join(parts[-2:])
    return host


@contextlib.contextmanager
def temp_netscape_cookiefile(cookie_header: str, target_url: str) -> Iterator[Optional[str]]:
    """Write a Cookie header to a temporary Netscape cookiefile for yt-dlp.

    Always removes the temporary file when the context exits so session cookies
    are never left behind on disk.
    """
    domain = _cookie_domain_for_url(target_url)
    pairs = []
    for raw_part in (cookie_header or "").split(";"):
        part = raw_part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        value = value.strip()
        if name and not any(ch in name or ch in value for ch in ("\r", "\n", "\t")):
            pairs.append((name, value))

    if not domain or not pairs:
        yield None
        return

    path = None
    try:
        fd, path = tempfile.mkstemp(prefix="av_cookies_", suffix=".txt")
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("# Netscape HTTP Cookie File\n")
            include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
            for name, value in pairs:
                fh.write(f"{domain}\t{include_subdomains}\t/\tTRUE\t0\t{name}\t{value}\n")
        yield path
    except OSError:
        yield None
    finally:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
