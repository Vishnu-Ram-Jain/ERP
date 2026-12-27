"""The credit register follows our own records (GST Phase 2, section 3 of the design).

Each source calls its ``sync_...`` inside its own save, with its locks held. Only documents dated on or after the start of
the GST register get a row: nothing is made up for earlier purchases or expenses. The source is never changed from here.
After GST was claimed, a change of the source that lowers it leaves the claim as filed and is listed as an exception.
"""
import datetime as dt
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.gstin import normalise
from app.modules.dealers.models import Dealer
from app.modules.gst import options, periods
from app.modules.gst.dealer_models import NOTE_ACTIVE, PurchaseReturnCreditNote
from app.modules.gst.document_models import CN
from app.modules.gst.service import values
from app.modules.itc import engine, reverse_charge
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import (
    ACTIVE,
    AMENDED,
    BLOCKED,
    CANCELLED,
    CLAIMED,
    FILED_CLAIM,
    MOVE,
    ON_THE_BILL,
    OTHER,
    PENDING,
    REVERSE,
    WITHDRAWN,
    ItcDocument,
    SupplierBill,
)
from app.modules.purchases.models import STATUS_POSTED, Purchase
from app.modules.purchases.receipts import fy_code

ENTITY = "itc_document"
DAYS = 180
_IDENTITY = ("supplier_gstin", "doc_type", "doc_key", "doc_date", "taxable", "cgst", "sgst", "igst")


def doc_key(number: str | None) -> str:
    """An invoice number for comparing only: no spaces, dashes, slashes, capitals or leading zeros."""
    return re.sub(r"[^0-9a-z]", "", re.sub(r"(?<![0-9])0+(?=[0-9])", "", (number or "").lower()))


def claim_limit(doc_date: dt.date | None) -> dt.date | None:
    """30 November after the financial year of the invoice (CGST Act s.16(4)). An earlier annual return ends it sooner."""
    return periods.last_day_for_notes(doc_date) if doc_date else None


@dataclass
class Source:
    field: str                                 # purchase_id, dealer_transaction_id, supplier_bill_id, credit_note_id
    id: int
    ref: str
    entry_date: dt.date
    name: str
    gstin: str
    taxable: object
    tax: Tax
    doc_no: str = ""
    doc_date: dt.date | None = None
    doc_type: str = "INV"
    dealer_id: int | None = None
    supplier_type: str = ""
    route: str = OTHER
    time_of_supply: dt.date | None = None
    not_claimable: Tax = field(default_factory=lambda: NONE)       # as the user marked it on the bill
    why_not: str = ""

    def columns(self) -> dict:
        day = self.doc_date
        rcm = self.route == REVERSE
        return {
            "doc_type": self.doc_type, "source_ref": self.ref, "entry_date": self.entry_date, "supplier_gstin": self.gstin,
            "supplier_name": self.name[:200], "supplier_type": self.supplier_type, "dealer_id": self.dealer_id,
            "doc_no": self.doc_no, "doc_key": doc_key(self.doc_no), "doc_date": day, "fy": fy_code(day) if day else "",
            "route": self.route, "taxable": self.taxable, **self.tax.heads(),
            "last_day_180": day + dt.timedelta(days=DAYS) if day and not rcm and self.doc_type != CN else None,
            "claim_limit": claim_limit(self.time_of_supply if rcm else day),
            "liability_period": periods.month_of(self.time_of_supply) if rcm else None}


async def of(session: AsyncSession, column: str, source_id: int) -> ItcDocument | None:
    return (await session.execute(select(ItcDocument).where(
        getattr(ItcDocument, column) == source_id, ItcDocument.status == ACTIVE).execution_options(populate_existing=True)
    )).scalar_one_or_none()


async def _sync(session: AsyncSession, s: Source, actor: int, reason: str, before_erp: tuple | None = None) -> ItcDocument:
    """``before_erp``: (GST claimed before the register started, the day of that return)."""
    doc = await of(session, s.field, s.id)
    new = doc is None
    before = None
    if new:
        doc = ItcDocument(**{s.field: s.id}, **s.columns(), status=ACTIVE, version=1, before_erp=before_erp is not None,
                          created_by=actor, updated_by=actor)
        session.add(doc)
        await session.flush()
    reg = (await engine.opened(session, [doc.id], actor))[doc.id]
    doc = reg.doc
    if not new:
        before = values(doc)
        wanted = s.columns()
        if all(getattr(doc, k) == v for k, v in wanted.items()) and _on_the_bill(reg) == s.not_claimable:
            return doc
        if any(getattr(doc, k) != wanted[k] for k in _IDENTITY):
            from app.modules.itc import matching
            await matching.forget(session, reg, reason or "Our record was changed")
        for k, v in wanted.items():
            setattr(doc, k, v)
        doc.version, doc.updated_by = doc.version + 1, actor
    if new and before_erp is not None and before_erp[0].total:
        claimed, day = before_erp
        await reg.move(claimed, None, CLAIMED, FILED_CLAIM, period=periods.month_of(day), entry_date=day, reason=reason)
    if s.doc_type != CN:                       # a credit note holds no credit: it lowers that of its invoice (``itc.notes``)
        await reg.record(s.tax, *(() if new else (AMENDED, reason)))
    await _mark(reg, s)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create" if new else "update", entity_type=ENTITY, entity_id=doc.id,
                       before=before, after=values(doc))
    from app.modules.itc import matching
    await matching.rematch(session, reg)
    return doc


def _on_the_bill(reg: engine.Register) -> Tax:
    out = NONE
    for e in reg.entries:
        if e.kind == MOVE and e.cause == ON_THE_BILL and e.status != WITHDRAWN:
            out = out.plus(Tax.of(e)) if e.to_state == BLOCKED else out.minus(Tax.of(e))
    return out


async def _mark(reg: engine.Register, s: Source) -> None:
    """The part the bill itself says cannot be claimed."""
    change = s.not_claimable.minus(_on_the_bill(reg))
    less = NONE.minus(change).above_zero().lower(reg.balance.now[BLOCKED])
    await reg.move(less, BLOCKED, PENDING, ON_THE_BILL, reason=s.why_not)
    more = change.above_zero()
    if more.total:
        if not more.within(reg.balance.now[PENDING]):
            await reg.unconfirm(s.why_not)
        await reg.move(more.lower(reg.balance.now[PENDING]), PENDING, BLOCKED, ON_THE_BILL, reason=s.why_not)


async def drop(session: AsyncSession, column: str, source_id: int, actor: int, reason: str) -> None:
    """The source was cancelled: what was not claimed leaves the register; what was claimed stays, as an exception."""
    doc = await of(session, column, source_id)
    if doc is None:
        return
    reg = (await engine.opened(session, [doc.id], actor))[doc.id]
    before = values(reg.doc)
    from app.modules.itc import matching
    await matching.forget(session, reg, reason or "Our record was cancelled", always=True)
    if reg.doc.doc_type != CN:
        await reg.record(NONE, AMENDED, reason)
    reg.doc.status, reg.doc.version, reg.doc.updated_by = CANCELLED, reg.doc.version + 1, actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type=ENTITY, entity_id=reg.doc.id, before=before,
                       after=values(reg.doc))


# ------------------------------------------------------------------ the sources
async def sync_purchase(session: AsyncSession, p: Purchase, actor: int, *, reason: str = "", before: tuple | None = None
                        ) -> ItcDocument | None:
    """After a purchase was posted, amended or cancelled. ``before``: the Admin adds one from before the start of the register
    (``start_list``); from then on it is followed like any other."""
    if p.status != STATUS_POSTED:
        await drop(session, "purchase_id", p.id, actor, reason)
        return None
    if before is None and not await options.register_active(session, p.transaction_date) and await of(session, "purchase_id", p.id) is None:
        return None
    dealer = await session.get(Dealer, p.dealer_id)
    common = dict(field="purchase_id", id=p.id, ref=p.receipt_no, entry_date=p.transaction_date, name=dealer.name,
                  gstin=normalise(p.supplier_gstin), doc_no=(p.invoice_no or "").strip(), dealer_id=p.dealer_id,
                  supplier_type=p.supplier_reg_type or "")
    if p.reverse_charge:
        from app.modules.gst import self_invoice
        figures = await self_invoice.figures(session, p)
        if figures is None:                    # its Self-Invoice belongs to a month that has ended: it stays as issued
            return None
        taxable, tax = figures
        paid = min((x.created_at.date() for x in p.active_payments), default=None)
        day, _ = reverse_charge.goods(received_on=p.transaction_date, paid_on=paid, invoice_date=p.supplier_invoice_date,
                                      recorded=business_today())
        return await _sync(session, Source(**common, taxable=taxable, tax=tax, route=REVERSE, time_of_supply=day,
                                           doc_date=p.supplier_invoice_date or p.transaction_date), actor, reason)
    tax, taxable = Tax(p.cgst or 0, p.sgst or 0, p.igst or 0) if p.tax_source else NONE, p.tax_base or 0
    for n in (await session.execute(select(PurchaseReturnCreditNote).where(
            PurchaseReturnCreditNote.purchase_id == p.id, PurchaseReturnCreditNote.status == NOTE_ACTIVE))).scalars():
        # A dealer's note for the changed price is a document of its own: the invoice keeps the GST it was issued with.
        sign = 1 if n.kind == CN else -1
        tax, taxable = tax.plus(Tax(*(sign * v for v in Tax.of(n)))), taxable + sign * n.taxable
    if not tax.total:
        await drop(session, "purchase_id", p.id, actor, reason)
        return None
    return await _sync(session, Source(**common, taxable=taxable, tax=tax, doc_date=p.supplier_invoice_date), actor, reason, before)


async def sync_note(session: AsyncSession, n: PurchaseReturnCreditNote, *, gstin: str, name: str, supplier_type: str, actor: int) -> None:
    """The dealer's own note, to be compared with the GSTR-2B. A debit note carries GST of its own to claim."""
    await _sync(session, Source(field="credit_note_id", id=n.id, ref=n.note_no, entry_date=n.received_on, name=name, gstin=gstin,
                                taxable=n.taxable, tax=Tax.of(n), doc_no=n.note_no, doc_date=n.note_date, doc_type=n.kind,
                                dealer_id=n.dealer_id, supplier_type=supplier_type), actor, n.reason)


async def sync_silver(session: AsyncSession, txn, dealer: Dealer, g, actor: int, *, reason: str = "") -> None:
    """After silver was received from a dealer, changed, or its invoice number filled in. ``g``: the GST record of the
    current version; None when it holds no silver or the entry was cancelled."""
    if g is None or not (g.cgst + g.sgst + g.igst):
        await drop(session, "dealer_transaction_id", txn.id, actor, reason)
        return
    if not await options.register_active(session, txn.txn_date):
        return
    await _sync(session, Source(
        field="dealer_transaction_id", id=txn.id, ref=txn.txn_no, entry_date=txn.txn_date, name=dealer.name,
        gstin=normalise(dealer.gstin_number), doc_no=g.supplier_invoice_no, doc_date=g.supplier_invoice_date, dealer_id=dealer.id,
        supplier_type=dealer.gst_reg_type or "", taxable=g.taxable, tax=Tax.of(g)), actor, reason)


async def sync_bill(session: AsyncSession, b: SupplierBill, ref: str, day: dt.date, actor: int, *, reason: str = "") -> None:
    """After the GST bill of an expense, order purchase or Non-Tag Entry was saved, changed or cancelled."""
    if b.status != ACTIVE:
        await drop(session, "supplier_bill_id", b.id, actor, reason)
        return
    tax = Tax.of(b)
    if not tax.total:
        await drop(session, "supplier_bill_id", b.id, actor, reason)
        return
    claimable = Tax(b.claim_cgst, b.claim_sgst, b.claim_igst)
    rcm = bool(b.reverse_charge_case)
    await _sync(session, Source(
        field="supplier_bill_id", id=b.id, ref=ref, entry_date=day, name=b.supplier_name, gstin=b.supplier_gstin,
        doc_no=b.invoice_no, doc_date=b.invoice_date, supplier_type="regular" if b.supplier_gstin else "unregistered",
        taxable=b.taxable, tax=tax, route=REVERSE if rcm else OTHER, time_of_supply=b.time_of_supply,
        not_claimable=tax.minus(claimable), why_not=b.reason), actor, reason)
