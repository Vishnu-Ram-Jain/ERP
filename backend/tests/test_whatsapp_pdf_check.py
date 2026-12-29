"""The PDF printer check (Settings -> WhatsApp Integration; docs/WHATSAPP_MODULE.md §10d).

A sample invoice is printed with the current print settings; nothing is sent to Meta, no WhatsApp row and no file is
created. Meta's client is replaced by a recording ``httpx.MockTransport`` that must stay unused."""
import datetime as dt
import sys
import uuid

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.audit.models import AuditLog
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.uploads import storage_root
from app.main import app
from app.modules.whatsapp import client as wa_client
from app.modules.whatsapp import pdf, preflight, render
from app.modules.whatsapp.models import (
    WhatsAppDocument, WhatsAppMediaUpload, WhatsAppMessage, WhatsAppRenderTicket,
)
from tests.test_whatsapp_render import FAKE_PDF, _post
from tests.test_whatsapp_settings import _h, _user
from tests import _clock

pytestmark = pytest.mark.asyncio

CHECK = "/api/whatsapp/settings/pdf-check"
REAL_RENDER = pdf.render
TABLES = (WhatsAppMessage, WhatsAppDocument, WhatsAppMediaUpload, WhatsAppRenderTicket)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """A fresh process state for each test, and a Meta stand-in that records any request (none is expected)."""
    monkeypatch.setattr(preflight, "_last", dict(preflight._last, state="not_checked", checked_at=None, pages=None,
                                                 size_bytes=None, duration_ms=None, message=preflight.NOT_CHECKED))
    monkeypatch.setattr(preflight, "_tickets", {})
    monkeypatch.setattr(preflight, "_busy", False)
    seen = []
    monkeypatch.setattr(wa_client, "http_client", lambda: httpx.AsyncClient(
        base_url="https://graph.test", transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(500))))
    yield seen
    assert not seen, "the PDF printer check called Meta"


async def _counts() -> tuple:
    async with AsyncSessionLocal() as s:
        return tuple([(await s.execute(select(func.count()).select_from(t))).scalar_one() for t in TABLES])


def _files() -> set:
    root = storage_root() / "whatsapp"
    return {p for p in root.rglob("*") if p.is_file()} if root.exists() else set()


async def test_the_check_prints_the_sample_with_the_current_print_settings_and_keeps_nothing(client, admin_token,
                                                                                              monkeypatch):
    h = _h(admin_token)
    shop = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()["settings"]
    before, files = await _counts(), _files()
    seen = {}

    async def browser(ticket, **kw):                 # the render page's one call, as the headless browser makes it
        r = await _post(client, ticket)
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "no-store"
        seen.update(r.json())
        assert (await _post(client, ticket)).status_code == 404       # one use
        return FAKE_PDF, 1
    monkeypatch.setattr(pdf, "render", browser)
    r = await client.post(CHECK, headers=h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["state"], out["pages"], out["size_bytes"]) == ("ok", 1, len(FAKE_PDF))
    assert out["package_installed"] is True and out["duration_ms"] >= 0 and out["checked_at"]
    inv = seen["invoice"]
    assert (inv["bill_no"], inv["buyer"]["name"], len(inv["lines"])) == ("SAMPLE", "Sample Customer", 1)
    assert inv["seller"]["name"] == shop["general"]["company_name"] and seen["settings"] == shop
    assert seen["coupon"] is None
    assert await _counts() == before and _files() == files            # no WhatsApp row, no file
    assert preflight._tickets == {}
    got = (await client.get("/api/whatsapp/settings", headers=h)).json()["pdf_printer"]
    assert got["state"] == "ok" and got["pages"] == 1
    async with AsyncSessionLocal() as s:
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "pdf_check")
                                 .order_by(AuditLog.id.desc()))).scalars().first()
    assert audit.entity_type == "whatsapp_settings" and audit.after["ok"] is True


async def test_works_before_meta_is_configured_and_needs_the_settings_permission(client, admin_token, monkeypatch):
    h = _h(admin_token)
    assert not (await client.get("/api/whatsapp/settings", headers=h)).json()["configuration"]["configured"]
    monkeypatch.setattr(pdf, "render", lambda ticket, **kw: _fake())
    other = await _user(client, h, ["whatsapp:send", "whatsapp:resend", "whatsapp_history:read", "sale:read"])
    r = await client.post(CHECK, headers=other)
    assert r.status_code == 403 and r.json()["code"] == "permission_denied"
    manager = await _user(client, h, ["whatsapp_settings:manage"])
    assert (await client.post(CHECK, headers=manager)).json()["state"] == "ok"


async def _fake():
    return FAKE_PDF, 1


async def test_status_belongs_to_this_process(client, admin_token, monkeypatch):
    h = _h(admin_token)
    got = (await client.get("/api/whatsapp/settings", headers=h)).json()["pdf_printer"]
    assert got == {"state": "not_checked", "checked_at": None, "pages": None, "size_bytes": None,
                   "duration_ms": None, "message": "Not checked since the API started.", "package_installed": True}
    monkeypatch.setitem(sys.modules, "playwright", None)                # as if the package were not installed
    assert (await client.get("/api/whatsapp/settings", headers=h)).json()["pdf_printer"]["package_installed"] is False


async def test_a_missing_render_address_package_or_browser_is_explained(client, admin_token, monkeypatch, tmp_path):
    h = _h(admin_token)
    monkeypatch.setattr(pdf, "render", REAL_RENDER)
    monkeypatch.setattr(settings, "whatsapp_render_base_url", "")
    out = (await client.post(CHECK, headers=h)).json()
    assert (out["state"], out["message"]) == ("failed", "WHATSAPP_RENDER_BASE_URL is not set.")

    monkeypatch.setattr(settings, "whatsapp_render_base_url", "http://127.0.0.1:9")
    with monkeypatch.context() as m:
        m.setitem(sys.modules, "playwright", None)
        m.setitem(sys.modules, "playwright.async_api", None)
        out = (await client.post(CHECK, headers=h)).json()
    assert (out["state"], out["message"]) == ("failed", pdf.NO_PACKAGE)
    assert "Playwright" in out["message"] and "restart the API" in out["message"]

    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path))       # an empty browser folder
    out = (await client.post(CHECK, headers=h)).json()
    assert (out["state"], out["message"]) == ("failed", pdf.NO_BROWSER)
    async with AsyncSessionLocal() as s:
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "pdf_check")
                                 .order_by(AuditLog.id.desc()))).scalars().first()
    assert audit.after == {"ok": False, "detail": pdf.NO_BROWSER}


async def test_an_unreachable_render_page_is_explained(client, admin_token, monkeypatch):
    monkeypatch.setattr(pdf, "render", REAL_RENDER)
    monkeypatch.setattr(settings, "whatsapp_render_base_url", "http://127.0.0.1:9")    # nothing listens there
    out = (await client.post(CHECK, headers=_h(admin_token))).json()
    if out["message"] == pdf.NO_BROWSER:
        pytest.skip("Chromium is not installed (python -m playwright install chromium --only-shell)")
    assert (out["state"], out["message"]) == ("failed", pdf.NO_PAGE)


async def test_check_tickets_are_one_use_short_lived_and_local_only(client, monkeypatch):
    t = preflight.issue()
    assert preflight.consume(t) and not preflight.consume(t)
    assert not preflight.consume(None) and not preflight.consume("") and not preflight.consume("x" * 101)
    assert not preflight.consume("t-" + uuid.uuid4().hex)
    late = preflight.issue()
    with monkeypatch.context() as m:
        m.setattr(render, "now", lambda: _clock.now() + dt.timedelta(seconds=61))
        assert not preflight.consume(late)
    remote = AsyncClient(transport=ASGITransport(app=app, client=("10.1.2.3", 5000)), base_url="http://test")
    far = preflight.issue()
    async with remote:
        r = await remote.post("/api/whatsapp/render", headers={render.HEADER: far})
    assert r.status_code == 404 and r.json()["message"] == render.NO_TICKET
    assert far and render.digest(far) in preflight._tickets           # a remote caller cannot even spend it


@pytest.mark.parametrize("spent, expected", [(False, preflight.NOT_REACHED), (True, pdf.PAGE_ERROR)])
async def test_a_page_whose_call_never_reached_this_api_is_named(client, admin_token, monkeypatch, spent, expected):
    """Two API processes (--workers): the page's call reaches the other one, which does not know the ticket."""
    async def page_failed(ticket, **kw):
        if spent:
            await _post(client, ticket)                       # reached this process, then the page failed
        raise pdf.RenderError(pdf.PAGE_ERROR)
    monkeypatch.setattr(pdf, "render", page_failed)
    out = (await client.post(CHECK, headers=_h(admin_token))).json()
    assert (out["state"], out["message"]) == ("failed", expected)
    assert "--workers" in preflight.NOT_REACHED and preflight._tickets == {}


async def test_a_check_that_takes_too_long_answers_and_frees_the_next_one(client, admin_token, monkeypatch):
    async def slow(ticket, **kw):
        raise pdf.RenderError(pdf.TOO_SLOW)
    monkeypatch.setattr(pdf, "render", slow)
    out = (await client.post(CHECK, headers=_h(admin_token))).json()
    assert (out["state"], out["message"]) == ("failed", "Preparing the PDF took too long.")
    assert preflight._busy is False
    monkeypatch.setattr(pdf, "render", lambda ticket, **kw: _fake())
    assert (await client.post(CHECK, headers=_h(admin_token))).json()["state"] == "ok"


async def test_one_check_at_a_time(client, admin_token, monkeypatch):
    monkeypatch.setattr(preflight, "_busy", True)
    r = await client.post(CHECK, headers=_h(admin_token))
    assert r.status_code == 409 and r.json()["message"] == "A PDF printer check is already running."
