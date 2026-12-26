"""What Sales cancellation asks WhatsApp (ERP-DEV-097): is the bill's invoice being sent right now, and may it
already have reached the customer?

The worker claims a send (``ready_to_send`` -> ``sending``) under the bill's row lock and checks the bill again in
that transaction (``worker._claim_send``); cancellation takes the same lock first. So whichever commits first wins:

- **Cancellation first**: the claim sees a cancelled bill and fails the attempt; Meta is never called.
- **Claim first**: the attempt is ``sending`` with a live lease while the request to Meta is made, with no lock held.
  ``sending_guard`` (called by cancellation under the bill's lock) refuses with 409 until the send ends: Accepted,
  Failed, back to ``ready_to_send`` after a retryable error (then the next claim sees the cancelled bill), or Not
  confirmed. A send whose lease has run out (the API stopped during it) no longer blocks: it is Not confirmed.

Cancelling a bill whose invoice is **Not confirmed** (or ``sending`` with an expired lease) is allowed, with a
warning: WhatsApp may already have accepted it, so the customer may have received it.
"""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.modules.whatsapp.models import SENDING, UNCERTAIN, WhatsAppMessage

SENDING_NOW = "Its invoice is being sent on WhatsApp right now. Try again in a moment."
NOT_CONFIRMED = ("A WhatsApp invoice for this bill is Not confirmed: WhatsApp may already have accepted it, so the "
                 "customer may have received it. Tell the customer that this bill is cancelled.")


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


async def _open(session: AsyncSession, sale_id: int) -> list[tuple[str, dt.datetime | None]]:
    """(status, lease_until) of the bill's attempts that are being sent or Not confirmed."""
    return [(r.status, r.lease_until) for r in (await session.execute(
        select(WhatsAppMessage.status, WhatsAppMessage.lease_until)
        .where(WhatsAppMessage.sale_id == sale_id, WhatsAppMessage.status.in_((SENDING, UNCERTAIN))))).all()]


def _live(status: str, lease_until: dt.datetime | None, t: dt.datetime) -> bool:
    return status == SENDING and lease_until is not None and lease_until > t


async def sending_now(session: AsyncSession, sale_id: int) -> bool:
    """Whether a send of this bill's invoice holds a live lease (the request to Meta may be under way)."""
    t = _now()
    return any(_live(s, until, t) for s, until in await _open(session, sale_id))


async def sending_guard(session: AsyncSession, sale_id: int) -> None:
    """Refuse (409) while a send of this bill's invoice is in flight. Call it under the bill's row lock."""
    if await sending_now(session, sale_id):
        raise ConflictError("Cannot cancel this bill: " + SENDING_NOW, details={"blocked": [SENDING_NOW]})


async def cancel_warnings(session: AsyncSession, sale_id: int) -> list[str]:
    """Warnings for cancelling this bill: an invoice that is Not confirmed, or whose send stopped without an answer."""
    t = _now()
    rows = await _open(session, sale_id)
    return [NOT_CONFIRMED] if any(s == UNCERTAIN or not _live(s, until, t) for s, until in rows) else []
