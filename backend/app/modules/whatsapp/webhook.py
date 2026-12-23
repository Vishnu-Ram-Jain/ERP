"""Delivery status from Meta's webhook (D2 amended: webhook-ready V1, switched on by one toggle).

While **Delivery status** is off (or its two secrets are missing) ``/api/whatsapp/webhook`` answers 404 to everything.
On:

- ``GET``: Meta's handshake. ``hub.mode=subscribe`` and ``hub.verify_token`` equal to ``WHATSAPP_WEBHOOK_VERIFY_TOKEN``
  → the ``hub.challenge`` back as text; anything else → 403.
- ``POST``: a report. Its ``X-Hub-Signature-256`` must be the HMAC-SHA256 of the exact body with
  ``WHATSAPP_APP_SECRET``; otherwise 403 and nothing is read. At most 1 MB.
- Each status (``sent`` · ``delivered`` · ``read`` · ``failed``) is kept once per (Meta message id, status), also for a
  message this ERP does not know. The attempt moves **forward only** (accepted → sent → delivered → read; a report
  arriving late fills its time but never moves the status back). ``failed`` after Accepted or Sent is a late failure
  (stage ``delivery``, e.g. 131026 "This number cannot receive WhatsApp messages.").
- Reports for another business number, and incoming customer messages, are ignored. Every signed report is answered
  200 so Meta does not repeat it; ``last_webhook_at`` records when the last one arrived.

Nothing here touches Sales. No secret is logged or returned.
"""
import datetime as dt
import hashlib
import hmac
import json

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.modules.whatsapp import client
from app.modules.whatsapp import settings as wa_settings
from app.modules.whatsapp.models import (
    ACCEPTED, DELIVERED, FAILED, READ, SENT, WEBHOOK_STATUSES, WhatsAppMessage, WhatsAppSettings, WhatsAppStatusEvent,
)

MAX_BYTES = 1024 * 1024
RANK = {ACCEPTED: 0, SENT: 1, DELIVERED: 2, READ: 3}
TIME_COLUMN = {SENT: "sent_at", DELIVERED: "delivered_at", READ: "read_at"}


class PayloadTooLargeError(AppError):
    status_code = 413
    code = "payload_too_large"


async def require_on(session: AsyncSession) -> None:
    """404 unless Delivery status is switched on and configured: while off the address does not exist."""
    if not (await wa_settings.state(session))["webhooks_active"]:
        raise NotFoundError("Not found")


def verify_handshake(mode: str | None, token: str | None, challenge: str | None) -> str:
    expected = settings.whatsapp_webhook_verify_token.get_secret_value()
    if mode != "subscribe" or not token or not challenge or not hmac.compare_digest(token.encode(), expected.encode()):
        raise PermissionDeniedError("Webhook verification failed.")
    return challenge[:200]


def signature_ok(body: bytes, header: str | None) -> bool:
    if not header or not header.startswith("sha256="):
        return False
    secret = settings.whatsapp_app_secret.get_secret_value().encode()
    expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.strip().encode(), expected.encode())


def _when(ts) -> dt.datetime | None:
    try:
        return dt.datetime.fromtimestamp(int(ts), dt.timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def statuses(payload) -> list[dict]:
    """The status reports for this business number, in order. Anything else in the payload is ignored."""
    out = []
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return out
    phone_id = settings.whatsapp_phone_number_id.strip()
    for entry in payload.get("entry") or []:
        for change in (entry.get("changes") or []) if isinstance(entry, dict) else []:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            if str((value.get("metadata") or {}).get("phone_number_id", "")) != phone_id:
                continue
            for s in value.get("statuses") or []:
                if isinstance(s, dict) and s.get("status") in WEBHOOK_STATUSES and isinstance(s.get("id"), str) \
                        and s["id"]:
                    out.append(s)
    return out


async def _record(session: AsyncSession, report: dict, received: dt.datetime) -> bool:
    """Keep one report and move its attempt forward. False when the same report was already kept."""
    wamid, status = report["id"][:128], report["status"]
    err = (report.get("errors") or [{}])[0] if isinstance(report.get("errors"), list) else {}
    err = err if isinstance(err, dict) else {}
    code = str(err.get("code", ""))[:20]
    title = str(err.get("title") or err.get("message") or "")[:200]
    message = (await session.execute(select(WhatsAppMessage).where(WhatsAppMessage.provider_message_id == wamid)
                                     .execution_options(populate_existing=True))).scalar_one_or_none()
    when = _when(report.get("timestamp")) or received
    try:
        async with session.begin_nested():
            session.add(WhatsAppStatusEvent(message_id=message.id if message else None, provider_message_id=wamid,
                                            status=status, provider_timestamp=_when(report.get("timestamp")),
                                            error_code=code, error_title=title, received_at=received))
    except IntegrityError:                       # Meta repeats reports: the same one is kept once
        return False
    if message is None:
        return True
    values: dict = {}
    if status == FAILED:
        if message.status in (ACCEPTED, SENT):
            values = {"status": FAILED, "failure_stage": "delivery", "error_code": code,
                      "error_title": client._send_explain(code, title)[:200], "error_detail": title[:500],
                      "failed_at": when}
    else:
        column = TIME_COLUMN[status]
        if getattr(message, column) is None:
            values[column] = when
        if message.status in RANK and RANK[status] > RANK[message.status]:
            values["status"] = status
    if values:
        await session.execute(update(WhatsAppMessage).where(WhatsAppMessage.id == message.id).values(**values)
                              .execution_options(synchronize_session=False))
    return True


async def receive(session: AsyncSession, body: bytes, signature: str | None) -> int:
    """Check and record one signed report. Returns how many new statuses were kept."""
    if len(body) > MAX_BYTES:
        raise PayloadTooLargeError("The report is too large.")
    if not signature_ok(body, signature):
        raise PermissionDeniedError("Webhook signature check failed.")
    try:
        payload = json.loads(body)
    except ValueError:
        return 0
    received = dt.datetime.now(dt.timezone.utc)
    kept = 0
    for report in statuses(payload):
        kept += await _record(session, report, received)
    await session.execute(update(WhatsAppSettings).where(WhatsAppSettings.id == 1).values(last_webhook_at=received))
    await session.commit()
    return kept
