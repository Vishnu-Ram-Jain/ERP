"""One-time render tickets and the render payload (plan §11.2, correction 2).

The headless browser that prints the invoice has no sign-in. It gets one ticket, valid for 60 seconds, for one bill
of one message, and spends it on one call: ``POST /api/whatsapp/render`` with the ticket in ``X-Render-Ticket``.
Only the SHA-256 of a ticket is stored; the ticket itself is never written to the database, a URL or a log.

The payload is what Print shows for that bill: its saved tax invoice, or the same ``invoice.build`` result, the current print settings, the logo
(as a data URI, so the page needs no other request) and the coupon name, shown in full only when the employee who
asked for the send may see full codes (``coupon:print``), as on that employee's own Print.
"""
import base64
import datetime as dt
import hashlib
import secrets

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.uploads import _EXT_MEDIA, _resolve
from app.modules.coupons import redemption
from app.modules.gst import document_views
from app.modules.print_settings import service as print_settings
from app.modules.sales import invoice
from app.modules.sales.models import Sale
from app.modules.whatsapp.models import WhatsAppMessage, WhatsAppRenderTicket
from app.rbac.models import User

TICKET_TTL = dt.timedelta(seconds=60)
KEEP_TICKETS = dt.timedelta(days=1)
HEADER = "X-Render-Ticket"
# The answer to a missing, wrong, used or expired ticket: the same for each, so it tells nothing.
NO_TICKET = "Not found"


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def digest(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("utf-8")).hexdigest()


async def issue(session: AsyncSession, message: WhatsAppMessage) -> str:
    """A new ticket for this message's bill. The caller commits; the ticket is returned once and never stored."""
    ticket = secrets.token_urlsafe(32)                      # 256 bits
    session.add(WhatsAppRenderTicket(ticket_hash=digest(ticket), sale_id=message.sale_id, message_id=message.id,
                                     created_at=now(), expires_at=now() + TICKET_TTL))
    await session.flush()
    return ticket


async def consume(session: AsyncSession, ticket: str | None) -> WhatsAppRenderTicket:
    """Spend a ticket: it works once, within its 60 seconds. Anything else is a 404 with no detail."""
    if not ticket or len(ticket) > 100:
        raise NotFoundError(NO_TICKET)
    h, t = digest(ticket), now()
    spent = await session.execute(
        update(WhatsAppRenderTicket)
        .where(WhatsAppRenderTicket.ticket_hash == h, WhatsAppRenderTicket.used_at.is_(None),
               WhatsAppRenderTicket.expires_at > t)
        .values(used_at=t).execution_options(synchronize_session=False))
    if spent.rowcount != 1:
        raise NotFoundError(NO_TICKET)
    row = (await session.execute(select(WhatsAppRenderTicket).where(WhatsAppRenderTicket.ticket_hash == h))
           ).scalar_one()
    message = await session.get(WhatsAppMessage, row.message_id)
    if message is None or message.sale_id != row.sale_id:     # a ticket is bound to its message's bill
        raise NotFoundError(NO_TICKET)
    return row


def _logo_data_uri(key: str | None) -> str | None:
    path = _resolve(key)
    if path is None:
        return None
    return f"data:{_EXT_MEDIA[path.suffix]};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


async def current_look(session: AsyncSession, sale_id: int | None = None) -> tuple:
    """The current sale-invoice print settings, for a bill as its branch prints them: (settings, version, logo key,
    heading key, watermark key)."""
    settings, version, has_logo = await print_settings.current(session, bill=await session.get(Sale, sale_id) if sale_id else None)
    logo_key = (await print_settings.row(session)).logo_path if has_logo else ""
    art = print_settings.artwork_keys(settings)          # the digital copy's images (owner 2026-12-24)
    return settings, version, logo_key, art.heading, art.watermark


def images(logo_key: str | None, heading: str | None, watermark: str | None) -> dict:
    """The payload's images as data URIs, so the page needs no other request."""
    return {"logo": _logo_data_uri(logo_key) if logo_key else None,
            "heading_artwork": _logo_data_uri(heading) if heading else None,
            "watermark": _logo_data_uri(watermark) if watermark else None}


async def payload(session: AsyncSession, ticket: WhatsAppRenderTicket) -> dict:
    """What the render page prints: as Print shows it to the employee who asked for the send."""
    message = await session.get(WhatsAppMessage, ticket.message_id)
    requester = await session.get(User, message.requested_by)
    codes = requester.effective_permission_codes if requester else set()
    saved = await document_views.invoice_of_sale(session, ticket.sale_id)
    if saved is not None:                                # a bill of the GST register: its saved copy (GST Phase 1B)
        copy = await document_views.printable(session, saved)
        inv, settings, version = copy.invoice, copy.settings, copy.settings_version
        logo_key, heading, watermark = (document_views.file_key(saved, k) for k in document_views.FILES)
    else:
        inv = await invoice.build(session, ticket.sale_id)
        settings, version, logo_key, heading, watermark = await current_look(session, ticket.sale_id)
    coupon = None
    if inv.line_discount > 0:
        on_bill = await redemption.on_saved_bill(session, ticket.sale_id,
                                                 full_codes="*" in codes or "coupon:print" in codes)
        coupon = on_bill.code if on_bill else None
    return {"invoice": inv, "settings": settings, "settings_version": version, "coupon": coupon,
            **images(logo_key, heading, watermark)}


async def purge(session: AsyncSession) -> int:
    """Remove tickets older than a day (used or not). The caller commits."""
    r = await session.execute(delete(WhatsAppRenderTicket).where(WhatsAppRenderTicket.created_at < now() - KEEP_TICKETS))
    return r.rowcount or 0
