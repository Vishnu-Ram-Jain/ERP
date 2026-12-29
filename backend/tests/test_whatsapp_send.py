"""WhatsApp phase 4 (ERP-DEV-097): send requests, the worker's stages, retries, Not confirmed and recovery.

Meta is replaced by ``httpx.MockTransport`` and the browser by a fake renderer: nothing leaves the test process.
Each test drives its own attempts with ``worker.advance`` (other tests' rows are left alone).
"""
import asyncio
import datetime as dt
import json
import sys
import uuid

import httpx
import pytest
from sqlalchemy import select, text, update

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal, engine
from app.modules.whatsapp import client as wa_client
from app.modules.gst import sale_documents as tax_docs
from app.modules.whatsapp import guards, pdf, worker
from app.modules.whatsapp.models import (
    CustomerWhatsAppNumber, READY, RENDERING, SENDING, WhatsAppMediaUpload, WhatsAppMessage,
)
from app.modules.whatsapp.pdf import RenderError
from tests.test_purchase_transaction_type import _h
from tests.test_sales import bill, cancel, example, saved
from tests.test_whatsapp_settings import TOKEN, _save, _user, configured  # noqa: F401  (fixture)

REAL_RENDER = pdf.render
FAKE_PDF = (b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n")
NUMBER = "+919848012345"


class Meta:
    """A fake Graph API. ``plan`` lists what each call answers, by kind ('media' / 'messages'); default: success."""

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.plan: dict[str, list] = {"media": [], "messages": []}

    def handler(self, request: httpx.Request):
        self.calls.append(request)
        kind = "media" if request.url.path.endswith("/media") else "messages"
        step = self.plan[kind].pop(0) if self.plan[kind] else None
        if isinstance(step, Exception):
            raise step
        if isinstance(step, httpx.Response):
            return step
        if kind == "media":
            return httpx.Response(200, json={"id": f"media-{uuid.uuid4().hex[:8]}"})
        return httpx.Response(200, json={"messages": [{"id": f"wamid.{uuid.uuid4().hex}"}]})

    def of(self, kind):
        return [c for c in self.calls if (kind == "media") == c.url.path.endswith("/media")]


def error(status, code, message="refused"):
    return httpx.Response(status, json={"error": {"message": message, "code": int(code), "type": "OAuthException"}})


@pytest.fixture
def meta(monkeypatch):
    m = Meta()
    monkeypatch.setattr(wa_client, "http_client", lambda: httpx.AsyncClient(
        base_url="https://graph.test", transport=httpx.MockTransport(m.handler)))
    return m


@pytest.fixture
def renderer(monkeypatch):
    calls = []

    async def fake(ticket, **kw):
        calls.append(ticket)
        return FAKE_PDF + uuid.uuid4().hex.encode(), 1
    monkeypatch.setattr(pdf, "render", fake)
    return calls


@pytest.fixture
async def on(client, admin_token, configured, meta, renderer):  # noqa: F811
    """The integration switched on (fake .env values, fake Meta, fake browser); switched off again afterwards."""
    h = _h(admin_token)
    r = await _save(client, h, enabled=True)
    assert r.status_code == 200, r.text
    yield h
    r = await _save(client, h, enabled=False, webhooks_enabled=False)
    assert r.status_code == 200, r.text


async def _bill(client, h):
    _, w, _, cust = await example(client, h)
    return await saved(client, h, bill(cust, [w]))


async def send(client, h, sale_id, key=None, **body):
    return await client.post(f"/api/whatsapp/sales/{sale_id}/send",
                             headers={**h, "Idempotency-Key": key or f"wa-{uuid.uuid4().hex}"},
                             json={"recipient": NUMBER, **body})


async def queued(client, h, sale_id, **body) -> dict:
    r = await send(client, h, sale_id, **body)
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "pending"
    return r.json()


async def row(mid) -> WhatsAppMessage:
    async with AsyncSessionLocal() as s:
        return await s.get(WhatsAppMessage, mid)


def later(monkeypatch, minutes):
    """Move the worker's clock on (to pass a backoff)."""
    t = worker.now() + dt.timedelta(minutes=minutes)
    monkeypatch.setattr(worker, "now", lambda: t)


# ------------------------------------------------------------------ the happy path
async def test_send_renders_uploads_and_is_accepted(client, on, meta, renderer):
    h = on
    sale = await _bill(client, h)
    before = (await client.get(f"/api/sales/{sale['id']}", headers=h)).json()
    m = await queued(client, h, sale["id"])
    assert (m["recipient"], m["recipient_source"], m["kind"]) == ("+91 98480 12345", "entered", "send")

    assert await worker.advance(m["id"]) == "accepted"
    r = await row(m["id"])
    assert r.document_id and r.media_upload_id and r.provider_message_id.startswith("wamid.") and r.accepted_at
    assert r.lease_token is None and len(renderer) == 1

    upload, message = meta.of("media")[0], meta.of("messages")[0]
    for call in (upload, message):
        assert call.headers["Authorization"] == f"Bearer {TOKEN}" and TOKEN not in str(call.url)
        assert call.url.path.startswith("/v23.0/1234567890/")
    assert b"application/pdf" in upload.content and f"Invoice {sale['bill_no']}.pdf".encode() in upload.content
    body = json.loads(message.content)
    assert body["to"] == "919848012345" and body["template"]["name"] == "invoice_document"
    assert body["template"]["language"] == {"code": "en"}
    header, values = body["template"]["components"]
    assert header["parameters"][0]["document"]["filename"] == f"Invoice {sale['bill_no']}.pdf"
    texts = [p["text"] for p in values["parameters"]]
    assert texts[0] == "Sale Customer" and texts[2] == sale["bill_no"] and len(texts) == 4
    assert texts[3] == dt.date.fromisoformat(sale["bill_date"]).strftime("%d-%m-%Y") and all(texts)
    assert sale["bill_total"] not in json.dumps(body)                       # no amounts in the message

    after = (await client.get(f"/api/sales/{sale['id']}", headers=h)).json()
    assert after == before                                                    # Sales untouched
    view = (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=h)).json()
    assert view["accepted"] and view["in_flight"] is None and view["attempts"][0]["status"] == "accepted"
    async with AsyncSessionLocal() as s:
        audit = (await s.execute(select(AuditLog).where(AuditLog.entity_type == "whatsapp_message",
                                                        AuditLog.entity_id == m["id"]))).scalar_one()
    assert audit.action == "whatsapp.send_requested" and "98480" not in json.dumps(audit.after)


async def test_idempotency_and_one_attempt_in_flight(client, on, meta):
    h = on
    sale = await _bill(client, h)
    key = f"wa-{uuid.uuid4().hex}"
    first = await send(client, h, sale["id"], key=key)
    again = await send(client, h, sale["id"], key=key)                      # a double click
    assert first.status_code == again.status_code == 202 and first.json()["id"] == again.json()["id"]
    other = await send(client, h, sale["id"], key=key, recipient="+971501234567")
    assert other.status_code == 409 and "already used" in other.json()["message"]
    second = await send(client, h, sale["id"])                              # another employee
    assert second.status_code == 409 and second.json()["message"].startswith("Already being sent by")

    assert await worker.advance(first.json()["id"]) == "accepted"
    dup = await send(client, h, sale["id"])
    assert dup.status_code == 409 and "Send again" in dup.json()["message"]
    resend_only = await _user(client, h, ["whatsapp:send", "sale:read"])
    assert (await send(client, resend_only, sale["id"], kind="resend")).status_code == 403
    again = await queued(client, h, sale["id"], kind="resend")
    assert await worker.advance(again["id"]) == "accepted"
    a, b = await row(first.json()["id"]), await row(again["id"])
    assert a.document_id == b.document_id and a.media_upload_id == b.media_upload_id    # same PDF, same upload
    assert len(meta.of("media")) == 1


async def test_refusals(client, on):
    h = on
    sale = await _bill(client, h)
    bad = await send(client, h, sale["id"], recipient="12345")
    assert bad.status_code == 422
    assert (await send(client, h, sale["id"], kind="retry", retry_of_id=999999)).status_code == 422
    assert (await send(client, h, sale["id"], retry_of_id=1)).status_code == 422
    assert (await send(client, h, sale["id"], kind="resend")).status_code == 409        # nothing accepted yet
    no_key = await client.post(f"/api/whatsapp/sales/{sale['id']}/send", headers=h, json={"recipient": NUMBER})
    assert no_key.status_code == 422

    reader = await _user(client, h, ["sale:read"])
    assert (await send(client, reader, sale["id"])).status_code == 403
    history = await _user(client, h, ["whatsapp_history:read", "sale:read"])
    assert (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=history)).status_code == 200

    r = await cancel(client, h, sale["id"], items_returned=True)
    assert r.status_code == 200, r.text
    refused = await send(client, h, sale["id"])
    assert refused.status_code == 409 and "cancelled" in refused.json()["message"]
    view = (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=h)).json()
    assert not view["eligible"] and "cancelled" in view["reason"]

    other = await _bill(client, h)
    assert (await _save(client, h, enabled=False)).status_code == 200
    off = await send(client, h, other["id"])
    assert off.status_code == 409 and "switched off" in off.json()["message"]
    assert (await _save(client, h, enabled=True)).status_code == 200


async def test_number_sources_no_whatsapp_and_saving(client, on):
    h = on
    sale = await _bill(client, h)
    cid = sale["customer_id"]
    mobile = (await client.get(f"/api/customers/{cid}", headers=h)).json()["mobile"]
    view = (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=h)).json()
    assert view["suggestion"]["source"] == "registered_mobile" and view["suggestion"]["number"] == f"+91{mobile}"

    r = await client.post(f"/api/whatsapp/customers/{cid}/number", headers=h, json={
        "action": "no_whatsapp", "source": "customer_profile", "expected_current_id": None})
    assert r.status_code == 200, r.text
    view = (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=h)).json()
    assert view["no_whatsapp"] and view["suggestion"] is None
    refused = await send(client, h, sale["id"])
    assert refused.status_code == 409 and "No WhatsApp" in refused.json()["message"]

    m = await queued(client, h, sale["id"], save_number=True)
    assert m["number_saved"] and m["recipient_source"] == "entered"
    async with AsyncSessionLocal() as s:
        now = (await s.execute(select(CustomerWhatsAppNumber).where(
            CustomerWhatsAppNumber.customer_id == cid, CustomerWhatsAppNumber.is_current.is_(True)))).scalar_one()
    assert (now.number_e164, now.source, now.source_sale_id) == (NUMBER, "send_dialog", sale["id"])
    assert await worker.advance(m["id"]) == "accepted"
    again = await queued(client, h, sale["id"], kind="resend")
    assert again["recipient_source"] == "stored_whatsapp" and not again["number_saved"]


# ------------------------------------------------------------------ retries and Not confirmed
async def test_upload_is_retried_then_fails(client, on, meta, monkeypatch):
    h = on
    sale = await _bill(client, h)
    meta.plan["media"] = [httpx.ConnectError("down"), error(503, 2, "busy")]
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "uploading"
    r = await row(m["id"])
    assert r.auto_attempts == 1 and r.next_attempt_at is not None and "reached" in r.error_title
    assert await worker.advance(m["id"]) == "uploading"                     # not due yet: nothing happens
    assert len(meta.of("media")) == 1
    later(monkeypatch, 1)
    assert await worker.advance(m["id"]) == "uploading"                     # HTTP 5xx on an upload: safe to repeat
    later(monkeypatch, 4)
    assert await worker.advance(m["id"]) == "accepted"
    assert len(meta.of("media")) == 3

    other = await _bill(client, h)
    meta.plan["media"] = [error(401, 190, "Error validating access token")]
    m2 = await queued(client, h, other["id"])
    assert await worker.advance(m2["id"]) == "failed"
    r = await row(m2["id"])
    assert r.failure_stage == "upload" and r.error_code == "190" and "Admin" in r.error_title
    assert TOKEN not in r.error_title + r.error_detail


@pytest.mark.parametrize("answer, status, stage, text", [
    (error(400, 131026, "Message undeliverable"), "failed", "send", "cannot receive WhatsApp"),
    (error(400, 132001, "Template name does not exist"), "failed", "send", "template is not approved"),
    (error(401, 190, "Invalid OAuth access token"), "failed", "send", "needs the Admin"),
    (httpx.ReadTimeout("slow"), "uncertain", "", "Not confirmed"),
    (error(500, 1, "Internal"), "uncertain", "", "Not confirmed"),
    (httpx.Response(200, text="<html>oops</html>"), "uncertain", "", "Not confirmed"),
    (httpx.Response(200, json={"messages": []}), "uncertain", "", "Not confirmed"),
])
async def test_send_outcomes(client, on, meta, answer, status, stage, text):
    h = on
    sale = await _bill(client, h)
    meta.plan["messages"] = [answer]
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == status
    r = await row(m["id"])
    assert r.failure_stage == stage and text in r.error_title and r.send_started_at is not None
    assert r.provider_message_id is None and r.lease_token is None
    assert await worker.advance(m["id"]) == status and len(meta.of("messages")) == 1   # never repeated


async def test_not_sent_and_throttled_sends_are_repeated(client, on, meta, monkeypatch):
    h = on
    sale = await _bill(client, h)
    meta.plan["messages"] = [httpx.ConnectError("no route"), error(429, 130429, "Rate limit hit")]
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "ready_to_send"
    later(monkeypatch, 1)
    assert await worker.advance(m["id"]) == "ready_to_send"
    later(monkeypatch, 4)
    assert await worker.advance(m["id"]) == "accepted"
    assert len(meta.of("messages")) == 3 and len(meta.of("media")) == 1


async def test_retry_after_not_confirmed_needs_acknowledgement(client, on, meta):
    h = on
    sale = await _bill(client, h)
    meta.plan["messages"] = [httpx.ReadTimeout("slow")]
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "uncertain"
    plain = await send(client, h, sale["id"], kind="retry", retry_of_id=m["id"])
    assert plain.status_code == 409 and plain.json()["details"] == {"needs_acknowledgement": True}
    retry = await queued(client, h, sale["id"], kind="retry", retry_of_id=m["id"], acknowledge_uncertain=True)
    assert retry["acknowledged_uncertain"] and retry["retry_of_id"] == m["id"]
    assert await worker.advance(retry["id"]) == "accepted"
    assert len(meta.of("media")) == 1                                       # the same upload is reused


async def test_bill_cancelled_or_switched_off_after_the_request(client, on, meta):
    h = on
    sale = await _bill(client, h)
    m = await queued(client, h, sale["id"])
    r = await cancel(client, h, sale["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert await worker.advance(m["id"]) == "failed"
    got = await row(m["id"])
    assert (got.failure_stage, got.error_title) == ("eligibility", "The bill was cancelled.") and not meta.calls

    other = await _bill(client, h)
    m2 = await queued(client, h, other["id"])
    assert (await _save(client, h, enabled=False)).status_code == 200
    assert await worker.advance(m2["id"]) == "failed"
    assert "switched off" in (await row(m2["id"])).error_title and not meta.calls
    assert (await _save(client, h, enabled=True)).status_code == 200


async def test_a_bill_cancelled_just_before_the_send_is_claimed_is_never_sent(client, on, meta, monkeypatch):
    """The race: the cancellation commits after the worker's first check and before its claim. The claim takes the
    bill's lock and checks again in the same transaction, so Meta is never asked to send (SQLite and PostgreSQL)."""
    h = on
    sale = await _bill(client, h)
    m = await queued(client, h, sale["id"])
    first_check, cancelled = worker._eligibility, []

    async def check_then_cancel(mid):
        reason = await first_check(mid)
        if mid == m["id"] and not cancelled and (await row(mid)).status == READY:
            r = await cancel(client, h, sale["id"], items_returned=True)
            assert r.status_code == 200, r.text
            cancelled.append(True)
        return reason
    monkeypatch.setattr(worker, "_eligibility", check_then_cancel)
    assert await worker.advance(m["id"]) == "failed"
    got = await row(m["id"])
    assert cancelled and (got.failure_stage, got.error_title) == ("eligibility", "The bill was cancelled.")
    assert not meta.of("messages") and len(meta.of("media")) == 1
    assert got.provider_message_id is None and got.send_started_at is None and got.lease_token is None


async def _ready(client, h):
    """A bill whose attempt is rendered and uploaded: the next stage claims the send."""
    sale = await _bill(client, h)
    m = await queued(client, h, sale["id"])
    await worker._render(m["id"])
    await worker._upload(m["id"])
    assert (await row(m["id"])).status == READY
    return sale, m


async def _preview(client, h, sale_id):
    r = await client.get(f"/api/sales/{sale_id}/cancel-preview", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _none(mid):
    return None


def _pause(monkeypatch, module, name):
    """Hold ``module.name`` (an async function) until ``go`` is set; ``inside`` tells that it was reached."""
    inside, go, real = asyncio.Event(), asyncio.Event(), getattr(module, name)

    async def paused(*args):
        inside.set()
        await go.wait()
        return await real(*args)
    monkeypatch.setattr(module, name, paused)
    return inside, go


async def _lock_waits() -> int | None:
    """How many sessions PostgreSQL reports waiting for a lock (None on SQLite, which cannot tell)."""
    if engine.dialect.name != "postgresql":
        return None
    async with AsyncSessionLocal() as watch:
        return (await watch.execute(text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                         "AND wait_event_type = 'Lock'"))).scalar_one()


async def test_a_cancellation_that_locks_the_bill_first_stops_the_send(client, on, meta, monkeypatch):
    """Cancellation wins: it holds the bill's lock, the claim waits for it, then sees a cancelled bill."""
    h = on
    sale, m = await _ready(client, h)
    monkeypatch.setattr(worker, "_eligibility", _none)            # only the claim checks the bill here
    inside, go = _pause(monkeypatch, tax_docs, "import_guard")    # inside cancel(), under the bill's lock
    cancelling = asyncio.create_task(cancel(client, h, sale["id"], items_returned=True))
    await asyncio.wait_for(inside.wait(), 10)
    sending = asyncio.create_task(worker._send(m["id"]))
    await asyncio.sleep(0.4)
    assert not sending.done()                                     # the claim waits for the bill's lock
    assert await _lock_waits() in (None, 1)
    go.set()
    r = await asyncio.wait_for(cancelling, 10)
    assert r.status_code == 200, r.text
    await asyncio.wait_for(sending, 10)
    got = await row(m["id"])
    assert (got.status, got.failure_stage, got.error_title) == ("failed", "eligibility", "The bill was cancelled.")
    assert not meta.of("messages") and got.send_started_at is None


async def test_a_send_claimed_first_refuses_cancellation_until_meta_answers(client, on, meta, monkeypatch):
    """The claim wins: a cancellation waits for its lock, then is refused (409) while the send is in flight. No lock
    is held during the call to Meta: a cancellation is answered at once while Meta has not answered yet."""
    h = on
    sale, m = await _ready(client, h)
    monkeypatch.setattr(worker, "_eligibility", _none)
    inside, go = _pause(monkeypatch, worker, "_reason")          # inside the claim, after the bill's lock
    in_meta, answer = asyncio.Event(), asyncio.Event()

    async def slow_meta(request):
        in_meta.set()
        await asyncio.wait_for(answer.wait(), 10)
        return meta.handler(request)
    monkeypatch.setattr(wa_client, "http_client", lambda: httpx.AsyncClient(
        base_url="https://graph.test", transport=httpx.MockTransport(slow_meta)))

    sending = asyncio.create_task(worker._send(m["id"]))
    await asyncio.wait_for(inside.wait(), 10)
    cancelling = asyncio.create_task(cancel(client, h, sale["id"], items_returned=True))
    await asyncio.sleep(0.4)
    assert not cancelling.done()                                  # waits for the claim's lock on the bill
    assert await _lock_waits() in (None, 1)
    go.set()
    r = await asyncio.wait_for(cancelling, 10)
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "conflict" and r.json()["details"]["blocked"] == [guards.SENDING_NOW]
    await asyncio.wait_for(in_meta.wait(), 10)
    r = await asyncio.wait_for(cancel(client, h, sale["id"], items_returned=True), 5)   # not blocked by a lock
    assert r.status_code == 409 and guards.SENDING_NOW in r.json()["message"]
    p = await _preview(client, h, sale["id"])
    assert not p["can_cancel"] and guards.SENDING_NOW in p["blocked"]
    answer.set()
    await asyncio.wait_for(sending, 10)
    assert (await row(m["id"])).status == "accepted" and len(meta.of("messages")) == 1
    assert (await cancel(client, h, sale["id"], items_returned=True)).status_code == 200


@pytest.mark.parametrize("outcome, after_send, final", [
    ("accepted", "accepted", "accepted"),
    ("retryable", READY, "failed"),               # the next claim sees the cancelled bill
    ("refused", "failed", "failed"),
    ("not_confirmed", "uncertain", "uncertain"),  # never repeated automatically
])
async def test_cancelling_during_and_after_each_send_outcome(client, on, meta, monkeypatch, outcome, after_send,
                                                            final):
    h = on
    sale, m = await _ready(client, h)
    meta.plan["messages"] = {"accepted": [], "retryable": [httpx.ConnectError("no route")],
                             "refused": [error(400, 131026, "undeliverable")],
                             "not_confirmed": [httpx.ReadTimeout("slow")]}[outcome]
    real, during = wa_client.send_template, {}

    async def cancel_during_the_call(body):
        during["cancel"] = await cancel(client, h, sale["id"], items_returned=True)
        during["preview"] = await _preview(client, h, sale["id"])
        return await real(body)
    monkeypatch.setattr(wa_client, "send_template", cancel_during_the_call)
    await worker._send(m["id"])
    assert during["cancel"].status_code == 409 and during["cancel"].json()["details"]["blocked"] == [guards.SENDING_NOW]
    assert not during["preview"]["can_cancel"]
    assert (await row(m["id"])).status == after_send
    p = await _preview(client, h, sale["id"])
    assert p["can_cancel"] and (guards.NOT_CONFIRMED in p["warnings"]) == (outcome == "not_confirmed")
    r = await cancel(client, h, sale["id"], items_returned=True)
    assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text
    later(monkeypatch, 15)                                        # past any backoff
    assert await worker.advance(m["id"]) == final
    got = await row(m["id"])
    if outcome == "retryable":
        assert (got.failure_stage, got.error_title) == ("eligibility", "The bill was cancelled.")
    assert len(meta.of("messages")) == 1                          # one request to Meta, never repeated


async def test_a_send_stopped_without_an_answer_warns_but_does_not_block_cancellation(client, on, meta):
    """The API stopped during a send: once the lease has run out the bill can be cancelled, with the warning that
    WhatsApp may have accepted the invoice; recovery then marks the attempt Not confirmed, never repeated."""
    h = on
    sale, m = await _ready(client, h)
    past = worker.now() - dt.timedelta(minutes=1)
    async with AsyncSessionLocal() as s:
        await s.execute(update(WhatsAppMessage).where(WhatsAppMessage.id == m["id"]).values(
            status=SENDING, lease_token="dead", lease_until=past, send_started_at=past))
        await s.commit()
    p = await _preview(client, h, sale["id"])
    assert p["can_cancel"] and guards.NOT_CONFIRMED in p["warnings"]
    assert (await cancel(client, h, sale["id"], items_returned=True)).status_code == 200
    await worker.recover()
    assert (await row(m["id"])).status == "uncertain"
    assert await worker.advance(m["id"]) == "uncertain" and not meta.of("messages")


async def test_render_failures(client, on, monkeypatch):
    h = on
    sale = await _bill(client, h)

    async def flaky(ticket, **kw):
        raise RenderError("The invoice page could not load the bill.")
    monkeypatch.setattr(pdf, "render", flaky)
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "pending"
    assert (await row(m["id"])).auto_attempts == 1

    async def broken(ticket, **kw):
        raise RenderError("The prepared PDF is larger than 5 MB.", retryable=False)
    monkeypatch.setattr(pdf, "render", broken)
    later(monkeypatch, 1)
    assert await worker.advance(m["id"]) == "failed"
    assert (await row(m["id"])).failure_stage == "render"


async def test_a_missing_pdf_package_fails_at_once_with_a_clear_message(client, on, meta, monkeypatch):
    """No Playwright package in this API: the attempt fails on its first render, not after three retries."""
    h = on
    m = await queued(client, h, (await _bill(client, h))["id"])
    monkeypatch.setattr(pdf, "render", REAL_RENDER)
    monkeypatch.setitem(sys.modules, "playwright", None)
    monkeypatch.setitem(sys.modules, "playwright.async_api", None)
    assert await worker.advance(m["id"]) == "failed"
    got = await row(m["id"])
    assert (got.failure_stage, got.error_title, got.auto_attempts) == ("render", pdf.NO_PACKAGE[:200], 0)
    assert not meta.calls


async def test_crash_recovery(client, on, meta):
    h = on
    a, b = await _bill(client, h), await _bill(client, h)
    ma, mb = await queued(client, h, a["id"]), await queued(client, h, b["id"])
    past = worker.now() - dt.timedelta(minutes=1)
    async with AsyncSessionLocal() as s:
        await s.execute(update(WhatsAppMessage).where(WhatsAppMessage.id == ma["id"])
                        .values(status=RENDERING, lease_token="dead", lease_until=past))
        await s.execute(update(WhatsAppMessage).where(WhatsAppMessage.id == mb["id"])
                        .values(status=SENDING, lease_token="dead", lease_until=past, send_started_at=past))
        await s.commit()
    assert await worker.recover() >= 2
    assert (await row(ma["id"])).status == "pending"
    rb = await row(mb["id"])
    assert rb.status == "uncertain" and "interrupted" in rb.error_title
    assert await worker.advance(mb["id"]) == "uncertain" and not meta.of("messages")    # never resent by itself
    assert await worker.advance(ma["id"]) == "accepted"


async def test_expired_upload_is_replaced(client, on, meta):
    h = on
    sale = await _bill(client, h)
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "accepted"
    async with AsyncSessionLocal() as s:
        up = await s.get(WhatsAppMediaUpload, (await s.get(WhatsAppMessage, m["id"])).media_upload_id)
        doc_id = up.document_id
    resend = await queued(client, h, sale["id"], kind="resend")
    later_t = worker.now() + dt.timedelta(days=30)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(worker, "now", lambda: later_t)
        assert await worker.advance(resend["id"]) == "accepted"
    r = await row(resend["id"])
    assert r.media_upload_id != up.id and r.document_id == doc_id and len(meta.of("media")) == 2


# ------------------------------------------------------------------ WhatsApp History and the sent PDF (phase 5)
def _today():
    from app.common.dates import business_today
    return business_today().isoformat()


async def test_history_lists_filters_sorts_and_counts(client, on, meta):
    h = on
    ok_sale, bad_sale = await _bill(client, h), await _bill(client, h)
    ok = await queued(client, h, ok_sale["id"])
    assert await worker.advance(ok["id"]) == "accepted"
    meta.plan["messages"] = [error(400, 131026, "undeliverable")]
    bad = await queued(client, h, bad_sale["id"])
    assert await worker.advance(bad["id"]) == "failed"

    day = {"date_from": _today(), "date_to": _today()}
    r = await client.get("/api/whatsapp/messages", headers=h, params={**day, "search": ok_sale["bill_no"]})
    assert r.status_code == 200, r.text
    page = r.json()
    assert [m["id"] for m in page["items"]] == [ok["id"]] and page["total"] == 1
    assert (page["accepted"], page["failed"]) == (1, 0)
    assert page["items"][0]["document"]["file_available"] is True

    both = {**day, "search": ok_sale["bill_no"][:-5]}               # the shared bill-number prefix
    failed = (await client.get("/api/whatsapp/messages", headers=h, params={**both, "status": "failed"})).json()
    assert bad["id"] in [m["id"] for m in failed["items"]] and ok["id"] not in [m["id"] for m in failed["items"]]
    assert failed["accepted"] >= 1 and failed["failed"] >= 1        # counts ignore the status filter

    asc = (await client.get("/api/whatsapp/messages", headers=h,
                            params={**both, "sort_by": "requested_at", "sort_dir": "asc", "page_size": 2000})).json()
    ids = [m["id"] for m in asc["items"]]
    assert ids.index(ok["id"]) < ids.index(bad["id"])

    wrong = await client.get("/api/whatsapp/messages", headers=h, params={"date_from": _today(), "date_to": "2020-01-01"})
    assert wrong.status_code == 422
    sender = await _user(client, h, ["whatsapp:send", "sale:read"])
    assert (await client.get("/api/whatsapp/messages", headers=sender, params=day)).status_code == 403


async def test_sent_pdf_download_and_expiry(client, on, monkeypatch):
    h = on
    sale = await _bill(client, h)
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "accepted"
    r = await client.get(f"/api/whatsapp/messages/{m['id']}/pdf", headers=h)
    assert r.status_code == 200 and r.content.startswith(b"%PDF-")
    assert r.headers["content-type"] == "application/pdf" and "attachment" in r.headers["content-disposition"]
    sender = await _user(client, h, ["whatsapp:send", "sale:read"])
    assert (await client.get(f"/api/whatsapp/messages/{m['id']}/pdf", headers=sender)).status_code == 403

    later(monkeypatch, 91 * 24 * 60)                                 # past the 90 days
    gone = await client.get(f"/api/whatsapp/messages/{m['id']}/pdf", headers=h)
    assert gone.status_code == 410 and gone.json()["code"] == "gone" and "90 days" in gone.json()["message"]

    queued_only = await queued(client, h, (await _bill(client, h))["id"])  # not rendered yet: no PDF
    assert (await client.get(f"/api/whatsapp/messages/{queued_only['id']}/pdf", headers=h)).status_code == 404
    assert (await worker.advance(queued_only["id"])) == "accepted"   # leaves nothing in flight for other tests


async def test_dialog_says_when_the_bill_changed_after_it_was_sent(client, on):
    h = on
    sale = await _bill(client, h)
    m = await queued(client, h, sale["id"])
    assert await worker.advance(m["id"]) == "accepted"
    view = (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=h)).json()
    assert view["accepted"] is True and view["changed_since_sent"] is False
    r = await client.post(f"/api/sales/{sale['id']}/collect", headers={**h, "Idempotency-Key": uuid.uuid4().hex},
                          json={"payments": [{"mode": "Cash", "amount": "100"}]})
    assert r.status_code == 200, r.text
    view = (await client.get(f"/api/whatsapp/sales/{sale['id']}", headers=h)).json()
    assert view["changed_since_sent"] is True                        # the invoice now shows the payment
