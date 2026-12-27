"""Rule 37A: a supplier reported its invoice, but did not file its own GSTR-3B by 30 September after the year in which the
shop claimed the credit. The credit is then given back by 30 November and claimed again once the supplier has filed.

The GSTR-2B does not say whether a supplier filed. The ERP lists each supplier whose credit was claimed in the year; the
accountant looks them up on the portal and the Admin records the answer."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.core.exceptions import NotFoundError
from app.modules.gst import periods
from app.modules.gst.document_models import CN
from app.modules.gst.return_models import EXPLAINED, GstExceptionNote
from app.modules.itc import decisions, engine
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import CLAIMED, ELIGIBLE, MOVE, NOT_FILED, POSTED, REVERSE, TEMPORARY, ItcDocument, ItcEntry

CODE = "supplier_filed"
TO_CHECK, FILED = "to_check", "filed"
_ZERO = Decimal("0")


class FilingDocument(BaseModel):
    id: int
    ref: str
    doc_no: str
    doc_date: dt.date | None
    period: str                                # of the supplier: the month of its invoice
    claimed: Decimal
    state: str                                 # to_check | filed | supplier_not_filed
    note: str = ""


class SupplierFiling(BaseModel):
    supplier_gstin: str
    supplier_name: str
    claimed: Decimal
    to_check: int
    documents: list[FilingDocument]


class FilingYear(BaseModel):
    fy: str                                    # the year in which the credit was claimed, "2027-28"
    check_by: dt.date                          # 30 September after it
    reverse_by: dt.date                        # 30 November after it
    suppliers: list[SupplierFiling]


def _start(fy: str) -> int:
    return int(fy[:4])


def last_year(today: dt.date) -> str:
    y = today.year - (1 if today.month >= 4 else 2)
    return f"{y}-{(y + 1) % 100:02d}"


async def year(session: AsyncSession, fy: str) -> FilingYear:
    y = _start(fy)
    E, D = ItcEntry, ItcDocument
    ids = list((await session.execute(select(E.document_id).where(
        E.kind == MOVE, E.from_state == ELIGIBLE, E.to_state == CLAIMED, E.status == POSTED, E.period >= f"{y}-04", E.period <= f"{y + 1}-03")
        .distinct())).scalars())
    docs = list((await session.execute(select(D).where(D.id.in_(ids), D.route != REVERSE, D.doc_type != CN)
                                       .order_by(D.supplier_name, D.doc_date, D.id))).scalars()) if ids else []
    entries = await engine.entries_of(session, [d.id for d in docs])
    notes: dict[int, GstExceptionNote] = {}
    for n in (await session.execute(select(GstExceptionNote).where(
            GstExceptionNote.code == CODE, GstExceptionNote.period == f"{y + 1}-09").order_by(GstExceptionNote.id))).scalars():
        notes[n.entity_id] = n
    out: dict[str, SupplierFiling] = {}
    for d in docs:
        b = engine.balance(entries[d.id])
        taken = b.now[CLAIMED].plus(b.now[TEMPORARY]).total
        if not taken:
            continue
        held = any(r.cause == NOT_FILED for r in b.reasons)
        state = NOT_FILED if held else FILED if d.id in notes else TO_CHECK
        s = out.setdefault(d.supplier_gstin, SupplierFiling(supplier_gstin=d.supplier_gstin, supplier_name=d.supplier_name, claimed=_ZERO,
                                                            to_check=0, documents=[]))
        s.claimed += taken
        s.to_check += state == TO_CHECK
        s.documents.append(FilingDocument(id=d.id, ref=d.source_ref, doc_no=d.doc_no, doc_date=d.doc_date, claimed=taken, state=state,
                                          period=periods.month_of(d.doc_date or d.entry_date), note=notes[d.id].note if d.id in notes else ""))
    return FilingYear(fy=fy, check_by=dt.date(y + 1, 9, 30), reverse_by=dt.date(y + 1, 11, 30), suppliers=list(out.values()))


async def record(session: AsyncSession, fy: str, document_ids: list[int], filed: bool, reason: str, actor: int) -> None:
    """The answer from the portal, for one or more invoices of the year. Everything or nothing."""
    listed = {d.id: d for s in (await year(session, fy)).suppliers for d in s.documents}
    if set(document_ids) - set(listed):
        raise NotFoundError("One of these invoices is not in the list of this year.")
    y, current = _start(fy), periods.month_of(business_today())
    month = await engine.open_month(session, min(f"{y + 1}-10", current))
    for i in sorted(set(document_ids)):
        if not filed:
            if listed[i].state != NOT_FILED:
                await decisions.reverse(session, i, None, NOT_FILED, reason, actor, period=month)
            continue
        if listed[i].state == NOT_FILED:
            held = next(r for r in engine.balance((await engine.entries_of(session, [i]))[i]).reasons if r.cause == NOT_FILED)
            await decisions.end_reason(session, i, held.id, reason, actor, period=await engine.open_month(session, current))
        session.add(GstExceptionNote(period=f"{y + 1}-09", code=CODE, entity_type="itc_document", entity_id=i, amount=None,
                                     state=EXPLAINED, note=decisions._reason(reason), created_by=actor))
        await decisions._audit(session, engine.Register(session, await session.get(ItcDocument, i), [], actor), CODE, NONE, month, reason)
    await session.flush()
    await session.commit()
