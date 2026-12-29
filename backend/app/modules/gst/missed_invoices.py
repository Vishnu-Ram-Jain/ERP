"""Bills saved while the GST register was switched off (owner 2026-12-27): the list of those without an invoice, making the
invoices once the register is on again, and the record of everything that was left out.

An invoice made here has the number and the date of its bill, and the figures of the bill as it is now; ``created_at`` is the
moment it was really issued. A bill never gets a second first invoice: each is looked up again under the bill's lock. A
month that is reviewed or filed takes no document, so its bills stay on the list with their explanation.
"""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.dealer_transactions.models import ACTIVE as TXN_ACTIVE
from app.modules.dealer_transactions.models import DealerTransaction
from app.modules.dealers.models import Dealer
from app.modules.gst import options, periods, reconcile, sale_documents
from app.modules.gst import service as gst
from app.modules.gst.document_models import INV, OPEN, GstDocument, GstPeriod
from app.modules.gst.models import ImportRecord
from app.modules.sales import service as sales
from app.modules.sales.models import CANCELLED, Sale
from app.rbac.models import User

AT_ONCE = 200                                  # invoices made in one step


class MissedBill(BaseModel):
    sale_id: int
    bill_no: str
    bill_date: dt.date
    party_name: str
    taxable: Decimal
    tax: Decimal
    total: Decimal
    can_make: bool
    why_not: str = ""
    explained: str = ""                        # what somebody said about it: "reported in Zinger"


class Missed(BaseModel):
    register_on: bool
    total: int
    can_make: int
    taxable: Decimal
    tax: Decimal
    items: list[MissedBill]                    # oldest first


async def _bills(session: AsyncSession, only: set[int] | None = None) -> list[MissedBill]:
    start = await options.register_start(session)
    if start is None or start > business_today():
        return []
    rows = [s for s in await reconcile.without_invoice(session, start, None) if s.status != CANCELLED and (only is None or s.id in only)]
    if not rows:
        return []
    said = {r.entity_id: r.note for r in await reconcile.with_notes(session, [reconcile.missing_invoice(s) for s in rows])}
    closed = dict((await session.execute(select(GstPeriod.period, GstPeriod.status).where(GstPeriod.status != OPEN))).all())
    imported = set((await session.execute(select(ImportRecord.entity_id).where(ImportRecord.entity_type == "sale"))).scalars())
    registered: dict[dt.date, bool] = {}
    out = []
    for s in rows:
        month, day = periods.month_of(s.bill_date), s.bill_date
        if day not in registered:
            reg = await gst.registration_on(session, day)
            registered[day] = reg is not None and reg.status == "active"
        why = (f"The month {month} is {'reviewed' if closed[month] == 'reviewed' else 'filed'}" if month in closed
               else "Imported from the old system" if s.id in imported
               else "No active GST registration on its date" if not registered[day] else "")
        out.append(MissedBill(sale_id=s.id, bill_no=s.bill_no, bill_date=day, party_name=s.party_name, taxable=money(s.taxable_value),
                              tax=money(s.cgst + s.sgst + s.igst), total=money(s.bill_total), can_make=not why, why_not=why,
                              explained=said.get(s.id, "")))
    return out


async def preview(session: AsyncSession) -> Missed:
    """Every bill without its invoice. Writes nothing; it also works while the register is off."""
    rows = await _bills(session)
    return Missed(register_on=await options.register_on(session), total=len(rows), can_make=sum(r.can_make for r in rows),
                  taxable=sum((r.taxable for r in rows), Decimal("0")), tax=sum((r.tax for r in rows), Decimal("0")), items=rows)


async def make(session: AsyncSession, sale_ids: list[int], actor: int) -> int:
    """The invoices of the bills chosen in the preview, all or none. A bill that has got its invoice since is passed over.
    Returns how many were made."""
    wanted = sorted(set(sale_ids))
    if len(wanted) > AT_ONCE:
        raise ConflictError(f"Choose up to {AT_ONCE} bills at a time.")
    for i in wanted:                                # the lock order of every bill: bills, branch, month
        await lock_row(session, Sale, i)
    await gst.lock_branch(session)
    if not await options.register_on(session):
        raise ConflictError("The GST register is switched off. Switch it on first (Settings → GST → Register and options).")
    found = {b.sale_id: b for b in await _bills(session, set(wanted))}
    have = set((await session.execute(select(GstDocument.sale_id).where(GstDocument.sale_id.in_(wanted), GstDocument.doc_type == INV)))
               .scalars())
    made = 0
    for i in wanted:
        if i in have:
            continue
        if i not in found:
            raise NotFoundError("One of these bills is not on the list any more. Load the page again. Nothing was made.")
        if not found[i].can_make:
            raise ConflictError(f"Bill {found[i].bill_no}: {found[i].why_not}. Nothing was made.")
        sale = await sales.load(session, i)
        await sale_documents.issue_first(session, sale, (await sales.events_of(session, i))[-1], actor)
        await record_audit(session, actor_user_id=actor, action="gst_included", entity_type=sales.ENTITY, entity_id=i,
                           after={"ref": sale.bill_no, "date": sale.bill_date.isoformat(), "explained": found[i].explained})
        made += 1
    await session.commit()
    return made


# ------------------------------------------------------------------ what was left out
class Excluded(BaseModel):
    """One record of the audit log: saved while the register was off, by whom, and what became of it."""
    entity_type: str                           # sale | dealer_transaction
    entity_id: int
    ref: str
    party_name: str
    date: dt.date
    saved_at: dt.datetime
    saved_by: str
    taxable: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    pure_wt: Decimal | None = None
    state: str                                 # invoiced | cancelled | explained | missing
    note: str = ""
    invoiced_at: dt.datetime | None = None


async def excluded(session: AsyncSession, page: int, page_size: int) -> tuple[list[Excluded], int]:
    """Newest first. The records themselves never change."""
    where = AuditLog.action == sale_documents.EXCLUDED
    total = (await session.execute(select(func.count()).select_from(AuditLog).where(where))).scalar_one()
    logs = list((await session.execute(select(AuditLog).where(where).order_by(AuditLog.id.desc()).offset((page - 1) * page_size)
                                       .limit(page_size))).scalars())
    names = await sales.user_names(session, {a.actor_user_id for a in logs})
    bill_ids = {a.entity_id for a in logs if a.entity_type == sales.ENTITY}
    txn_ids = {a.entity_id for a in logs if a.entity_type != sales.ENTITY}
    bills = {s.id: s for s in (await session.execute(select(Sale.id, Sale.party_name, Sale.status).where(Sale.id.in_(bill_ids)))).all()}
    issued = dict((await session.execute(select(GstDocument.sale_id, func.min(GstDocument.created_at)).where(
        GstDocument.sale_id.in_(bill_ids), GstDocument.doc_type == INV).group_by(GstDocument.sale_id))).all())
    txns = {t.id: t for t in (await session.execute(select(DealerTransaction.id, DealerTransaction.status, Dealer.name).join(
        Dealer, Dealer.id == DealerTransaction.dealer_id).where(DealerTransaction.id.in_(txn_ids)))).all()}
    said = await reconcile.said_about(session, {("sale", i) for i in bill_ids} | {("dealer_transaction", i) for i in txn_ids})
    out = []
    for a in logs:
        v, bill = a.after or {}, a.entity_type == sales.ENTITY
        row = bills.get(a.entity_id) if bill else txns.get(a.entity_id)
        gone = row is None or row.status == CANCELLED if bill else row is None or row.status != TXN_ACTIVE
        note = said.get(("sale" if bill else "dealer_transaction", a.entity_id), "")
        out.append(Excluded(
            entity_type=a.entity_type, entity_id=a.entity_id, ref=v.get("ref", ""), date=v["date"], saved_at=a.created_at,
            party_name="" if row is None else row.party_name if bill else row.name, saved_by=names.get(a.actor_user_id, ""),
            **{k: v.get(k) for k in ("taxable", "tax", "total", "pure_wt")}, invoiced_at=issued.get(a.entity_id) if bill else None,
            state="invoiced" if bill and a.entity_id in issued else "cancelled" if gone else "explained" if note else "missing", note=note))
    return out, total
