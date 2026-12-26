"""The purchase side of the GST registers (Phase 1B, section 2): purchases and silver received with the GST saved on each,
and the credit notes of dealers for goods sent back. Read only. The GST shown is recorded, not confirmed as credit: that
belongs to Phase 2. Piece cost and markup are never part of it.
"""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.list_query import ListParams, SortParams, sort_items
from app.modules.dealer_transactions.models import ACTIVE, DealerTransaction
from app.modules.dealers.models import Dealer
from app.modules.gst.dealer_models import NOTE_ACTIVE, RECEIVED, DealerTransactionGst, PurchaseReturnCreditNote
from app.modules.gst.returns import first_day, last_day
from app.modules.purchase_returns import credit_notes
from app.modules.purchase_returns.models import PurchaseReturn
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
    return_id: int
    return_no: str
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


async def purchases(session: AsyncSession, period: str) -> list[PurchaseRow]:
    a, b = first_day(period), last_day(period)
    out = []
    for p in (await session.execute(select(Purchase).where(
            Purchase.is_deleted.is_(False), Purchase.status == STATUS_POSTED, Purchase.transaction_date >= a,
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


async def waiting_returns(session: AsyncSession, until: dt.date, since: dt.date | None = None) -> list[tuple[PurchaseReturn, Decimal | None, Decimal | None]]:
    """Active returns of goods bought with GST that have no credit note of the dealer yet, with their value and GST."""
    has_note = select(PurchaseReturnCreditNote.id).where(
        PurchaseReturnCreditNote.purchase_return_id == PurchaseReturn.id,
        PurchaseReturnCreditNote.status == NOTE_ACTIVE).exists()
    where = [PurchaseReturn.is_deleted.is_(False), PurchaseReturn.status == ACTIVE, PurchaseReturn.return_date <= until, ~has_note]
    if since is not None:
        where.append(PurchaseReturn.return_date >= since)
    out = []
    for r in (await session.execute(select(PurchaseReturn).where(*where).order_by(PurchaseReturn.return_date,
                                                                                  PurchaseReturn.id))).unique().scalars():
        value, tax, has_gst = await credit_notes.expected(session, r)
        if has_gst:
            out.append((r, value, tax))
    return out


async def dealer_notes(session: AsyncSession, period: str) -> list[DealerNoteRow]:
    """The notes received in the month, and every return still waiting for one at its end (today, in the running month)."""
    a, b = first_day(period), last_day(period)
    N, R = PurchaseReturnCreditNote, PurchaseReturn
    rows = [DealerNoteRow(
        key=f"n{n.id}", return_id=r.id, return_no=r.return_no, return_date=r.return_date, dealer_name=d.name,
        dealer_gstin=(d.gstin_number or "").strip().upper(), note_no=n.note_no, note_date=n.note_date, received_on=n.received_on,
        taxable=n.taxable, cgst=n.cgst, sgst=n.sgst, igst=n.igst, tax=n.cgst + n.sgst + n.igst,
        state="received" if n.status == NOTE_ACTIVE else "cancelled") for n, r, d in (await session.execute(
            select(N, R, Dealer).join(R, R.id == N.purchase_return_id).join(Dealer, Dealer.id == R.dealer_id)
            .where(N.received_on >= a, N.received_on <= b).order_by(N.received_on, N.id))).unique().all()]
    waiting = await waiting_returns(session, min(b, business_today()))
    dealers = {d.id: d for d in (await session.execute(select(Dealer).where(
        Dealer.id.in_({r.dealer_id for r, *_ in waiting})))).unique().scalars()} if waiting else {}
    for r, value, tax in waiting:
        d = dealers[r.dealer_id]
        rows.append(DealerNoteRow(key=f"r{r.id}", return_id=r.id, return_no=r.return_no, return_date=r.return_date,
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
