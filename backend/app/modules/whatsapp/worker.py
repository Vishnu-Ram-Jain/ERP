"""The send worker (plan §6, §11.1): one asyncio task in the API process, started by the app's lifespan.

Stages of an attempt, each committed before the next begins; network calls never run inside a transaction:

    pending ─render─▶ uploading ─upload─▶ ready_to_send ─(write-ahead: sending)─send─▶ accepted | failed | uncertain

- **Claims** are conditional updates (expected status, no live lease, due): exactly one worker wins, also with
  several processes. A lease lasts 5 minutes.
- **Retries** only where repeating is safe: rendering (local), uploading (messages nobody), and a send Meta certainly
  did not accept (the connection failed before sending, or an explicit throttling refusal). Up to 3 times, after
  30 s, 2 min and 10 min.
- **Not confirmed** (``uncertain``): a timeout, a dropped connection, HTTP 5xx or an unreadable answer during the
  send, or a crash while ``sending``. Never repeated automatically; an employee decides (a ``retry`` attempt).
- **Recovery** after a crash: ``rendering`` with an expired lease goes back to ``pending``; ``uploading`` is simply
  claimed again; ``sending`` with an expired lease becomes ``uncertain``.
- The bill is checked again when it is claimed for rendering and for sending: a bill cancelled after the request,
  or the integration switched off, fails the attempt (stage ``eligibility``). The send claim takes the bill's row
  lock and checks the bill in its own transaction, so a cancellation committed before the claim always stops the
  send (``_claim_send``).
- Housekeeping once a day: expired PDF files, old render tickets.

Nothing here writes to Sales, payments, ledgers, coupons or the Day Book.
"""
import asyncio
import datetime as dt
import logging
import uuid

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.locking import lock_row
from app.core import database
from app.core.config import settings
from app.core.uploads import _resolve
from app.modules.print_settings import service as print_settings
from app.modules.sales.models import Sale
from app.modules.whatsapp import client, documents, render
from app.modules.whatsapp import settings as wa_settings
from app.modules.whatsapp.models import (
    ACCEPTED, FAILED, PENDING, READY, RENDERING, SENDING, UNCERTAIN, UPLOADING, WhatsAppDocument,
    WhatsAppMediaUpload, WhatsAppMessage,
)
from app.modules.whatsapp.pdf import RenderError

log = logging.getLogger("silvix.whatsapp")

LEASE = dt.timedelta(minutes=5)
BACKOFF = (dt.timedelta(seconds=30), dt.timedelta(minutes=2), dt.timedelta(minutes=10))
MAX_AUTO = len(BACKOFF)
MEDIA_TTL = dt.timedelta(days=29)              # inside Meta's 30 days
MEDIA_MARGIN = dt.timedelta(hours=1)           # do not reuse an upload about to expire
POLL_S = 10
HOUSEKEEPING = dt.timedelta(hours=24)
BATCH = 20

_wake = asyncio.Event()
_task: asyncio.Task | None = None


def now() -> dt.datetime:
    return render.now()


def wake() -> None:
    """A new attempt was queued: look now rather than at the next poll."""
    _wake.set()


# ------------------------------------------------------------------ small writes
async def _set(session: AsyncSession, mid: int, token: str | None, **values) -> bool:
    """Update the attempt if this worker still holds its lease (``token``), and commit."""
    q = update(WhatsAppMessage).where(WhatsAppMessage.id == mid)
    if token is not None:
        q = q.where(WhatsAppMessage.lease_token == token)
    r = await session.execute(q.values(**values).execution_options(synchronize_session=False))
    await session.commit()
    return r.rowcount == 1


async def _claim(mid: int, expected: str, to: str, **extra) -> str | None:
    """Move ``expected`` → ``to`` with a fresh lease, if due and not leased. Returns the lease token, or None."""
    token, t = uuid.uuid4().hex, now()
    async with database.AsyncSessionLocal() as s:
        r = await s.execute(
            update(WhatsAppMessage)
            .where(WhatsAppMessage.id == mid, WhatsAppMessage.status == expected,
                   or_(WhatsAppMessage.lease_until.is_(None), WhatsAppMessage.lease_until < t),
                   or_(WhatsAppMessage.next_attempt_at.is_(None), WhatsAppMessage.next_attempt_at <= t))
            .values(status=to, lease_token=token, lease_until=t + LEASE, **extra)
            .execution_options(synchronize_session=False))
        await s.commit()
        return token if r.rowcount == 1 else None


def _released(**values) -> dict:
    return {"lease_token": None, "lease_until": None, **values}


async def _fail(mid: int, token: str | None, stage: str, message: str, *, code: str = "", detail: str = "") -> None:
    async with database.AsyncSessionLocal() as s:
        await _set(s, mid, token, **_released(status=FAILED, failure_stage=stage, error_code=code[:20],
                                              error_title=message[:200], error_detail=detail[:500],
                                              next_attempt_at=None, failed_at=now()))


async def _later(mid: int, token: str, back_to: str, attempts: int, message: str) -> None:
    """Try this stage again after the next backoff step."""
    async with database.AsyncSessionLocal() as s:
        await _set(s, mid, token, **_released(status=back_to, auto_attempts=attempts + 1, error_title=message[:200],
                                              next_attempt_at=now() + BACKOFF[attempts]))


async def _reason(s: AsyncSession, sale_id: int) -> str | None:
    """Why an attempt for this bill may not go on (integration off, bill cancelled or a dealer bill), or None."""
    if not (await wa_settings.state(s))["active"]:
        return "WhatsApp sending was switched off before this invoice was sent."
    try:
        await documents.eligible_sale(s, sale_id)
    except documents.NotEligible as exc:
        return "The bill was cancelled." if "cancelled" in str(exc) else str(exc)
    return None


async def _eligibility(mid: int) -> str | None:
    """Why this attempt may not go on, or None. A quick check before a stage; the send claim checks again."""
    async with database.AsyncSessionLocal() as s:
        m = await s.get(WhatsAppMessage, mid)
        return await _reason(s, m.sale_id)


async def _claim_send(mid: int, sale_id: int) -> tuple[str | None, str | None]:
    """``ready_to_send`` → ``sending``, serialised with the bill's cancellation. Returns (lease token, None), or
    (None, reason) after failing the attempt, or (None, None) when another worker has it.

    One transaction: first the bill's row lock (``lock_row``, the same lock Sales cancellation takes first; with
    ``updated_at`` so the bill row is left unchanged), then the bill and the switch are read again, then the claim.
    A cancellation committed before it is seen here, and Meta is never called. One that comes after it finds the
    attempt ``sending`` and is refused until the send ends (``guards.sending_guard``). The transaction ends before
    the call to Meta, so no lock is held during it."""
    token, t = uuid.uuid4().hex, now()
    due = (WhatsAppMessage.id == mid, WhatsAppMessage.status == READY,
           or_(WhatsAppMessage.lease_until.is_(None), WhatsAppMessage.lease_until < t),
           or_(WhatsAppMessage.next_attempt_at.is_(None), WhatsAppMessage.next_attempt_at <= t))
    async with database.AsyncSessionLocal() as s:
        await lock_row(s, Sale, sale_id, "updated_at")      # first statement: lock before reading
        reason = await _reason(s, sale_id)
        if reason:
            await s.execute(update(WhatsAppMessage).where(*due).values(**_released(
                status=FAILED, failure_stage="eligibility", error_code="", error_title=reason[:200],
                error_detail="", next_attempt_at=None, failed_at=t)).execution_options(synchronize_session=False))
            await s.commit()
            return None, reason
        r = await s.execute(update(WhatsAppMessage).where(*due)
                            .values(status=SENDING, lease_token=token, lease_until=t + LEASE, send_started_at=t)
                            .execution_options(synchronize_session=False))
        await s.commit()
        return (token if r.rowcount == 1 else None), None


async def _message(mid: int) -> WhatsAppMessage:
    async with database.AsyncSessionLocal() as s:
        return await s.get(WhatsAppMessage, mid)


# ------------------------------------------------------------------ stages
async def _render(mid: int) -> None:
    reason = await _eligibility(mid)
    if reason:
        await _fail(mid, None, "eligibility", reason)
        return
    token = await _claim(mid, PENDING, RENDERING)
    if token is None:
        return
    m = await _message(mid)
    try:
        await documents.prepare(mid)
    except documents.NotEligible as exc:
        await _fail(mid, token, "eligibility", str(exc))
        return
    except RenderError as exc:
        if exc.retryable and m.auto_attempts < MAX_AUTO:
            await _later(mid, token, PENDING, m.auto_attempts, str(exc))
        else:
            await _fail(mid, token, "render", str(exc))
        return
    except Exception:
        log.exception("WhatsApp: rendering attempt %s failed unexpectedly", mid)
        if m.auto_attempts < MAX_AUTO:
            await _later(mid, token, PENDING, m.auto_attempts, "Could not prepare the PDF.")
        else:
            await _fail(mid, token, "render", "Could not prepare the PDF.")
        return
    async with database.AsyncSessionLocal() as s:
        await _set(s, mid, token, **_released(status=UPLOADING, auto_attempts=0, error_title="", next_attempt_at=None))


async def _upload(mid: int) -> None:
    token = await _claim(mid, UPLOADING, UPLOADING)
    if token is None:
        return
    async with database.AsyncSessionLocal() as s:
        m = await s.get(WhatsAppMessage, mid)
        doc = await s.get(WhatsAppDocument, m.document_id)
        reuse = (await s.execute(
            select(WhatsAppMediaUpload).where(WhatsAppMediaUpload.document_id == doc.id,
                                              WhatsAppMediaUpload.expires_at > now() + MEDIA_MARGIN)
            .order_by(WhatsAppMediaUpload.id.desc()).limit(1))).scalar_one_or_none()
        if reuse is not None:
            await _set(s, mid, token, **_released(status=READY, media_upload_id=reuse.id, auto_attempts=0,
                                                  error_title="", next_attempt_at=None))
            return
        path = None if doc.file_deleted_at else _resolve(doc.storage_key)
        name, attempts = documents.file_name(doc), m.auto_attempts
    if path is None:
        await _fail(mid, token, "upload", "The prepared PDF is no longer stored. Send the invoice again.")
        return
    try:
        media_id = await client.upload_media(path.read_bytes(), name)
    except client.GraphError as exc:
        repeatable = exc.kind != client.REFUSED or exc.retryable     # an upload messages nobody
        if repeatable and attempts < MAX_AUTO:
            await _later(mid, token, UPLOADING, attempts, str(exc))
        else:
            await _fail(mid, token, "upload", str(exc), code=exc.code, detail=exc.title)
        return
    async with database.AsyncSessionLocal() as s:
        up = WhatsAppMediaUpload(document_id=doc.id, provider_media_id=media_id, uploaded_at=now(),
                                 expires_at=now() + MEDIA_TTL)
        s.add(up)
        await s.flush()
        await _set(s, mid, token, **_released(status=READY, media_upload_id=up.id, auto_attempts=0, error_title="",
                                              next_attempt_at=None))


async def _values(s: AsyncSession, m: WhatsAppMessage) -> list[str]:
    """The template's four body values: customer, shop, invoice number, date. Never amounts."""
    from app.modules.sales import service as sales
    sale = await sales.load(s, m.sale_id)
    shop = ((sale.seller or {}).get("name") or "").strip()
    if not shop:
        shop = (await print_settings.current(s))[0].general.company_name.strip() or settings.app_name
    return [sale.party_name.strip() or "Customer", shop, sale.bill_no, sale.bill_date.strftime("%d-%m-%Y")]


async def _send(mid: int) -> None:
    reason = await _eligibility(mid)
    if reason:
        await _fail(mid, None, "eligibility", reason)
        return
    async with database.AsyncSessionLocal() as s:
        m = await s.get(WhatsAppMessage, mid)
        doc = await s.get(WhatsAppDocument, m.document_id)
        up = await s.get(WhatsAppMediaUpload, m.media_upload_id)
        if up.expires_at <= now() + MEDIA_MARGIN:          # waited too long: upload again (safe)
            await _set(s, mid, None, status=UPLOADING, media_upload_id=None)
            return
        body = client.template_body(m.recipient_e164, template=m.template_name, language=m.template_language,
                                    media_id=up.provider_media_id, filename=documents.file_name(doc),
                                    values=await _values(s, m))
        attempts, sale_id = m.auto_attempts, m.sale_id
    token, _ = await _claim_send(mid, sale_id)            # write-ahead, committed before the call
    if token is None:
        return
    try:
        wamid = await client.send_template(body)
    except client.GraphError as exc:
        if exc.retryable and attempts < MAX_AUTO:
            await _later(mid, token, READY, attempts, str(exc))
        elif exc.kind == client.REFUSED:
            await _fail(mid, token, "send", str(exc), code=exc.code, detail=exc.title)
        else:
            await _uncertain(mid, token, str(exc))
        return
    except Exception:
        log.exception("WhatsApp: sending attempt %s failed unexpectedly", mid)
        await _uncertain(mid, token, "The send could not be confirmed.")
        return
    async with database.AsyncSessionLocal() as s:
        await _set(s, mid, token, **_released(status=ACCEPTED, provider_message_id=wamid, accepted_at=now(),
                                              error_title="", next_attempt_at=None))


async def _uncertain(mid: int, token: str | None, message: str) -> None:
    async with database.AsyncSessionLocal() as s:
        await _set(s, mid, token, **_released(status=UNCERTAIN, error_title=f"Not confirmed: {message}"[:200],
                                              next_attempt_at=None))


STAGES = {PENDING: _render, UPLOADING: _upload, READY: _send}


# ------------------------------------------------------------------ the loop
async def recover() -> int:
    """Leases that ran out: rendering → pending (safe); sending → uncertain (never resent automatically)."""
    t = now()
    async with database.AsyncSessionLocal() as s:
        expired = (WhatsAppMessage.lease_until.is_not(None), WhatsAppMessage.lease_until < t)
        found = (await s.execute(select(WhatsAppMessage.id).where(
            WhatsAppMessage.status.in_((RENDERING, SENDING)), *expired).limit(1))).first()
        if found is None:                       # read first: no write lock on SQLite when there is nothing to do
            return 0
        a = await s.execute(update(WhatsAppMessage).where(WhatsAppMessage.status == RENDERING, *expired)
                            .values(**_released(status=PENDING)).execution_options(synchronize_session=False))
        b = await s.execute(update(WhatsAppMessage).where(WhatsAppMessage.status == SENDING, *expired)
                            .values(**_released(status=UNCERTAIN, error_title="Not confirmed: the send was "
                                                "interrupted. WhatsApp may or may not have it."))
                            .execution_options(synchronize_session=False))
        await s.commit()
        return (a.rowcount or 0) + (b.rowcount or 0)


async def due() -> list[int]:
    t = now()
    async with database.AsyncSessionLocal() as s:
        return list((await s.execute(
            select(WhatsAppMessage.id)
            .where(WhatsAppMessage.status.in_(tuple(STAGES)),
                   or_(WhatsAppMessage.next_attempt_at.is_(None), WhatsAppMessage.next_attempt_at <= t),
                   or_(WhatsAppMessage.lease_until.is_(None), WhatsAppMessage.lease_until < t))
            .order_by(WhatsAppMessage.requested_at, WhatsAppMessage.id).limit(BATCH))).scalars())


async def advance(mid: int) -> str:
    """Run the attempt's stages until it finishes or has to wait. Returns its status."""
    for _ in range(len(STAGES) + 1):
        m = await _message(mid)
        stage = STAGES.get(m.status)
        if stage is None or (m.next_attempt_at is not None and m.next_attempt_at > now()):
            return m.status
        await stage(mid)
        if (await _message(mid)).status == m.status:      # waiting (backoff) or claimed elsewhere
            break
    return (await _message(mid)).status


async def run_once() -> int:
    """One pass: recover expired leases, then advance every due attempt. Returns how many were advanced."""
    await recover()
    ids = await due()
    for mid in ids:
        await advance(mid)
    return len(ids)


async def housekeeping() -> None:
    async with database.AsyncSessionLocal() as s:
        files = await documents.remove_expired(s)
        tickets = await render.purge(s)
        await s.commit()
    if files or tickets:
        log.info("WhatsApp housekeeping: %s expired PDF file(s), %s old render ticket(s)", files, tickets)


async def _loop() -> None:
    last_housekeeping: dt.datetime | None = None
    while True:
        try:
            await run_once()
            if last_housekeeping is None or now() - last_housekeeping >= HOUSEKEEPING:
                await housekeeping()
                last_housekeeping = now()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("WhatsApp worker pass failed")
        try:
            await asyncio.wait_for(_wake.wait(), POLL_S)
        except (asyncio.TimeoutError, TimeoutError):
            pass
        _wake.clear()


def start() -> None:
    global _task
    if _task is None or _task.done():
        _task = asyncio.create_task(_loop(), name="whatsapp-worker")


async def stop() -> None:
    global _task
    if _task is not None:
        _task.cancel()
        try:
            await _task
        except (asyncio.CancelledError, Exception):
            pass
        _task = None
