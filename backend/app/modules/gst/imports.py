"""Where imported records came from, and the protection of imported tax documents (GST Phase 1A).

The import itself is a later project with its own approval; it uses ``register``. A document already reported
through the old system, or not yet classified, cannot be edited or cancelled here: its GST was filed elsewhere. Once the GST register has started, a bill already
reported can change again, because the change issues a credit or debit note (Phase 1B); one not yet classified cannot.
"""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst.models import DOCUMENTS, NOT_APPLICABLE, REPORTABLE, REPORTED, REVIEW, ImportRecord


def _models() -> dict[str, type]:
    from app.modules.customers.models import Customer
    from app.modules.dealers.models import Dealer
    from app.modules.inventory.models import Product
    from app.modules.orders.models import ProductOrder
    from app.modules.purchase_returns.models import PurchaseReturn
    from app.modules.purchases.models import Purchase
    from app.modules.sales.models import Sale
    from app.modules.schemes.models import SchemeChit

    # credit_note and debit_note get their tables in Phase 1B.
    return {"sale": Sale, "purchase": Purchase, "purchase_return": PurchaseReturn, "customer": Customer,
            "dealer": Dealer, "product": Product, "product_order": ProductOrder, "chit": SchemeChit}


async def register(session: AsyncSession, *, source_system: str, entity_type: str, entity_id: int, source_ref: str,
                   batch: str, source_doc_no: str = "", source_doc_date: dt.date | None = None,
                   gst_status: str | None = None, note: str = "", actor: int | None = None) -> ImportRecord:
    """Record the origin of one imported ERP record, in the caller's transaction (not committed here).

    The original id, number and date are stored as given. An id used in any earlier batch is refused, so a repeated
    import cannot create a second copy. A document starts in "review" unless its status is known, and the same
    number under two ids puts both in review."""
    model = _models().get(entity_type)
    if model is None:
        raise ValidationError(f"Unknown kind of imported record: {entity_type}.")
    source_ref = (source_ref or "").strip()
    if not source_ref:
        raise ValidationError("An imported record needs the old system's own id.")
    if await session.get(model, entity_id) is None:
        raise ValidationError(f"The imported {entity_type.replace('_', ' ')} #{entity_id} does not exist.")
    is_document = entity_type in DOCUMENTS
    status = gst_status or (REVIEW if is_document else NOT_APPLICABLE)
    if (status == NOT_APPLICABLE) == is_document:
        raise ValidationError("A GST status belongs to a tax document, and every imported tax document needs one.")
    if status == REPORTED and not note.strip():
        raise ValidationError("Say where and when the document was reported.")
    same = list((await session.execute(select(ImportRecord).where(
        ImportRecord.source_system == source_system, ImportRecord.entity_type == entity_type,
        (ImportRecord.source_ref == source_ref) | (ImportRecord.source_doc_no == source_doc_no)))).scalars())
    if used := next((r for r in same if r.source_ref == source_ref), None):
        raise ConflictError(f"{source_system} {entity_type} {source_ref} was already imported in batch {used.batch}.")
    if is_document:
        if (await _of(session, entity_type, entity_id)) is not None:
            raise ConflictError(f"The {entity_type.replace('_', ' ')} #{entity_id} already has an origin.")
        if source_doc_no and same:
            status = REVIEW
            note = f"{note} The number {source_doc_no} is also on another imported document.".strip()
            for other in same:
                if other.gst_status != REVIEW:
                    await _set(session, other, REVIEW, f"The number {source_doc_no} is also on another imported document.", actor)
    row = ImportRecord(source_system=source_system, entity_type=entity_type, entity_id=entity_id, source_ref=source_ref,
                       source_doc_no=source_doc_no, source_doc_date=source_doc_date, batch=batch, gst_status=status,
                       note=note, created_by=actor, updated_by=actor)
    session.add(row)
    await session.flush()
    return row


async def _of(session: AsyncSession, entity_type: str, entity_id: int) -> ImportRecord | None:
    return (await session.execute(select(ImportRecord).where(
        ImportRecord.entity_type == entity_type, ImportRecord.entity_id == entity_id)
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def blocker(session: AsyncSession, entity_type: str, entity_id: int, *, notes: bool = False) -> str | None:
    """Why an imported tax document cannot be edited or cancelled; None when it can (or was not imported). ``notes``: a
    change issues a credit or debit note, so a document already reported elsewhere may change (GST Phase 1B)."""
    r = await _of(session, entity_type, entity_id)
    if r is None or r.gst_status == REPORTABLE or (notes and r.gst_status == REPORTED):
        return None
    shown = f"It was imported from {r.source_system.title()}" + (f" as {r.source_doc_no}" if r.source_doc_no else "")
    if r.gst_status == REPORTED:
        return (f"{shown} and its GST was already reported there, so it cannot be edited or cancelled. A later change "
                "needs a credit or debit note, which is made once the GST register has started.")
    return (f"{shown} and it is not yet decided whether its GST was already reported, so it cannot be edited or "
            "cancelled. Decide it under Settings → GST first.")


async def blocked_ids(session: AsyncSession, entity_type: str, *, notes: bool = False) -> set[int]:
    """The same rule as ``blocker``, for every document of a kind at once."""
    free = (REPORTABLE, REPORTED) if notes else (REPORTABLE,)
    return set((await session.execute(select(ImportRecord.entity_id).where(
        ImportRecord.entity_type == entity_type, ImportRecord.gst_status.not_in(free)))).scalars())


async def guard(session: AsyncSession, entity_type: str, entity_id: int) -> None:
    """Called under the document's row lock by every edit, amendment and cancellation."""
    if why := await blocker(session, entity_type, entity_id):
        raise ConflictError(why, details={"blocked": [why]})


async def listing(session: AsyncSession, status: str | None = None) -> list[ImportRecord]:
    q = select(ImportRecord).where(ImportRecord.entity_type.in_(DOCUMENTS))
    if status:
        q = q.where(ImportRecord.gst_status == status)
    return list((await session.execute(q.order_by(ImportRecord.id).limit(500))).scalars())


async def _set(session: AsyncSession, row: ImportRecord, status: str, reason: str, actor: int | None) -> None:
    before = {"gst_status": row.gst_status, "note": row.note}
    row.gst_status, row.note, row.updated_by = status, reason, actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="import_record", entity_id=row.id,
                       before=before, after={"gst_status": status, "note": reason})


async def set_status(session: AsyncSession, record_id: int, status: str, reason: str, actor: int) -> ImportRecord:
    row = await session.get(ImportRecord, record_id)
    if row is None or row.entity_type not in DOCUMENTS:
        raise NotFoundError("Imported document not found")
    # The document's own lock first, so its status cannot change in the middle of an edit or cancellation.
    await lock_row(session, _models()[row.entity_type], row.entity_id)
    row = await _of(session, row.entity_type, row.entity_id)
    if row.gst_status == status:
        raise ValidationError("The document already has this status.")
    await _set(session, row, status, reason, actor)
    await session.commit()
    return row
