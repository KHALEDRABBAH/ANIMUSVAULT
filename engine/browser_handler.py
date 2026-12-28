"""
Browser handler — Playwright-based download link extraction engine.
Specific support for datanodes.to and similar XFS-based file hosts.
Falls back to generic extraction for unknown sites.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Optional, Dict
from urllib.parse import urlparse, unquote

from PySide6.QtCore import QObject, Signal
from engine.integrity import redact_url, redact_text_urls
import sys

# Fix for PyInstaller: Tell Playwright to look for browsers in the local app data
# instead of inside the frozen _internal directory.
if getattr(sys, 'frozen', False):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(os.environ.get("LOCALAPPDATA", ""), "ms-playwright"))

logger = logging.getLogger(__name__)

STEALTH_JS = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
window.chrome = { runtime: {} };
if (navigator.plugins.length === 0) {
    Object.defineProperty(navigator, 'plugins', {
        get: () => [1, 2, 3],
    });
}
"""

COUNTDOWN_BYPASS_JS = """
(function() {
    const origSetInterval = window.setInterval;
    window.setInterval = function(fn, delay, ...args) {
        return origSetInterval.call(window, fn, Math.min(delay, 10), ...args);
    };
    const origSetTimeout = window.setTimeout;
    window.setTimeout = function(fn, delay, ...args) {
        return origSetTimeout.call(window, fn, Math.min(delay, 10), ...args);
    };
})();
"""


@dataclass
class ExtractionResult:
    original_url: str
    direct_url: Optional[str] = None
    filename: Optional[str] = None
    size: int = 0
    success: bool = False
    error: Optional[str] = None
    cookies: Dict[str, str] = field(default_factory=dict)
    user_agent: Optional[str] = None


class ExtractorSignals(QObject):
    status_update = Signal(str, str)
    page_info = Signal(str, str, int)
    extraction_complete = Signal(str, object)


class BrowserExtractor:
    def __init__(self, url: str, timeout: int = 90, headless: bool = True) -> None:
        self.url = url
        self.timeout = timeout
        self.headless = headless
        self.signals = ExtractorSignals()
        self._stop_event = threading.Event()

    def extract(self) -> ExtractionResult:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return ExtractionResult(original_url=self.url, error="Playwright not installed")

        host = urlparse(self.url).hostname or ""

        try:
            # Use specialized handler for datanodes.to
            if "datanodes.to" in host:
                return self._extract_datanodes()
    
            # Generic handler for other sites
            return self._extract_generic()
        except Exception as e:
            try:
                from playwright._impl._errors import TargetClosedError
                if isinstance(e, TargetClosedError):
                    logger.warning("[BROWSER] Target closed prematurely.")
                    return ExtractionResult(original_url=self.url, error="Browser closed prematurely.")
            except ImportError:
                pass
            logger.error("[BROWSER] Extraction crashed: %s", redact_text_urls(str(e)))
            return ExtractionResult(original_url=self.url, error=f"Extraction failed: {e}")

    def stop(self) -> None:
        self._stop_event.set()

    # ─── DATANODES.TO SPECIFIC HANDLER ─────────────────────────────────

    def _extract_datanodes(self) -> ExtractionResult:
        """
        datanodes.to uses an XFS-based download system:
        1. Load the file page → redirects to /download
        2. Click "Free Download" → starts JS countdown timer
        3. After countdown → click "Start Download" 
        4. POST form with op=download2 → returns JSON {url: "direct_download_url"}
        """
        from playwright.sync_api import sync_playwright

        self.signals.status_update.emit(self.url, "Opening datanodes.to...")
        result = ExtractionResult(original_url=self.url)

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=self.headless,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
                )
                context = browser.new_context(
                    accept_downloads=True,
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )
                context.add_init_script(STEALTH_JS)
                page = context.new_page()

                # Close ad popups automatically
                context.on("page", lambda p: self._close_popup(p))

                # Track download events as fallback
                download_captured = {"url": None}
                def on_download(download):
                    download_captured["url"] = download.url
                    try:
                        download.cancel()
                    except Exception:
                        pass
                page.on("download", on_download)

                # Load the file page
                self.signals.status_update.emit(self.url, "Loading file page...")
                
                # Inject countdown bypass early
                page.on("domcontentloaded", lambda _: self._safe_inject(page, COUNTDOWN_BYPASS_JS))
                
                try:
                    page.goto(self.url, wait_until="load", timeout=30_000)
                except Exception as e:
                    logger.warning("[DATANODES] Goto issue: %s", redact_text_urls(str(e)))

                if not self._safe_wait(page, 2000): return ExtractionResult(original_url=self.url, error='Aborted by user or closed')
                
                # Block ad popups
                self._safe_inject(page, "window.open = () => null;")

                # Extract file info
                info = self._scrape_file_info(page)
                if info:
                    result.filename = info[0]
                    result.size = info[1]
                    self.signals.page_info.emit(self.url, info[0], info[1])

                # Step 1: Click "Free Download" TWICE to bypass ad overlay and start countdown
                self.signals.status_update.emit(self.url, "Starting countdown...")
                free_btn = page.locator("button#method_free, button:has-text('Free Download'), button:has-text('Continue to Download')").first
                
                try:
                    logger.info("[DATANODES] Waiting up to 30s for the first download button to become available...")
                    
                    # Wait for element to exist in DOM, even if hidden
                    free_btn.wait_for(state="attached", timeout=30000)

                    # Wait for it to become enabled by the site's JS
                    for _ in range(30):
                        if free_btn.is_enabled():
                            break
                        if not self._safe_wait(page, 1000): return ExtractionResult(original_url=self.url, error='Aborted by user or closed')

                    # Use Javascript to force click, bypassing playwright visibility/opacity checks
                    page.evaluate("document.getElementById('method_free') && document.getElementById('method_free').click()")
                    if not self._safe_wait(page, 1000): return ExtractionResult(original_url=self.url, error='Aborted by user or closed')
                    page.evaluate("document.getElementById('method_free') && document.getElementById('method_free').click()")
                    logger.info("[DATANODES] Double-clicked Free Download via JS")
                except Exception as e:
                    result.error = f"Could not click Free Download (first step): {redact_text_urls(str(e))}"
                    browser.close()
                    return result

                # Step 2: Wait for button to change to "Start Download"
                self.signals.status_update.emit(self.url, "Waiting for timer...")
                
                for attempt in range(15):  # Max 15 seconds
                    if self._stop_event.is_set():
                        break

                    # Check if button text changed to "Start Download"
                    try:
                        btn_text = page.locator("#downloadbtn, a:has-text('Start Download'), button:has-text('Start Download')").first
                        if btn_text.is_visible(timeout=500):
                            logger.info("[DATANODES] Countdown finished! 'Start Download' visible")
                            break
                        
                        preparing = page.locator("button:has-text('Preparing'), a:has-text('Preparing')").first
                        if preparing.is_visible(timeout=500):
                            self.signals.status_update.emit(self.url, f"Preparing... ({attempt+1}s)")
                    except Exception:
                        pass

                    if not self._safe_wait(page, 1000):
                        return ExtractionResult(original_url=self.url, error="Aborted by user or closed")

                # Step 3: Click "Start Download" to trigger the POST
                self.signals.status_update.emit(self.url, "Clicking Start Download...")
                if not self._safe_wait(page, 1000):
                    return ExtractionResult(original_url=self.url, error="Aborted by user or closed")

                # Intercept the response from the POST
                json_response = {"data": None}
                
                def on_response(response):
                    try:
                        if "datanodes.to" in response.url:
                            ct = response.headers.get("content-type", "")
                            if "json" in ct:
                                body = response.json()
                                if body and isinstance(body, dict) and "url" in body:
                                    json_response["data"] = body
                                    logger.info("[DATANODES] Got JSON response with URL!")
                    except Exception:
                        pass

                page.on("response", on_response)

                # Try clicking the Start Download button (or whatever it's called now)
                clicked = False
                try:
                    # Try JS click first
                    page.evaluate("document.getElementById('downloadbtn') && document.getElementById('downloadbtn').click()")
                    logger.info("[DATANODES] Clicked Start Download button via JS")
                    clicked = True
                except Exception:
                    pass

                if not clicked:
                    try:
                        btn = page.locator("#downloadbtn, a:has-text('Start Download'), button:has-text('Start Download'), button:has-text('Free Download')").first
                        btn.click(force=True)
                        clicked = True
                        logger.info("[DATANODES] Clicked Start Download button via locator force")
                    except Exception:
                        pass

                if not clicked:
                    # Fallback: click any visible download-looking button
                    try:
                        btns = page.locator("button:visible")
                        for i in range(btns.count()):
                            txt = (btns.nth(i).text_content() or "").lower()
                            if "download" in txt or "start" in txt:
                                btns.nth(i).click()
                                clicked = True
                                break
                    except Exception:
                        pass

                # Wait for the JSON response or download event
                self.signals.status_update.emit(self.url, "Waiting for download link...")
                for wait_s in range(20):
                    if self._stop_event.is_set():
                        break

                    if not self._safe_wait(page, 1000):
                        return ExtractionResult(original_url=self.url, error="Aborted by user or closed")

                    if json_response["data"]:
                        url_encoded = json_response["data"].get("url", "")
                        direct_url = unquote(url_encoded)
                        if direct_url:
                            result.direct_url = direct_url
                            result.success = True
                            logger.info("[DATANODES] Direct URL: %s", redact_url(direct_url))
                            break

                    if download_captured["url"]:
                        result.direct_url = download_captured["url"]
                        result.success = True
                        logger.info("[DATANODES] Direct URL from download event: %s",
                                    redact_url(result.direct_url))
                        break

                    # Check if page navigated to a download URL
                    try:
                        current_url = page.url
                        if current_url != self.url and "download" not in urlparse(current_url).path:
                            path = urlparse(current_url).path
                            if any(path.endswith(ext) for ext in ['.rar', '.zip', '.7z', '.bin', '.iso', '.exe']):
                                result.direct_url = current_url
                                result.success = True
                                break
                    except Exception:
                        pass

                # Grab cookies for the download
                if result.success:
                    try:
                        cookies = context.cookies()
                        result.cookies = {c["name"]: c["value"] for c in cookies}
                        result.user_agent = page.evaluate("navigator.userAgent")
                    except Exception:
                        pass

                if not result.success:
                    result.error = "Could not extract download URL from datanodes.to"

                try:
                    browser.close()
                except Exception:
                    pass

                return result

        except Exception as exc:
            logger.error("[DATANODES] Error extracting %s: %s",
                         redact_url(self.url), redact_text_urls(str(exc)))
            return ExtractionResult(original_url=self.url, error=redact_text_urls(str(exc)))

    # ─── GENERIC HANDLER ───────────────────────────────────────────────

    def _extract_generic(self) -> ExtractionResult:
        """Generic extraction for unknown sites: click download buttons, intercept downloads."""
        from playwright.sync_api import sync_playwright

        self.signals.status_update.emit(self.url, "Launching browser extraction...")
        result = ExtractionResult(original_url=self.url)

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=self.headless,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
                )
                context = browser.new_context(
                    accept_downloads=True,
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                )
                context.add_init_script(STEALTH_JS)
                page = context.new_page()
                page.on("domcontentloaded", lambda _: self._safe_inject(page, COUNTDOWN_BYPASS_JS))
                context.on("page", lambda p: self._close_popup(p))

                self.signals.status_update.emit(self.url, "Loading page...")
                try:
                    page.goto(self.url, wait_until="domcontentloaded", timeout=30_000)
                except Exception as e:
                    logger.warning("[BROWSER] Goto issue: %s", redact_text_urls(str(e)))

                # Check for Cloudflare challenge
                if self.headless and self._is_captcha_page(page):
                    logger.info("[BROWSER] Captcha detected, re-launching headful")
                    browser.close()
                    self.headless = False
                    return self._extract_generic()

                info = self._scrape_file_info(page)
                if info:
                    self.signals.page_info.emit(self.url, info[0], info[1])

                self.signals.status_update.emit(self.url, "Finding download links...")
                
                download_done = threading.Event()

                def on_download(download):
                    result.direct_url = download.url
                    result.filename = download.suggested_filename
                    result.success = True
                    try:
                        cookies = context.cookies()
                        result.cookies = {c["name"]: c["value"] for c in cookies}
                    except Exception:
                        pass
                    try:
                        download.cancel()
                    except Exception:
                        pass
                    download_done.set()

                page.on("download", on_download)

                elapsed = 0
                while not download_done.is_set() and elapsed < self.timeout and not self._stop_event.is_set():
                    # Speed up timers
                    try:
                        page.evaluate('''
                            try {
                                if (typeof time !== "undefined") time = 0;
                                if (typeof countdown !== "undefined") countdown = 0;
                                if (typeof seconds !== "undefined") seconds = 0;
                                document.querySelectorAll('button[disabled], input[disabled]').forEach(el => {
                                    el.disabled = false;
                                    el.removeAttribute('disabled');
                                });
                            } catch(e) {}
                        ''')
                    except Exception:
                        pass

                    # Click download buttons
                    try:
                        self._click_download_buttons(page)
                    except Exception:
                        pass

                    if not self._safe_wait(page, 1000):
                        break  # Page closed
                    elapsed += 1

                if result.success:
                    try:
                        result.user_agent = page.evaluate("navigator.userAgent")
                    except Exception:
                        pass

                if not result.success:
                    result.error = f"Extraction timeout after {self.timeout}s"

                try:
                    browser.close()
                except Exception:
                    pass

                return result

        except Exception as exc:
            logger.error("[BROWSER] Error for %s: %s",
                         redact_url(self.url), redact_text_urls(str(exc)))
            return ExtractionResult(original_url=self.url, error=redact_text_urls(str(exc)))

    # ─── HELPER METHODS ───────────────────────────────────────────────

    def _close_popup(self, popup_page) -> None:
        """Close ad popup tabs."""
        try:
            url = popup_page.url
            logger.debug("[BROWSER] Closing popup: %s", redact_url(url))
            popup_page.close()
        except Exception:
            pass

    def _safe_inject(self, page, script: str) -> None:
        try:
            page.evaluate(script)
        except Exception:
            pass

    def _safe_wait(self, page, ms: int = 1000) -> bool:
        try:
            from playwright._impl._errors import TargetClosedError
        except ImportError:
            TargetClosedError = Exception
            
        chunks = ms // 500
        remainder = ms % 500
        
        try:
            for _ in range(max(1, chunks)):
                if self._stop_event.is_set():
                    return False
                page.wait_for_timeout(500)
            if remainder > 0:
                if self._stop_event.is_set():
                    return False
                page.wait_for_timeout(remainder)
            return True
        except TargetClosedError:
            return False
        except Exception:
            return False

    def _is_captcha_page(self, page) -> bool:
        try:
            content = page.content().lower()
            if "cloudflare" in content and ("cf-turnstile" in content or "just a moment" in content):
                try:
                    page.wait_for_selector("text=just a moment", state="hidden", timeout=5000)
                    return False
                except Exception:
                    return True
            return False
        except Exception:
            return False

    def _click_download_buttons(self, page) -> None:
        keywords = ["download", "slow download", "free download", "generate link", 
                     "continue", "get link", "start download", "direct download"]
        for sel in ["button", "a", "input[type='submit']"]:
            try:
                els = page.locator(sel)
                for i in range(els.count()):
                    try:
                        el = els.nth(i)
                        if not el.is_visible(timeout=500):
                            continue
                        txt = (el.text_content() or "").lower().strip()
                        if any(kw in txt for kw in keywords):
                            el.click(force=True, timeout=2000)
                            self._safe_wait(page, 500)
                            return
                    except Exception:
                        continue
            except Exception:
                continue

    def _scrape_file_info(self, page) -> Optional[tuple[str, int]]:
        try:
            filename = None
            size = 0
            for sel in ["h1", ".filename", "[class*='file-name']", ".name"]:
                el = page.query_selector(sel)
                if el:
                    text = el.inner_text().strip()
                    if text and len(text) < 200:
                        filename = text
                        break

            for sel in [".size", "[class*='file-size']", ".filesize"]:
                el = page.query_selector(sel)
                if el:
                    size = self._parse_size(el.inner_text())
                    break

            if not filename:
                filename = self.url.rsplit("/", 1)[-1]
            return (filename, size)
        except Exception:
            return None

    @staticmethod
    def _parse_size(text: str) -> int:
        match = re.search(r"([\d.]+)\s*(TB|GB|MB|KB|B)", text, re.IGNORECASE)
        if not match: return 0
        val = float(match.group(1))
        unit = match.group(2).upper()
        return int(val * {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}[unit])
