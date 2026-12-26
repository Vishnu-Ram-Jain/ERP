"""WhatsApp phase 3 (ERP-DEV-097): render tickets, the render endpoint, PDF revisions and their expiry.

The browser is replaced by a fake renderer here, except in ``test_real_browser_*``, which drives headless Chromium
against a small local page (skipped when Chromium is not installed). Nothing is sent anywhere.
"""
import datetime as dt
import hashlib
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

from app.core.database import AsyncSessionLocal
from app.core.uploads import storage_root
from app.main import app
from app.modules.whatsapp import documents, pdf, render
from app.modules.whatsapp.models import FAILED, RENDERING, SEND, STORED, WhatsAppDocument, WhatsAppMessage, \
    WhatsAppRenderTicket
from app.modules.whatsapp.pdf import RenderError
from tests.test_purchase_transaction_type import _h
from tests.test_sales import bill, cancel, example, saved
from tests.test_sales_edit import edit
from tests.test_sales_stage4 import collect

pytestmark = pytest.mark.asyncio

FAKE_PDF = (b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n")


class FakeRenderer:
    def __init__(self, before=None):
        self.calls, self.before = 0, before

    async def __call__(self, ticket):
        self.calls += 1
        if self.before:
            await self.before()
        return FAKE_PDF + uuid.uuid4().hex.encode(), 1     # each render a different file


async def _bill(client, h, **kw):
    _, w, _, cust = await example(client, h)
    return await saved(client, h, bill(cust, [w], **kw))


async def _message(client, h, sale) -> int:
    me = (await client.get("/api/auth/me", headers=h)).json()
    async with AsyncSessionLocal() as s:
        m = WhatsAppMessage(sale_id=sale["id"], bill_no=sale["bill_no"], customer_id=sale["customer_id"],
                            customer_name="Sale Customer", recipient_e164="+919848012345", recipient_source=STORED,
                            kind=SEND, template_name="t", template_language="en", status=RENDERING,
                            requested_by=me["id"], idempotency_key=uuid.uuid4().hex, request_hash="0" * 64)
        s.add(m)
        await s.commit()
        return m.id


async def _close(message_id):
    """End an attempt, so the bill may have another in flight."""
    async with AsyncSessionLocal() as s:
        await s.execute(update(WhatsAppMessage).where(WhatsAppMessage.id == message_id)
                        .values(status=FAILED, failure_stage="send"))
        await s.commit()


async def _ticket(message_id) -> str:
    async with AsyncSessionLocal() as s:
        t = await render.issue(s, await s.get(WhatsAppMessage, message_id))
        await s.commit()
        return t


def _post(client, ticket=None):
    return client.post("/api/whatsapp/render", headers={render.HEADER: ticket} if ticket is not None else {})


# ------------------------------------------------------------------ tickets and the render endpoint
async def test_ticket_works_once_and_returns_what_print_shows(client, admin_token):
    h = _h(admin_token)
    sale = await _bill(client, h)
    mid = await _message(client, h, sale)
    ticket = await _ticket(mid)
    assert len(ticket) >= 43                                    # 256 bits, URL-safe
    async with AsyncSessionLocal() as s:
        row = (await s.execute(select(WhatsAppRenderTicket).where(WhatsAppRenderTicket.message_id == mid))).scalar_one()
        assert row.ticket_hash == hashlib.sha256(ticket.encode()).hexdigest() and row.used_at is None
        assert dt.timedelta(seconds=59) <= row.expires_at - row.created_at <= dt.timedelta(seconds=61)
        assert ticket not in json.dumps({c.name: str(getattr(row, c.name)) for c in row.__table__.columns})

    r = await _post(client, ticket)
    assert r.status_code == 200, r.text
    for k, v in {"cache-control": "no-store", "pragma": "no-cache", "referrer-policy": "no-referrer",
                 "x-robots-tag": "noindex"}.items():
        assert r.headers[k] == v
    printed = (await client.get(f"/api/sales/{sale['id']}/invoice", headers=h)).json()
    body = r.json()
    assert body["invoice"] == printed["invoice"] and body["settings"] == printed["settings"]
    assert body["settings_version"] == printed["settings_version"]
    assert body["logo"] is None and body["coupon"] is None     # no logo saved; no line discount
    # Invoice formats (owner 2026-12-24): the digital copy's images travel as data URIs; no storage key is sent.
    assert body["heading_artwork"] is None and body["watermark"] is None and "assets" not in body["settings"]

    again = await _post(client, ticket)                          # single use
    assert again.status_code == 404 and again.json()["message"] == "Not found"


async def test_missing_wrong_expired_or_foreign_tickets_tell_nothing(client, admin_token):
    h = _h(admin_token)
    sale = await _bill(client, h)
    mid = await _message(client, h, sale)
    for t in (None, "", "x" * 43, "x" * 200):
        r = await _post(client, t)
        assert (r.status_code, r.json()["message"]) == (404, "Not found")

    expired = await _ticket(mid)
    async with AsyncSessionLocal() as s:
        await s.execute(update(WhatsAppRenderTicket).where(WhatsAppRenderTicket.ticket_hash == render.digest(expired))
                        .values(expires_at=render.now() - dt.timedelta(seconds=1)))
        await s.commit()
    assert (await _post(client, expired)).status_code == 404

    other = await _bill(client, h)                               # a ticket names its message's bill only
    async with AsyncSessionLocal() as s:
        s.add(WhatsAppRenderTicket(ticket_hash=render.digest("foreign-ticket"), sale_id=other["id"], message_id=mid,
                                   created_at=render.now(), expires_at=render.now() + render.TICKET_TTL))
        await s.commit()
    assert (await _post(client, "foreign-ticket")).status_code == 404

    remote = AsyncClient(transport=ASGITransport(app=app, client=("10.1.2.3", 5000)), base_url="http://test")
    async with remote:
        good = await _ticket(mid)
        assert (await _post(remote, good)).status_code == 404     # local callers only
    assert (await _post(client, good)).status_code == 200         # not spent by the refused call


async def test_old_tickets_are_purged(client, admin_token):
    h = _h(admin_token)
    mid = await _message(client, h, await _bill(client, h))
    old, new = await _ticket(mid), await _ticket(mid)
    async with AsyncSessionLocal() as s:
        await s.execute(update(WhatsAppRenderTicket).where(WhatsAppRenderTicket.ticket_hash == render.digest(old))
                        .values(created_at=render.now() - dt.timedelta(days=2)))
        assert await render.purge(s) >= 1
        await s.commit()
        left = set((await s.execute(select(WhatsAppRenderTicket.ticket_hash)
                                    .where(WhatsAppRenderTicket.message_id == mid))).scalars())
    assert left == {render.digest(new)}


# ------------------------------------------------------------------ documents
def _file(doc) -> bytes:
    return (storage_root() / doc.storage_key).read_bytes()


async def test_revisions_follow_the_bill_and_never_change(client, admin_token):
    h = _h(admin_token)
    sale = await _bill(client, h)
    fake = FakeRenderer()
    m1 = await _message(client, h, sale)
    d1 = await documents.prepare(m1, renderer=fake)
    first = _file(d1)
    assert (d1.revision_no, d1.is_revised, d1.page_count, fake.calls) == (1, False, 1, 1)
    assert d1.sha256 == hashlib.sha256(first).hexdigest() and d1.size_bytes == len(first)
    assert d1.storage_key.startswith(f"whatsapp/{sale['id']}/") and d1.paper_size == "A4"
    assert (d1.file_expires_at - d1.created_at).days == 90
    assert documents.file_name(d1) == f"Invoice {sale['bill_no']}.pdf"
    async with AsyncSessionLocal() as s:
        assert (await s.get(WhatsAppMessage, m1)).document_id == d1.id
    assert (await documents.prepare(m1, renderer=fake)).id == d1.id and fake.calls == 1      # a retry reuses it

    # Invoice formats (owner 2026-12-24, §8): a print-settings change makes a later send a new revision in the new
    # layout; revision 1 (already made, perhaps sent) is untouched and never sent again because of it.
    ps = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    r = await client.put("/api/print-settings/sale_invoice", headers=h,
                         json={"base_version": ps["version"], "settings": ps["settings"]})
    assert r.status_code == 200, r.text
    await _close(m1)
    m2 = await _message(client, h, sale)
    dl = await documents.prepare(m2, renderer=fake)
    assert (dl.revision_no, dl.print_settings_version, fake.calls) == (2, r.json()["version"], 2)
    assert dl.paper_size == "A4" and _file(d1) == first
    async with AsyncSessionLocal() as s:
        assert (await s.get(WhatsAppMessage, m1)).document_id == d1.id               # the first attempt keeps its PDF

    # A collection changes the invoice (payments, balance): a new revision; the earlier ones are untouched.
    r = await collect(client, h, sale["id"], [{"mode": "Cash", "amount": "10"}])
    assert r.status_code in (200, 201), r.text
    await _close(m2)
    m3 = await _message(client, h, sale)
    d2 = await documents.prepare(m3, renderer=fake)
    assert (d2.revision_no, d2.is_revised, fake.calls) == (3, False, 3)
    assert _file(d1) == first and d2.storage_key != d1.storage_key

    # An edit: a revised invoice.
    r = await edit(client, h, sale, remark="WhatsApp revision")
    assert r.status_code == 200, r.text
    await _close(m3)
    m4 = await _message(client, h, sale)
    d3 = await documents.prepare(m4, renderer=fake)
    assert (d3.revision_no, d3.is_revised) == (4, True)
    assert documents.file_name(d3) == f"Invoice {sale['bill_no']} (revised).pdf"

    # A prepared PDF row cannot be changed (database trigger).
    async with AsyncSessionLocal() as s:
        with pytest.raises(Exception):
            await s.execute(update(WhatsAppDocument).where(WhatsAppDocument.id == d1.id).values(sha256="0" * 64))
            await s.commit()


async def test_cancelled_bill_is_never_rendered(client, admin_token):
    h = _h(admin_token)
    sale = await _bill(client, h)
    mid = await _message(client, h, sale)
    r = await cancel(client, h, sale["id"], items_returned=True)
    assert r.status_code == 200, r.text
    fake = FakeRenderer()
    with pytest.raises(documents.NotEligible) as e:
        await documents.prepare(mid, renderer=fake)
    assert not e.value.retryable and fake.calls == 0


async def test_failed_or_overtaken_render_leaves_no_file(client, admin_token):
    h = _h(admin_token)
    sale = await _bill(client, h)
    folder = storage_root() / "whatsapp" / str(sale["id"])
    mid = await _message(client, h, sale)

    async def broken(ticket):
        raise RenderError("Could not prepare the PDF.")
    with pytest.raises(RenderError):
        await documents.prepare(mid, renderer=broken)

    async def pay_meanwhile():                                   # the bill changes while the browser works
        r = await collect(client, h, sale["id"], [{"mode": "Cash", "amount": "5"}])
        assert r.status_code in (200, 201), r.text
    with pytest.raises(RenderError, match="changed while"):
        await documents.prepare(mid, renderer=FakeRenderer(before=pay_meanwhile))

    assert not folder.exists() or not any(folder.iterdir())
    async with AsyncSessionLocal() as s:
        assert (await s.execute(select(WhatsAppDocument).where(WhatsAppDocument.sale_id == sale["id"]))).first() is None
        assert (await s.get(WhatsAppMessage, mid)).document_id is None


async def test_files_expire_and_rows_stay(client, admin_token, monkeypatch):
    h = _h(admin_token)
    sale = await _bill(client, h)
    fake = FakeRenderer()
    mid = await _message(client, h, sale)
    d1 = await documents.prepare(mid, renderer=fake)
    later = render.now() + dt.timedelta(days=91)
    monkeypatch.setattr(render, "now", lambda: later)
    async with AsyncSessionLocal() as s:
        assert await documents.remove_expired(s) >= 1
        await s.commit()
        row = await s.get(WhatsAppDocument, d1.id)
        assert row.file_deleted_at is not None and row.sha256 == d1.sha256
    assert not (storage_root() / d1.storage_key).exists()
    monkeypatch.undo()
    await _close(mid)
    d2 = await documents.prepare(await _message(client, h, sale), renderer=fake)    # file gone: a new revision
    assert d2.revision_no == 2 and fake.calls == 2


# ------------------------------------------------------------------ the renderer
async def test_only_the_render_page_and_its_one_call_are_allowed():
    base = "http://127.0.0.1:5173"
    assert pdf.allowed(f"{base}/render/invoice", "GET", base)
    assert pdf.allowed(f"{base}/src/main.tsx", "GET", base)
    assert pdf.allowed(f"{base}/api/whatsapp/render", "POST", base)
    assert pdf.allowed("data:image/png;base64,AAAA", "GET", base)
    for url, method in ((f"{base}/api/whatsapp/render", "GET"), (f"{base}/api/sales/1/invoice", "GET"),
                        (f"{base}/api/auth/me", "GET"), (f"{base}/api/print-settings/sale_invoice/logo", "GET"),
                        ("http://127.0.0.1:8000/api/whatsapp/render", "POST"), ("https://example.com/x.js", "GET"),
                        ("https://127.0.0.1:5173/render/invoice", "GET")):
        assert not pdf.allowed(url, method, base), url


async def test_output_checks():
    assert pdf.check(FAKE_PDF) == 1
    for bad in (b"<html></html>", b"%PDF-1.4 no end", b"%PDF-1.4\n%%EOF"):
        with pytest.raises(RenderError):
            pdf.check(bad)
    with pytest.raises(RenderError) as e:
        pdf.check(FAKE_PDF[:-6] + b" " * pdf.MAX_BYTES + b"%%EOF\n")
    assert not e.value.retryable


# ------------------------------------------------------------------ real headless Chromium (skipped if absent)
PAGE = """<!doctype html><html><head><title>render</title></head><body><div id="out">loading</div><script>
(async () => {
  const t = window.__SILVIX_RENDER_TICKET__;
  for (const u of ["/api/sales/1/invoice", "/api/auth/me", "https://example.com/beacon"]) {
    try { await fetch(u); } catch (e) {}
  }
  try {
    const r = await fetch("/api/whatsapp/render", {method: "POST", headers: {"X-Render-Ticket": t || ""}});
    const j = await r.json();
    document.getElementById("out").textContent = "Invoice " + j.bill_no;
    document.body.dataset.renderState = j.ok ? "ready" : "error";
  } catch (e) { document.body.dataset.renderState = "error"; }
})();
</script></body></html>"""


class _Site:
    """A stand-in for the frontend: serves the render page and answers the render call; records every request."""

    def __init__(self, ok=True, page=PAGE):
        seen, page = [], page.encode()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, ctype):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                seen.append(("GET", self.path, dict(self.headers)))
                self._send(page if self.path == "/render/invoice" else b"{}", "text/html" if
                           self.path == "/render/invoice" else "application/json")

            def do_POST(self):
                seen.append(("POST", self.path, dict(self.headers)))
                self._send(json.dumps({"ok": ok, "bill_no": "MS0001"}).encode(), "application/json")

        self.seen = seen
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


async def _real(ticket, site):
    try:
        return await pdf.render(ticket, base_url=site.base, timeout_s=30)
    except RenderError as exc:
        if "not installed" in str(exc):
            pytest.skip("Chromium is not installed (python -m playwright install chromium --only-shell)")
        raise


async def test_real_browser_isolated_render():
    site = _Site()
    try:
        ticket = "t-" + uuid.uuid4().hex
        data, pages = await _real(ticket, site)
        assert data.startswith(b"%PDF-") and pages == 1
        paths = [(m, p) for m, p, _ in site.seen]
        assert ("GET", "/render/invoice") in paths and ("POST", "/api/whatsapp/render") in paths
        assert ("GET", "/api/sales/1/invoice") not in paths and ("GET", "/api/auth/me") not in paths
        post = next(hd for m, p, hd in site.seen if m == "POST")
        assert post.get("X-Render-Ticket") == ticket
        assert all(ticket not in p for _, p, _ in site.seen)                    # never in a URL
        assert all("Authorization" not in hd and "Cookie" not in hd for _, _, hd in site.seen)
    finally:
        site.close()


async def test_render_deadlines_follow_the_timeout():
    """60 s per browser step (the browser start included: its own default is 30 s), and a page that never says it is
    ready ends as "took too long" within the render's own bound, not as a wait without end."""
    import time
    assert (pdf.TIMEOUT_S, pdf.RENDER_EXTRA_S, pdf.LOCK_EXTRA_S, pdf.THREAD_EXTRA_S) == (60, 5, 10, 10)
    site = _Site(page="<!doctype html><html><body>never ready</body></html>")
    try:
        started = time.monotonic()
        with pytest.raises(RenderError, match="took too long") as e:
            try:
                await pdf.render("t-" + uuid.uuid4().hex, base_url=site.base, timeout_s=2)
            except RenderError as exc:
                if "not installed" in str(exc):
                    pytest.skip("Chromium is not installed (python -m playwright install chromium --only-shell)")
                raise
        assert e.value.retryable and time.monotonic() - started < 2 + pdf.RENDER_EXTRA_S + 3
    finally:
        site.close()


async def test_a_render_that_never_ends_cannot_hold_the_api(monkeypatch):
    """The last-resort bounds: a later render does not wait for a stuck one without end, and the API does not wait for
    a render thread that does not come back."""
    import time
    monkeypatch.setattr(pdf, "LOCK_EXTRA_S", 0)
    monkeypatch.setattr(pdf, "RENDER_EXTRA_S", 0)
    monkeypatch.setattr(pdf, "THREAD_EXTRA_S", 0.2)
    assert pdf._lock.acquire(timeout=5)                         # an earlier render that holds the printer
    try:
        with pytest.raises(RenderError, match="still busy") as e:
            await pdf.render("t-1", base_url="http://127.0.0.1:9", timeout_s=0.3)
        assert e.value.retryable
    finally:
        pdf._lock.release()
    monkeypatch.setattr(pdf, "_run", lambda *a: time.sleep(3))  # a render thread that does not come back in time
    started = time.monotonic()
    with pytest.raises(RenderError, match="took too long"):
        await pdf.render("t-2", base_url="http://127.0.0.1:9", timeout_s=0.3)
    assert time.monotonic() - started < 2


async def test_real_browser_page_error_is_a_render_error():
    site = _Site(ok=False)
    try:
        with pytest.raises(RenderError, match="could not load the bill"):
            await _real("t-" + uuid.uuid4().hex, site)
    finally:
        site.close()
