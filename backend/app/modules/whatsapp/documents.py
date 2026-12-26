"""The invoice PDFs prepared for sending (D9, D11, correction 1).

- A PDF and its row are **never changed**. A send reuses the bill's latest PDF while the bill is unchanged and the
  file still exists; otherwise a **new revision** is rendered. Earlier revisions stay as they were.
- "Unchanged" means the same status and the same latest bill event. Every edit, collection, delivery and
  cancellation is a bill event, and each of them can change what the invoice shows (items, payments, balance).
- Invoice formats (owner 2026-12-24, §8): a PDF is reused only while the print settings are also unchanged (the
  version it was made with), so a later send never carries an outdated layout. A new layout makes a new revision;
  earlier PDFs, already sent or not, are never changed or sent again because of it. The digital copy is always A4.
- Nothing here holds a database transaction while the browser renders. Only a cancelled or dealer bill is refused.
- Files are removed after ``WHATSAPP_PDF_RETENTION_DAYS`` (90); the row stays, with ``file_deleted_at``.

Read-only use of Sales: ``sales.service.load`` and ``events_of``. Nothing in Sales is written.
"""
import datetime as dt
import hashlib
import os
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import database
from app.core.config import settings
from app.core.exceptions import NotFoundError
from app.core.uploads import _resolve, storage_root
from app.modules.print_settings import service as print_settings
from app.modules.sales import service as sales
from app.modules.sales.models import ACTIVE, CUSTOMER, EV_EDIT, Sale, is_revision
from app.modules.whatsapp import pdf, render
from app.modules.whatsapp.models import WhatsAppDocument, WhatsAppMessage
from app.modules.whatsapp.pdf import RenderError

CATEGORY = "whatsapp"
DIGITAL_PAPER = "A4"          # the branded digital copy (owner 2026-12-24); A5 applies to physical printing only


class NotEligible(RenderError):
    """The bill may not be sent (cancelled, a dealer bill, or gone). Never retried."""

    def __init__(self, message: str):
        super().__init__(message, retryable=False)


async def bill_state(session: AsyncSession, sale: Sale) -> tuple[str, bool]:
    """(state, revised): e.g. ("active:ev3", True). A different state means a different invoice."""
    events = await sales.events_of(session, sale.id)
    events = [e for e in events if e.kind != EV_EDIT or is_revision(e)]         # a gift is not on the invoice
    last = events[-1].event_no if events else 0
    return f"{sale.status}:ev{last}", any(is_revision(e) for e in events)


async def eligible_sale(session: AsyncSession, sale_id: int) -> Sale:
    try:
        sale = await sales.load(session, sale_id)
    except NotFoundError as exc:
        raise NotEligible("The bill was not found.") from exc
    if sale.party_type != CUSTOMER:
        raise NotEligible("Only customer bills are sent on WhatsApp.")
    if sale.status != ACTIVE:
        raise NotEligible("A cancelled bill is never sent.")
    return sale


def usable(doc: WhatsAppDocument | None, state: str, layout_version: int) -> bool:
    return doc is not None and doc.bill_state == state and doc.print_settings_version == layout_version and \
        doc.file_deleted_at is None and _resolve(doc.storage_key) is not None


async def latest(session: AsyncSession, sale_id: int) -> WhatsAppDocument | None:
    return (await session.execute(select(WhatsAppDocument).where(WhatsAppDocument.sale_id == sale_id)
                                  .order_by(WhatsAppDocument.revision_no.desc()).limit(1))).scalar_one_or_none()


async def _layout(session: AsyncSession) -> tuple[int, str]:
    _, version, _ = await print_settings.current(session)
    return version, DIGITAL_PAPER


def _write(sale_id: int, data: bytes) -> str:
    """Write-once: a temporary file, then an atomic rename. A failed write leaves no file under the key."""
    key = f"{CATEGORY}/{int(sale_id)}/{uuid.uuid4().hex}.pdf"
    path = storage_root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)
    return key


def _discard(key: str) -> None:
    (storage_root() / key).unlink(missing_ok=True)


async def prepare(message_id: int, *, renderer=None) -> WhatsAppDocument:
    """The PDF for this send attempt: the bill's latest one if still valid, or a new revision. Sets the message's
    ``document_id`` the first time. Raises ``RenderError`` (``NotEligible`` for a bill that may not be sent)."""
    renderer = renderer or pdf.render
    async with database.AsyncSessionLocal() as session:
        message = await session.get(WhatsAppMessage, message_id)
        if message is None:
            raise RenderError("The send attempt was not found.", retryable=False)
        sale = await eligible_sale(session, message.sale_id)
        state, revised = await bill_state(session, sale)
        doc = await latest(session, sale.id)
        version, paper = await _layout(session)
        if usable(doc, state, version):
            if message.document_id is None:
                message.document_id = doc.id
                await session.commit()
            return doc
        ticket = await render.issue(session, message)
        sale_id, bill_no, requested_by = sale.id, sale.bill_no, message.requested_by
        await session.commit()

    data, pages = await renderer(ticket)            # no transaction is open while the browser works
    key = _write(sale_id, data)
    try:
        async with database.AsyncSessionLocal() as session:
            sale = await eligible_sale(session, sale_id)
            if (await bill_state(session, sale))[0] != state or (await _layout(session))[0] != version:
                raise RenderError("The bill or the print settings changed while the PDF was prepared.")
            revision = (await session.execute(select(func.coalesce(func.max(WhatsAppDocument.revision_no), 0))
                                              .where(WhatsAppDocument.sale_id == sale_id))).scalar_one() + 1
            created = render.now()
            doc = WhatsAppDocument(
                sale_id=sale_id, revision_no=revision, bill_no=bill_no, bill_state=state, is_revised=revised,
                print_settings_version=version, paper_size=paper, storage_key=key,
                sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), page_count=pages,
                created_by=requested_by, created_at=created,
                file_expires_at=created + dt.timedelta(days=settings.whatsapp_pdf_retention_days))
            session.add(doc)
            await session.flush()
            message = await session.get(WhatsAppMessage, message_id)
            if message.document_id is None:
                message.document_id = doc.id
            await session.commit()
            return doc
    except IntegrityError as exc:                   # another attempt numbered the same revision first
        _discard(key)
        raise RenderError("Another PDF of this bill was prepared at the same moment; try again.") from exc
    except BaseException:
        _discard(key)
        raise


def file_name(doc: WhatsAppDocument) -> str:
    """The name the customer sees, e.g. "Invoice MS0012.pdf" or "Invoice MS0012 (revised).pdf"."""
    return f"Invoice {doc.bill_no}{' (revised)' if doc.is_revised else ''}.pdf"


async def remove_expired(session: AsyncSession) -> int:
    """Delete the files of PDFs past their retention date and record it; the rows stay. The caller commits."""
    now = render.now()
    expired = (await session.execute(select(WhatsAppDocument).where(
        WhatsAppDocument.file_expires_at <= now, WhatsAppDocument.file_deleted_at.is_(None)))).scalars().all()
    for doc in expired:
        _discard(doc.storage_key)
        doc.file_deleted_at = now
    return len(expired)
