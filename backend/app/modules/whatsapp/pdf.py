"""Print the invoice to a PDF with headless Chromium (D1; plan §11.2).

- A **new incognito context** for each render: no cookies, no storage, no sign-in. It is closed afterwards.
- The ticket is put into the page's memory before the page loads (``add_init_script``). It is never in a URL.
- Every request is **blocked** except the render page's own files on ``WHATSAPP_RENDER_BASE_URL`` and the one
  ``POST /api/whatsapp/render``: the page can reach no other endpoint and no other site.
- One render at a time (a lock), 30 seconds at most, and the result is checked: a PDF, at most 5 MB, with pages.

Each render runs in a thread with an event loop of its own. On Windows, uvicorn's ``--reload`` mode uses an event loop
that cannot start the browser process; the thread uses one that can. It also keeps the API free to answer the page.
"""
import asyncio
import importlib
import importlib.util
import json
import re
import sys
import threading
from urllib.parse import urlsplit

from app.core.config import settings

RENDER_PATH = "/render/invoice"
API_PATH = "/api/whatsapp/render"
TIMEOUT_S = 30
MAX_BYTES = 5 * 1024 * 1024
READY = "ready"

_lock = threading.Lock()                # one render at a time, in whichever thread
_PAGE = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


NO_PACKAGE = "The PDF printer (the Playwright package) is not installed for this API: install it, then restart the API."
NO_BROWSER = "The PDF printer (Chromium) is not installed on this computer."
NO_PAGE = "The invoice page could not be opened at WHATSAPP_RENDER_BASE_URL: check that the frontend is running there."


class RenderError(Exception):
    """The PDF could not be prepared. ``retryable``: a later attempt may work (the browser, the page, a timeout)."""

    def __init__(self, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


def page_count(data: bytes) -> int:
    return len(_PAGE.findall(data))


def check(data: bytes) -> int:
    """The page count of a valid result; refuses anything that is not a whole, non-empty PDF of at most 5 MB."""
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        raise RenderError("The prepared file is not a PDF.")
    if len(data) > MAX_BYTES:
        raise RenderError("The prepared PDF is larger than 5 MB.", retryable=False)
    pages = page_count(data)
    if pages < 1:
        raise RenderError("The prepared PDF has no pages.")
    return pages


def _origin(url: str) -> tuple[str, str]:
    u = urlsplit(url)
    return u.scheme, u.netloc


def allowed(url: str, method: str, base_url: str) -> bool:
    """Only the render page's own files, and one POST to the render endpoint. Data URIs (the logo) are not requests."""
    if url.startswith("data:"):
        return True
    if _origin(url) != _origin(base_url):
        return False
    path = urlsplit(url).path
    if path.startswith("/api/"):
        return path == API_PATH and method == "POST"
    return True


def installed() -> bool:
    """Whether this API process can import the Playwright package (looked up now, not when the API started)."""
    importlib.invalidate_caches()
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


async def _render(ticket: str, base_url: str, timeout_s: float) -> bytes:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RenderError(NO_PACKAGE, retryable=False) from exc

    deadline_ms = int(timeout_s * 1000)
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(java_script_enabled=True, accept_downloads=False,
                                                    service_workers="block")
                await context.add_init_script(f"window.__SILVIX_RENDER_TICKET__ = {json.dumps(ticket)};")

                async def gate(route):
                    req = route.request
                    if allowed(req.url, req.method, base_url):
                        await route.continue_()
                    else:
                        await route.abort("blockedbyclient")

                await context.route("**/*", gate)
                page = await context.new_page()
                await page.goto(base_url.rstrip("/") + RENDER_PATH, wait_until="domcontentloaded",
                                timeout=deadline_ms)
                await page.wait_for_function("() => document.body && document.body.dataset.renderState",
                                             timeout=deadline_ms)
                state = await page.evaluate("() => document.body.dataset.renderState")
                if state != READY:
                    raise RenderError("The invoice page could not load the bill.")
                await page.emulate_media(media="print")
                data = await page.pdf(prefer_css_page_size=True, print_background=True)
                await context.close()
                return data
            finally:
                await browser.close()
    except RenderError:
        raise
    except PlaywrightError as exc:
        if "Executable doesn't exist" in str(exc):
            raise RenderError(NO_BROWSER, retryable=False) from exc
        if "net::ERR_" in str(exc):                     # the render page itself could not be reached
            raise RenderError(NO_PAGE) from exc
        raise RenderError("Could not prepare the PDF.") from exc


def _run(ticket: str, base_url: str, timeout_s: float) -> bytes:
    with _lock:
        loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        try:
            return loop.run_until_complete(asyncio.wait_for(_render(ticket, base_url, timeout_s), timeout_s + 5))
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise RenderError("Preparing the PDF took too long.") from exc
        finally:
            loop.close()


async def render(ticket: str, *, base_url: str | None = None, timeout_s: float = TIMEOUT_S) -> tuple[bytes, int]:
    """(pdf bytes, page count) of the invoice the ticket opens. One render at a time."""
    base = (base_url if base_url is not None else settings.whatsapp_render_base_url).strip()
    if not base:
        raise RenderError("WHATSAPP_RENDER_BASE_URL is not set.", retryable=False)
    data = await asyncio.to_thread(_run, ticket, base, timeout_s)
    return data, check(data)
