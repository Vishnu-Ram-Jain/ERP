"""WhatsApp phase 4b (ERP-DEV-097): the delivery-status webhook, built in V1 and switched off by default.

Reports are signed here with the test app secret exactly as Meta signs them (HMAC-SHA256 of the raw body). The
secrets are set on the in-memory settings object only; nothing is sent anywhere.
"""
import datetime as dt
import hashlib
import hmac
import json
import uuid

import pytest
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.modules.whatsapp.models import ACCEPTED, SEND, STORED, WhatsAppMessage, WhatsAppSettings, WhatsAppStatusEvent
from tests.test_purchase_transaction_type import _h
from tests.test_sales import bill, example, saved
from tests.test_whatsapp_settings import APP_SECRET, VERIFY, _save, configured, webhook_secrets  # noqa: F401
from tests import _clock

URL = "/api/whatsapp/webhook"
PHONE_ID = "1234567890"                       # the ``configured`` fixture's phone number id


def sign(body: bytes, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def report(*statuses, phone_id=PHONE_ID, messages=None) -> bytes:
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "919000000000",
                                                           "phone_number_id": phone_id},
             "statuses": list(statuses)}
    if messages:
        value["messages"] = messages
    return json.dumps({"object": "whatsapp_business_account",
                       "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": value}]}]}).encode()


def status(wamid, name, at=None, error=None) -> dict:
    s = {"id": wamid, "status": name, "timestamp": str(int(at or _clock.now().timestamp())), "recipient_id": "919848012345"}
    if error:
        s["errors"] = [{"code": error[0], "title": error[1], "message": error[1]}]
    return s


async def post(client, body: bytes, signature: str | None = "auto"):
    headers = {"Content-Type": "application/json"}
    if signature == "auto":
        headers["X-Hub-Signature-256"] = sign(body)
    elif signature is not None:
        headers["X-Hub-Signature-256"] = signature
    return await client.post(URL, content=body, headers=headers)


@pytest.fixture
async def on(client, admin_token, configured, webhook_secrets):  # noqa: F811
    h = _h(admin_token)
    r = await _save(client, h, enabled=True, webhooks_enabled=True)
    assert r.status_code == 200, r.text
    yield h
    r = await _save(client, h, enabled=False, webhooks_enabled=False)
    assert r.status_code == 200, r.text


async def accepted(client, h) -> tuple[int, str]:
    """An attempt WhatsApp accepted (as the worker leaves it), with its Meta message id."""
    _, w, _, cust = await example(client, h)
    sale = await saved(client, h, bill(cust, [w]))
    me = (await client.get("/api/auth/me", headers=h)).json()
    wamid = f"wamid.{uuid.uuid4().hex}"
    async with AsyncSessionLocal() as s:
        m = WhatsAppMessage(sale_id=sale["id"], bill_no=sale["bill_no"], customer_id=cust, customer_name="Sale Customer",
                            recipient_e164="+919848012345", recipient_source=STORED, kind=SEND, template_name="t",
                            template_language="en", status=ACCEPTED, provider_message_id=wamid,
                            accepted_at=_clock.now(), requested_by=me["id"],
                            idempotency_key=uuid.uuid4().hex, request_hash="0" * 64)
        s.add(m)
        await s.commit()
        return m.id, wamid


async def msg(mid) -> WhatsAppMessage:
    async with AsyncSessionLocal() as s:
        return await s.get(WhatsAppMessage, mid)


async def events(wamid) -> list[WhatsAppStatusEvent]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(WhatsAppStatusEvent).where(WhatsAppStatusEvent.provider_message_id == wamid)
                                     .order_by(WhatsAppStatusEvent.id))).scalars())


# ------------------------------------------------------------------ switched off: the address does not exist
async def test_off_answers_404_to_everything(client, admin_token, configured, webhook_secrets):  # noqa: F811
    body = report(status("wamid.x", "delivered"))
    assert (await post(client, body)).status_code == 404
    r = await client.get(URL, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"})
    assert r.status_code == 404
    async with AsyncSessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(WhatsAppStatusEvent)
                                .where(WhatsAppStatusEvent.provider_message_id == "wamid.x"))).scalar_one() == 0


# ------------------------------------------------------------------ switched on
async def test_handshake(client, on):
    ok = await client.get(URL, params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"})
    assert ok.status_code == 200 and ok.text == "1158201444" and ok.headers["content-type"].startswith("text/plain")
    for params in ({"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"},
                   {"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"},
                   {"hub.mode": "subscribe", "hub.challenge": "1"}):
        assert (await client.get(URL, params=params)).status_code == 403


async def test_unsigned_or_wrongly_signed_reports_are_refused(client, on):
    mid, wamid = await accepted(client, on)
    body = report(status(wamid, "delivered"))
    for sig in (None, "", "sha256=00", sign(body, "another-secret"), sign(body + b" ")):
        assert (await post(client, body, sig)).status_code == 403
    assert await events(wamid) == [] and (await msg(mid)).status == "accepted"
    big = b"{" + b" " * (1024 * 1024) + b"}"
    assert (await post(client, big)).status_code == 413


async def test_statuses_move_forward_once_each(client, on):
    mid, wamid = await accepted(client, on)
    async with AsyncSessionLocal() as s:
        version = (await s.get(WhatsAppSettings, 1)).version
    t = int(_clock.now().timestamp())
    r = await post(client, report(status(wamid, "sent", t), status(wamid, "delivered", t + 2)))
    assert r.status_code == 200, r.text
    m = await msg(mid)
    assert m.status == "delivered" and m.sent_at and m.delivered_at and m.read_at is None
    assert m.delivered_at == dt.datetime.fromtimestamp(t + 2, dt.timezone.utc)

    again = await post(client, report(status(wamid, "delivered", t + 2)))     # Meta repeats a report
    assert again.status_code == 200
    assert [e.status for e in await events(wamid)] == ["sent", "delivered"]

    assert (await post(client, report(status(wamid, "read", t + 9)))).status_code == 200
    assert (await msg(mid)).status == "read"
    assert (await post(client, report(status(wamid, "failed", t + 10, (131026, "Message undeliverable"))))
            ).status_code == 200
    m = await msg(mid)
    assert m.status == "read" and m.failed_at is None                          # never moves back
    assert [e.status for e in await events(wamid)] == ["sent", "delivered", "read", "failed"]
    async with AsyncSessionLocal() as s:
        row = await s.get(WhatsAppSettings, 1)
    assert row.last_webhook_at is not None and row.version == version          # the settings screen is not disturbed


async def test_out_of_order_reports(client, on):
    mid, wamid = await accepted(client, on)
    t = int(_clock.now().timestamp())
    await post(client, report(status(wamid, "read", t + 5)))
    await post(client, report(status(wamid, "delivered", t + 3)))
    await post(client, report(status(wamid, "sent", t + 1)))
    m = await msg(mid)
    assert m.status == "read" and m.sent_at and m.delivered_at and m.read_at       # late reports fill their time


async def test_late_failure_after_accepted(client, on):
    mid, wamid = await accepted(client, on)
    await post(client, report(status(wamid, "failed", error=(131026, "Message undeliverable"))))
    m = await msg(mid)
    assert (m.status, m.failure_stage, m.error_code) == ("failed", "delivery", "131026")
    assert m.error_title == "This number cannot receive WhatsApp messages." and m.failed_at


async def test_unknown_other_number_and_incoming_messages(client, on):
    mid, wamid = await accepted(client, on)
    stranger = f"wamid.{uuid.uuid4().hex}"
    assert (await post(client, report(status(stranger, "delivered")))).status_code == 200
    kept = await events(stranger)
    assert len(kept) == 1 and kept[0].message_id is None                       # kept, not matched

    assert (await post(client, report(status(wamid, "delivered"), phone_id="555"))).status_code == 200
    assert await events(wamid) == [] and (await msg(mid)).status == "accepted"  # another business number: ignored

    incoming = report(messages=[{"from": "919848012345", "id": "wamid.in", "type": "text", "text": {"body": "Thanks"}}])
    assert (await post(client, incoming)).status_code == 200
    assert (await post(client, b"not json")).status_code == 200                # signed but unreadable: nothing kept
    assert await events("wamid.in") == []
