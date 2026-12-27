"""The purchase side of the GST registers (Phase 1B, section 2): purchases and silver received with the GST saved on each,
and the credit notes of dealers for goods sent back. Read only. The GST shown is recorded, not confirmed as credit: that
belongs to Phase 2. Piece cost and markup are never part of it.

Nothing from before the register's first day is listed or warned about, also when that day is inside a month (owner
2026-12-28). A purchase that was added to the input credit register by hand (``itc.start_list``) still counts.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.list_query import ListParams, SortParams, sort_items
from app.common.money import money
from app.modules.dealer_transactions.models import ACTIVE, DealerTransaction
from app.modules.dealers.models import Dealer
from app.modules.gst import options
from app.modules.gst.dealer_models import NOTE_ACTIVE, RECEIVED, DealerTransactionGst, PurchaseReturnCreditNote
from app.modules.gst.returns import first_day, last_day
from app.modules.purchase_returns import credit_notes
from app.modules.purchase_returns.models import PurchaseReturn, PurchaseReturnItem
from app.modules.purchases.models import STATUS_POSTED, Purchase

_ZERO = Decimal("0")
T, G = DealerTransaction, DealerTransactionGst


class PurchaseRow(BaseModel):
    key: str
    kind: str                                  # purchase | silver
    id: int
    ref: str
    date: dt.date
    dealer_name: str
    dealer_gstin: str
    invoice_no: str
    invoice_date: dt.date | None
    taxable: Decimal | None                    # None: a purchase from before the settlement rules
    cgst: Decimal | None                       # None: the split was never recorded
    sgst: Decimal | None
    igst: Decimal | None
    tax: Decimal
    reverse_charge: bool
    warnings: list[str]


class DealerNoteRow(BaseModel):
    key: str
    kind: str                                  # CN | DN
    return_id: int | None                      # the return, or the purchase whose price the note changed
    purchase_id: int | None
    return_no: str                             # number and date of either
    return_date: dt.date
    dealer_name: str
    dealer_gstin: str
    note_no: str
    note_date: dt.date | None
    received_on: dt.date | None
    taxable: Decimal | None                    # of the note; while waiting, the value on our records
    cgst: Decimal | None
    sgst: Decimal | None
    igst: Decimal | None
    tax: Decimal | None
    state: str                                 # received | waiting | cancelled


@dataclass
class Listed:
    items: list
    total: int
    totals: dict[str, Decimal]


async def since(session: AsyncSession, day: dt.date) -> dt.date:
    """``day``, or the register's first day when that is later."""
    start = await options.register_start(session)
    return day if start is None else max(day, start)


def _added():
    """The purchase is in the input credit register."""
    from app.modules.itc.models import ACTIVE as KEPT, ItcDocument                         # no import cycle
    return select(ItcDocument.id).where(ItcDocument.purchase_id == Purchase.id, ItcDocument.status == KEPT).exists()


async def counted(session: AsyncSession):
    """The purchases the GST pages look at, as a condition."""
    start = await options.register_start(session)
    return _added() if start is None else or_(Purchase.transaction_date >= start, _added())


async def purchases(session: AsyncSession, period: str) -> list[PurchaseRow]:
    a, b = first_day(period), last_day(period)
    out = []
    for p in (await session.execute(select(Purchase).where(
            Purchase.is_deleted.is_(False), Purchase.status == STATUS_POSTED, await counted(session), Purchase.transaction_date >= a,
            Purchase.transaction_date <= b).order_by(Purchase.transaction_date, Purchase.id))).unique().scalars():
        tax = Decimal(p.tax_amount or 0)
        known = bool(p.tax_source)
        warnings = []
        if tax and not p.supplier_gstin:
            warnings.append("GST charged, but the dealer has no GSTIN")
        if tax and not known:
            warnings.append("CGST, SGST and IGST were not saved separately")
        if (tax or p.reverse_charge) and not (p.invoice_no or "").strip():
            warnings.append("No invoice number of the dealer")
        out.append(PurchaseRow(
            key=f"p{p.id}", kind="purchase", id=p.id, ref=p.receipt_no, date=p.transaction_date,
            dealer_name=p.dealer.name if p.dealer else "", dealer_gstin=p.supplier_gstin, invoice_no=p.invoice_no or "",
            invoice_date=p.supplier_invoice_date, taxable=p.tax_base if p.calc_version else None,
            cgst=p.cgst if known else None, sgst=p.sgst if known else None, igst=p.igst if known else None, tax=tax,
            reverse_charge=p.reverse_charge, warnings=warnings))
    for t, g, d in await silver(session, period, RECEIVED):
        warnings = [] if g.supplier_invoice_no else ["No invoice number of the dealer"]
        tax = g.cgst + g.sgst + g.igst
        if tax and not (d.gstin_number or "").strip():
            warnings.append("GST charged, but the dealer has no GSTIN")
        out.append(PurchaseRow(
            key=f"t{t.id}", kind="silver", id=t.id, ref=t.txn_no, date=t.txn_date, dealer_name=d.name,
            dealer_gstin=(d.gstin_number or "").strip().upper(), invoice_no=g.supplier_invoice_no,
            invoice_date=g.supplier_invoice_date, taxable=g.taxable, cgst=g.cgst, sgst=g.sgst, igst=g.igst, tax=tax,
            reverse_charge=False, warnings=warnings))
    return sorted(out, key=lambda r: (r.date, r.key))


async def silver(session: AsyncSession, period: str, kind: str) -> list[tuple[DealerTransaction, DealerTransactionGst, Dealer]]:
    """The active silver entries of a month with the GST record of their current version."""
    return [tuple(r) for r in (await session.execute(
        select(T, G, Dealer).join(G, (G.transaction_id == T.id) & (G.version == T.version)).join(Dealer, Dealer.id == T.dealer_id)
        .where(T.is_deleted.is_(False), T.status == ACTIVE, G.kind == kind, T.txn_date >= first_day(period),
               T.txn_date <= last_day(period)).order_by(T.txn_date, T.id))).unique().all()]


async def waiting_returns(session: AsyncSession, until: dt.date, from_day: dt.date | None = None
                          ) -> list[tuple[PurchaseReturn, Decimal | None, Decimal | None]]:
    """Active returns of goods bought with GST whose GST no credit note of the dealer covers yet, with the value and GST that is
    still missing."""
    from app.modules.itc.matching import tolerance                                       # no import cycle
    where = [PurchaseReturn.is_deleted.is_(False), PurchaseReturn.status == ACTIVE, PurchaseReturn.return_date <= until]
    if from_day is not None:
        where.append(PurchaseReturn.return_date >= from_day)
    if (start := await options.register_start(session)) is not None:
        I = PurchaseReturnItem
        where.append(or_(PurchaseReturn.return_date >= start, select(I.id).join(Purchase, Purchase.id == I.purchase_id).where(
            I.return_id == PurchaseReturn.id, I.version == PurchaseReturn.version, _added()).exists()))
    N = PurchaseReturnCreditNote
    got = {r[0]: r[1:] for r in (await session.execute(select(N.purchase_return_id, func.sum(N.taxable), func.sum(
        N.cgst + N.sgst + N.igst)).where(N.status == NOTE_ACTIVE, N.purchase_return_id.is_not(None)).group_by(N.purchase_return_id))).all()}
    within, out = await tolerance(session), []
    for r in (await session.execute(select(PurchaseReturn).where(*where).order_by(PurchaseReturn.return_date,
                                                                                  PurchaseReturn.id))).unique().scalars():
        value, tax, has_gst = await credit_notes.expected(session, r)
        if r.id in got:                        # a further note may still come: only a known difference is listed
            value = None if value is None else max(money(value - got[r.id][0]), _ZERO)
            tax = None if tax is None else money(tax - got[r.id][1])
            has_gst = tax is not None and tax > within
        if has_gst:
            out.append((r, value, tax))
    return out


async def dealer_notes(session: AsyncSession, period: str) -> list[DealerNoteRow]:
    """The notes received in the month, and every return still waiting for one at its end (today, in the running month)."""
    a, b = await since(session, first_day(period)), last_day(period)
    N, R, P = PurchaseReturnCreditNote, PurchaseReturn, Purchase
    rows = [DealerNoteRow(
        key=f"n{n.id}", kind=n.kind, return_id=n.purchase_return_id, purchase_id=n.purchase_id, dealer_name=d.name,
        return_no=r.return_no if r is not None else p.receipt_no, return_date=r.return_date if r is not None else p.transaction_date,
        dealer_gstin=(d.gstin_number or "").strip().upper(), note_no=n.note_no, note_date=n.note_date, received_on=n.received_on,
        taxable=n.taxable, cgst=n.cgst, sgst=n.sgst, igst=n.igst, tax=n.cgst + n.sgst + n.igst,
        state="received" if n.status == NOTE_ACTIVE else "cancelled") for n, r, p, d in (await session.execute(
            select(N, R, P, Dealer).outerjoin(R, R.id == N.purchase_return_id).outerjoin(P, P.id == N.purchase_id)
            .join(Dealer, Dealer.id == func.coalesce(R.dealer_id, P.dealer_id))
            .where(N.received_on >= a, N.received_on <= b).order_by(N.received_on, N.id))).unique().all()]
    waiting = await waiting_returns(session, min(b, business_today()))
    dealers = {d.id: d for d in (await session.execute(select(Dealer).where(
        Dealer.id.in_({r.dealer_id for r, *_ in waiting})))).unique().scalars()} if waiting else {}
    for r, value, tax in waiting:
        d = dealers[r.dealer_id]
        rows.append(DealerNoteRow(key=f"r{r.id}", kind="CN", return_id=r.id, purchase_id=None, return_no=r.return_no, return_date=r.return_date,
                                  dealer_name=d.name, dealer_gstin=(d.gstin_number or "").strip().upper(), note_no="",
                                  note_date=None, received_on=None, taxable=value, cgst=None, sgst=None, igst=None, tax=tax,
                                  state="waiting"))
    return rows


def page(rows: list, params: ListParams, search: tuple[str, ...], money_columns: tuple[str, ...],
         counts=lambda r: True) -> Listed:
    """Search, sort and page a month's rows. The totals cover every matching row."""
    if params.search and (q := params.search.strip().lower()):
        rows = [r for r in rows if any(q in str(getattr(r, f) or "").lower() for f in search)]
    totals = {c: sum((getattr(r, c) for r in rows if counts(r) and getattr(r, c) is not None), _ZERO) for c in money_columns}
    if rows:
        rows = sort_items(rows, SortParams(sort_by=params.sort_by, sort_dir=params.sort_dir),
                          {f: (lambda r, f=f: getattr(r, f)) for f in type(rows[0]).model_fields if f != "warnings"})
    start = (params.page - 1) * params.page_size
    return Listed(rows[start:start + params.page_size], len(rows), totals)
