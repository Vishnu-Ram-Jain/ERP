"""Whether the GST month agrees with the bills, dealer entries, stock and ledgers, and what is still open in it (GST Phase 1B,
section 3.19). Worked out fresh each time from the records; only what a person said about an open point is stored.

An exception is ``blocking`` (it must be put right), ``to_explain`` (the shop writes a short reason: a document is missing or
two figures differ) or ``information``. What the accountant has answered is information and holds up no month (owner
2026-12-28; the answers are in docs/GST_MODULE.md, not in the program).
"""
import datetime as dt
from collections import defaultdict
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.common.dates import fy_code
from app.common.money import money
from app.modules.dealer_transactions.models import (
    ACTIVE,
    METAL,
    OPENING,
    PAY,
    PURCHASE,
    PURCHASE_RETURN,
    DealerTransaction,
    DealerTransactionAllocation,
    DealerTransactionExchange,
)
from app.modules.dealers.ledger import DealerLedgerEntry
from app.modules.gst import document_views, metal, options, registers, returns
from app.modules.gst import documents as docs
from app.modules.gst import service as gst
from app.modules.gst.dealer_models import GIVEN, RECEIVED, DealerTransactionGst
from app.modules.gst.document_models import (
    CN,
    DN,
    DOC_CANCELLED,
    FILED,
    INV,
    ISSUED,
    MI,
    PV,
    SI,
    SUPERSEDED,
    GstDocument,
    GstDocumentDetail,
    GstPeriod,
)
from app.modules.gst.models import REPORTED, ImportRecord
from app.modules.gst.reference import REPAIR_CODE
from app.modules.gst.return_models import (
    C_OPEN,
    C_REPORTED,
    EXPLAINED,
    GSTR1,
    GSTR1A,
    GSTR3B,
    OUTWARD,
    POSITION,
    R_GSTR1A,
    R_LATER,
    TAX_TYPE,
    GstCorrection,
    GstExceptionNote,
    GstFilingDocument,
    GstPeriodFiling,
)
from app.modules.gst.returns import FIGURES, Figures, Month, first_day, last_day
from app.modules.gst.supply import COUNTER_OTHER_STATE
from app.modules.instance import numbers
from app.modules.metal_stock.models import ShopMetalMovement, ShopMetalStock
from app.modules.metal_stock.service import tracked
from app.modules.orders.models import ProductOrder, ProductOrderEvent, ProductOrderPayment
from app.modules.purchases.models import Purchase
from app.modules.sales.models import CANCELLED, EV_CANCEL, Sale, SaleEvent
from app.modules.schemes.models import GIFT_ISSUED, SchemeGiftIssue

_ZERO = Decimal("0")
# A bill and its documents may differ by a few paise that no note took yet (notes.PAISA).
PAISA = Decimal("0.05")
AGREES, DIFFERS, WAITING = "agrees", "differs", "waiting"
BLOCKING, TO_EXPLAIN, INFORMATION = "blocking", "to_explain", "information"
NO_INVOICE = "bill_without_invoice"
# Settled by the accountant's answers. A return recorded before 2026-12-28 may still name one as open.
ANSWERED = frozenset({
    "revised_business_invoice", "revised_consumer_invoices", "cancelled_after_delivery", "counter_sale_other_state", "tax_type_chosen",
    "repair_advance", "note_without_address", "address_added_later", "missed_sale", "historical_note", "metal_invoice_older_purchase",
    "silver_for_return"})
D, S, T, G = GstDocument, Sale, DealerTransaction, DealerTransactionGst
_SIGN = case((D.doc_type == CN, -1), else_=1)


class Check(BaseModel):
    no: int
    title: str
    rule: str
    state: str
    left_label: str = ""
    left: Decimal | None = None
    right_label: str = ""
    right: Decimal | None = None
    problems: list[str] = []


class ExceptionRow(BaseModel):
    key: str
    period: str
    code: str
    type: str
    title: str
    text: str
    ref: str = ""
    entity_type: str = ""
    entity_id: int | None = None
    amount: Decimal | None = None
    open_type: str = ""                        # which record opens from the row
    open_id: int | None = None
    carried: bool = False                      # from an earlier month that was filed with it open
    state: str = "open"                        # open | explained
    note: str = ""
    note_id: int | None = None

    @property
    def stops_review(self) -> bool:
        return self.type == BLOCKING or self.type == TO_EXPLAIN and self.state == "open"


def _day(d: dt.date) -> str:
    return f"{d:%d-%m-%Y}"


# ------------------------------------------------------------------ documents against their bills and entries
class Pair(BaseModel):
    id: int
    ref: str
    documents: Figures
    documents_total: Decimal
    source: Figures
    source_total: Decimal

    @property
    def off(self) -> bool:
        return abs(self.documents_total - self.source_total) > PAISA or any(
            abs(getattr(self.documents, k) - getattr(self.source, k)) > PAISA for k in FIGURES)

    @property
    def problem(self) -> str:
        return (f"{self.ref}: its documents come to {self.documents.taxable:,.2f} + GST {self.documents.tax:,.2f}, the record "
                f"to {self.source.taxable:,.2f} + GST {self.source.tax:,.2f}")


async def _sums(session: AsyncSession, column, types: tuple[str, ...]) -> dict[int, tuple[Figures, Decimal]]:
    return {r[0]: (Figures(**{k: money(v) for k, v in zip(FIGURES, r[1:5])}), money(r[5])) for r in (await session.execute(
        select(column, *(func.sum(_SIGN * getattr(D, k)) for k in FIGURES), func.sum(_SIGN * D.total))
        .where(column.is_not(None), D.statutory.is_(True), D.status == ISSUED, D.doc_type.in_(types)).group_by(column))).all()}


async def bills(session: AsyncSession) -> dict[int, Pair]:
    """Every bill that has its own tax invoice, with its documents. A bill from before the register is not here: its first
    invoice was never issued by this register."""
    own = select(D.id).where(D.sale_id == S.id, D.doc_type == INV, D.doc_no == S.bill_no).exists()
    done = await _sums(session, D.sale_id, (INV, CN, DN))
    out = {}
    for s in (await session.execute(select(S.id, S.bill_no, S.status, S.taxable_value, S.cgst, S.sgst, S.igst, S.bill_total)
                                    .where(own))).all():
        have, total = done.get(s.id, (Figures(), _ZERO))
        gone = s.status == CANCELLED
        out[s.id] = Pair(id=s.id, ref=s.bill_no, documents=have, documents_total=total,
                         source=Figures() if gone else Figures(taxable=s.taxable_value, cgst=s.cgst, sgst=s.sgst, igst=s.igst),
                         source_total=_ZERO if gone else s.bill_total)
    return out


async def silver_given(session: AsyncSession) -> dict[int, Pair]:
    done = await _sums(session, D.dealer_transaction_id, (MI, CN, DN))
    out = {}
    for t, g in (await session.execute(select(T, G).join(G, (G.transaction_id == T.id) & (G.version == T.version)).where(
            G.kind == GIVEN))).unique().all():
        have, total = done.pop(t.id, (Figures(), _ZERO))
        gone = t.status != ACTIVE
        out[t.id] = Pair(id=t.id, ref=t.txn_no, documents=have, documents_total=total,
                         source=Figures() if gone else Figures(**{k: getattr(g, k) for k in FIGURES}),
                         source_total=_ZERO if gone else g.taxable + g.gst)
    if done:                                   # an entry changed so that it gives no silver any more: nothing may be left
        for t in (await session.execute(select(T).where(T.id.in_(list(done))))).unique().scalars():
            out[t.id] = Pair(id=t.id, ref=t.txn_no, documents=done[t.id][0], documents_total=done[t.id][1], source=Figures(),
                             source_total=_ZERO)
    return out


# ------------------------------------------------------------------ a month against its filed returns
class Filed(BaseModel):
    """What was filed for a month so far, everywhere, against its documents."""
    gstr1: Figures | None = None               # the portal totals, less the amendments of other months in it
    gstr1a: Figures = Figures()
    later: Figures = Figures()                 # corrections of this month reported in later returns
    placed: Figures = Figures()                # corrections placed in a return that is not filed yet
    gstr3b: Figures | None = None
    portal_gstr1: Figures = Figures()

    @property
    def total(self) -> Figures | None:
        return None if self.gstr1 is None else self.gstr1.plus(self.gstr1a).plus(self.later)


async def filed(session: AsyncSession, period: str) -> Filed:
    out = Filed()
    for f in (await session.execute(select(GstPeriodFiling).join(GstPeriod, GstPeriod.id == GstPeriodFiling.period_id)
                                    .where(GstPeriod.period == period))).scalars():
        portal = Figures.of(f.portal_totals)
        if f.form == GSTR1:
            out.portal_gstr1 = out.gstr1 = portal
        elif f.form == GSTR1A:
            out.gstr1a = portal
        else:
            out.gstr3b = portal
    for c, d in await returns.corrections(session, (GstCorrection.period == period) | (GstCorrection.target_period == period)):
        diff = returns.change(c, d)
        if c.route == R_LATER and c.target_period == period and c.status == C_REPORTED and out.gstr1 is not None:
            out.gstr1 = out.gstr1.plus(diff, -1)
        if c.period == period:
            if c.status == C_OPEN:
                out.placed = out.placed.plus(diff)
            elif c.route == R_LATER:
                out.later = out.later.plus(diff)
    return out


# ------------------------------------------------------------------ the ten checks
def _state(problems: list[str]) -> str:
    return DIFFERS if problems else AGREES


async def checks(session: AsyncSession, m: Month) -> list[Check]:
    pairs, given = await bills(session), await silver_given(session)
    sales = {d.sale_id for d in m.documents if d.sale_id}
    outward = returns.total(m.outward)
    codes = Figures()
    for r in returns.hsn(m):
        codes = codes.plus(r)
    mine = [p for i, p in pairs.items() if i in sales]
    every = [*pairs.values(), *given.values()]
    off = [p.problem for p in every if p.off]
    f = await filed(session, m.period)
    out = [
        Check(no=1, title="Each bill", rule="Invoices + Debit Notes − Credit Notes = the bill today; zero if cancelled",
              left_label="Documents of these bills", left=sum((p.documents_total for p in mine), _ZERO),
              right_label="These bills today", right=sum((p.source_total for p in mine), _ZERO),
              problems=[p.problem for p in mine if p.off], state=_state([p for p in mine if p.off])),
        Check(no=2, title="This month as filed", rule="Documents of the month = GSTR-1 as filed + GSTR-1A + later corrections",
              left_label="Taxable value of the documents", left=outward.taxable, right_label="Taxable value as filed",
              right=None if f.total is None else f.total.taxable, state=WAITING if f.total is None else AGREES),
        Check(no=3, title="All months", rule="All documents to date = all bills and Metal Invoices to date",
              left_label="Taxable value of the documents", left=sum((p.documents.taxable for p in every), _ZERO),
              right_label="Bills and silver given", right=sum((p.source.taxable for p in every), _ZERO), problems=off,
              state=_state(off)),
        Check(no=4, title="HSN summary", rule="HSN summary = register, to the paisa", left_label="HSN summary: value and GST",
              left=codes.taxable + codes.tax, right_label="Register: value and GST", right=outward.taxable + outward.tax,
              state=AGREES if codes.agrees(outward) else DIFFERS,
              problems=[] if codes.agrees(outward) else ["The lines of the documents do not add up to their totals"]),
    ]
    if f.total is not None and not f.total.agrees(outward):
        d = outward.plus(f.total, -1)
        out[1].state = DIFFERS
        out[1].problems = [f"Documents less filed: value {d.taxable:,.2f}, CGST {d.cgst:,.2f}, SGST {d.sgst:,.2f}, IGST {d.igst:,.2f}"]
        if d.agrees(f.placed):
            out[1].problems.append("A correction for the whole difference is placed in a return that is not recorded yet")
    for no, title, rule, problems in (
            (5, "Numbers", "No gap and no repeat in any series", await _numbers(session, m.period)),
            (6, "GST on each document", "GST = value × rate, within rounding; lines add up to the total", _tax(m)),
            (7, "One month only", "No document is reported twice, and none is missing from its month", await _complete(session, m)),
            (8, "Silver given and received", "One dealer ledger line, one stock movement and, when given, one Metal Invoice",
             await _silver(session, m, given)),
            (9, "Purchases", "Purchase Register = posted purchases with their saved GST + silver received",
             await _purchases(session, m.period)),
            (10, "Purchase Vouchers", "Each voucher = the old silver on its bill", await _vouchers(session, m.period))):
        out.append(Check(no=no, title=title, rule=rule, state=_state(problems), problems=problems))
    return out


async def _numbers(session: AsyncSession, period: str) -> list[str]:
    """Each branch has its own series, so a series is known by the beginning of its numbers: CN2627, CN2627-02."""
    fy = fy_code(first_day(period))
    every: dict[tuple[str, str], set[int]] = defaultdict(set)
    for t, no in (await session.execute(select(D.doc_type, D.doc_no).where(D.fy == fy).distinct())).all():
        every[t, returns.series_of(no)].add(returns.number_of(no))
    last = await numbers.last_numbers(session, docs.NUMBERS.values(), fy)
    out = []
    for (t, prefix), have in every.items():
        # Invoices continue the bill numbers, which began before the register; the other series begin at 1.
        want = set(range(min(have) if t == INV else 1, max(max(have), last.get(prefix, 0)) + 1))
        if t == INV:                                # a bill without its invoice is listed as such, not as a gap
            have |= {returns.number_of(no) for no in (await session.execute(select(S.bill_no).where(
                S.bill_no.startswith(f"{prefix}-", autoescape=True)))).scalars() if returns.series_of(no) == prefix}
        if missing := sorted(want - have):
            shown = ", ".join(f"{prefix}-{n:05d}" for n in missing[:5])
            out.append(f"Missing number{'s' if len(missing) > 1 else ''}: {shown}"
                       + (f" and {len(missing) - 5} more" if len(missing) > 5 else ""))
    return out


def _tax(m: Month) -> list[str]:
    out = []
    for d in m.documents:
        if d.status == SUPERSEDED:
            continue
        lines = m.lines[d.id]
        if any(sum((getattr(ln, k) for ln in lines), _ZERO) != getattr(d, k) for k in FIGURES):
            out.append(f"{d.doc_no}: its lines do not add up to its total")
        tax = d.cgst + d.sgst + d.igst
        if d.total != d.taxable + (_ZERO if d.reverse_charge else tax) + d.round_off:
            out.append(f"{d.doc_no}: value, GST and round-off do not make its total")
        due = sum((ln.taxable * ln.tax_rate / 100 for ln in lines), _ZERO)
        if abs(tax - due) > Decimal("0.10") + Decimal("0.02") * len(lines):
            out.append(f"{d.doc_no}: GST {tax:,.2f} is not its value × rate ({money(due):,.2f})")
    return out


async def _complete(session: AsyncSession, m: Month) -> list[str]:
    out = [f"{d.doc_no} is dated {_day(d.document_date)}" for d in m.documents if f"{d.document_date:%Y-%m}" != m.period]
    missing = [missing_invoice(s) for s in await without_invoice(session, first_day(m.period), last_day(m.period)) if s.status != CANCELLED]
    out += [f"Bill {r.ref} has no tax invoice" for r in await with_notes(session, missing) if r.state == "open"]
    listed = dict((await session.execute(
        select(GstFilingDocument.document_id, func.count()).join(GstPeriodFiling, GstPeriodFiling.id == GstFilingDocument.filing_id)
        .join(GstPeriod, GstPeriod.id == GstPeriodFiling.period_id)
        .where(GstPeriod.period == m.period, GstPeriodFiling.form == GSTR1).group_by(GstFilingDocument.document_id))).all())
    if listed or await _has_filing(session, m.period, GSTR1):
        out += [f"{d.doc_no} is not in the list of the recorded GSTR-1" for d in m.documents if d.status == ISSUED and d.id not in listed]
    twice = (await session.execute(
        select(D.doc_no).join(GstFilingDocument, GstFilingDocument.document_id == D.id).where(
            D.reporting_period == m.period, GstFilingDocument.included.is_(True), GstFilingDocument.family == OUTWARD)
        .group_by(D.id, D.doc_no).having(func.count() > 1))).scalars().all()
    return out + [f"{no} is reported twice" for no in twice]


async def without_invoice(session: AsyncSession, since: dt.date, until: dt.date | None) -> list:
    """The bills dated from the register's first day on that have no invoice of their own: saved while it was switched off, or
    earlier on its first day. One that was already reported in the old system is not among them."""
    start = await options.register_start(session)
    if start is None:
        return []
    has = select(D.id).where(D.sale_id == S.id, D.doc_type == INV).exists()
    elsewhere = select(ImportRecord.id).where(ImportRecord.entity_type == "sale", ImportRecord.entity_id == S.id,
                                              ImportRecord.gst_status == REPORTED).exists()
    return list((await session.execute(
        select(S.id, S.bill_no, S.bill_date, S.status, S.party_name, S.taxable_value, S.cgst, S.sgst, S.igst, S.bill_total).where(
            S.is_deleted.is_(False), S.bill_date >= max(since, start), *([S.bill_date <= until] if until else []), ~has, ~elsewhere)
        .order_by(S.bill_date, S.id))).all())


def missing_invoice(s) -> ExceptionRow:
    """The open point of such a bill. Its invoice settles it, or a written explanation."""
    p, gone = f"{s.bill_date:%Y-%m}", s.status == CANCELLED
    return ExceptionRow(
        key=f"{p}:{NO_INVOICE}:sale:{s.id}", period=p, code=NO_INVOICE, type=INFORMATION if gone else TO_EXPLAIN,
        title="Cancelled bill without a GST invoice" if gone else "Bill without a GST invoice",
        text=f"{s.bill_no} of {_day(s.bill_date)}, {s.party_name}: " + (
            "cancelled before an invoice was made." if gone else "make its invoice (GST → Overview), or explain it."),
        ref=s.bill_no, entity_type="sale", entity_id=s.id, amount=_ZERO if gone else money(s.taxable_value), open_type="sale", open_id=s.id)


async def said_about(session: AsyncSession, wanted: set[tuple[str, int]]) -> dict[tuple[str, int], str]:
    """The last note on a bill without invoice, or on silver without its Metal Invoice."""
    N = GstExceptionNote
    return {(n.entity_type, n.entity_id): n.note for n in (await session.execute(select(N).where(
        N.code.in_((NO_INVOICE, "silver_without_invoice"))).order_by(N.id))).scalars() if (n.entity_type, n.entity_id) in wanted}


async def _has_filing(session: AsyncSession, period: str, form: str) -> bool:
    return (await session.execute(select(GstPeriodFiling.id).join(GstPeriod, GstPeriod.id == GstPeriodFiling.period_id).where(
        GstPeriod.period == period, GstPeriodFiling.form == form))).scalar_one_or_none() is not None


async def _silver(session: AsyncSession, m: Month, given: dict[int, Pair]) -> list[str]:
    rows = [*await registers.silver(session, m.period, GIVEN), *await registers.silver(session, m.period, RECEIVED)]
    if not rows:
        return []
    ids = [t.id for t, *_ in rows]
    entries: dict[int, list[Decimal]] = defaultdict(list)
    for i, v in (await session.execute(select(DealerLedgerEntry.source_id, DealerLedgerEntry.value).where(
            DealerLedgerEntry.source_type == "dealer_txn", DealerLedgerEntry.source_id.in_(ids),
            DealerLedgerEntry.operation == metal.OP_GST, DealerLedgerEntry.reverses_id.is_(None),
            ~select(R.id).where(R.reverses_id == DealerLedgerEntry.id).exists()))).all():
        entries[i].append(v)
    grams = {i: Decimal(str(v)).quantize(Decimal("0.001")) for i, v in (await session.execute(
        select(ShopMetalMovement.source_id, func.sum(ShopMetalMovement.pure_wt)).where(
            ShopMetalMovement.source_type == "dealer_transaction", ShopMetalMovement.source_id.in_(ids))
        .group_by(ShopMetalMovement.source_id))).all()}
    invoiced = set((await session.execute(select(D.dealer_transaction_id).where(
        D.dealer_transaction_id.in_(ids), D.doc_type == MI, D.status == ISSUED))).scalars())
    stocks = {s.branch_id: s for s in (await session.execute(select(ShopMetalStock))).scalars()}
    out = []
    for t, g, _ in rows:
        way = -1 if g.kind == GIVEN else 1
        if entries.get(t.id, []) != ([way * g.gst] if g.gst else []):
            out.append(f"{t.txn_no}: its GST of {g.gst:,.2f} is not one line of the dealer's account")
        stock = stocks.get(t.branch_id)
        if stock is not None and tracked(stock, t.created_at) and grams.get(t.id, _ZERO) != way * g.pure_wt:
            out.append(f"{t.txn_no}: {g.pure_wt} g is not one movement of the Shop Metal Stock")
        if g.kind == GIVEN and t.id not in invoiced:
            out.append(f"{t.txn_no}: silver given without its Metal Invoice")
        if g.kind == GIVEN and given[t.id].off:
            out.append(given[t.id].problem)
    return out


R = DealerLedgerEntry.__table__.alias("reversal").c


async def _purchases(session: AsyncSession, period: str) -> list[str]:
    rows = await registers.purchases(session, period)
    out = [f"{r.ref}: CGST, SGST and IGST do not add up to its GST of {r.tax:,.2f}" for r in rows
           if r.cgst is not None and abs(r.cgst + r.sgst + r.igst - r.tax) > PAISA]
    a, b = first_day(period), last_day(period)
    want = money((await session.execute(select(func.coalesce(func.sum(Purchase.tax_amount), 0)).where(
        Purchase.is_deleted.is_(False), Purchase.status == "posted", await registers.counted(session), Purchase.transaction_date.between(a, b)))).scalar_one())
    want += money((await session.execute(select(func.coalesce(func.sum(G.cgst + G.sgst + G.igst), 0)).join(
        T, (T.id == G.transaction_id) & (T.version == G.version)).where(
        T.status == ACTIVE, G.kind == RECEIVED, T.txn_date.between(a, b)))).scalar_one())
    if (have := sum((r.tax for r in rows), _ZERO)) != want:
        out.append(f"The register shows GST {have:,.2f}, the purchases and silver entries {want:,.2f}")
    return out


async def _vouchers(session: AsyncSession, period: str) -> list[str]:
    a, b = first_day(period), last_day(period)
    start = await options.register_start(session)
    if start is None:
        return []
    have = {i: money(v) for i, v in (await session.execute(select(D.sale_id, func.sum(D.total)).where(
        D.doc_type == PV, D.status == ISSUED).group_by(D.sale_id))).all()}
    invoiced = select(D.id).where(D.sale_id == S.id, D.doc_type == INV).exists()       # without one it is listed already
    return [f"Bill {no}: old silver {value:,.2f}, voucher {have.get(i, _ZERO):,.2f}" for i, no, value in (await session.execute(
        select(S.id, S.bill_no, S.exchange_value).where(
            invoiced, S.is_deleted.is_(False), S.status != CANCELLED, S.bill_date >= max(a, start), S.bill_date <= b))).all()
            if have.get(i, _ZERO) != value]


# ------------------------------------------------------------------ repair advances held
class Advance(BaseModel):
    order_id: int
    order_no: str
    amount: Decimal
    tax: Decimal | None                        # inside the amount, at the rate of repairs


async def repair_advances(session: AsyncSession, period: str) -> list[Advance]:
    """Repair advances received in the month, less refunds, whose repair was not billed when the month ended."""
    a, b = await registers.since(session, first_day(period)), last_day(period)
    P, E, O = ProductOrderPayment, ProductOrderEvent, ProductOrder
    billed = select(S.id).where(S.order_id == O.id, S.status != CANCELLED, S.bill_date <= b).exists()
    rows = (await session.execute(
        select(O.id, O.order_no, func.sum(case((P.kind == "advance", P.amount), else_=-P.amount)))
        .join(E, E.id == P.event_id).join(O, O.id == P.order_id)
        .where(O.order_type == "repair", E.event_date >= a, E.event_date <= b, ~billed).group_by(O.id, O.order_no)
        .order_by(O.id))).all()
    rate = await gst.rate_on(session, REPAIR_CODE, b)
    out = []
    for i, no, v in rows:
        if (amount := money(v)) > 0:
            out.append(Advance(order_id=i, order_no=no, amount=amount,
                               tax=None if rate is None else money(amount * Decimal(rate.rate) / (100 + Decimal(rate.rate)))))
    return out


async def silver_without_invoice(session: AsyncSession, period: str) -> list[tuple[DealerTransaction, Decimal]]:
    """Silver given to dealers in the month while "two sales" was off, with its pure grams."""
    a, b = await registers.since(session, first_day(period)), last_day(period)
    X = DealerTransactionExchange
    has = select(G.id).where(G.transaction_id == T.id, G.version == T.version).exists()
    # a subquery, not GROUP BY: the entity loads its related names too, and PostgreSQL would want each of them grouped
    grams = select(func.sum(X.pure_wt)).where(X.transaction_id == T.id, X.version == T.version, X.kind == METAL).scalar_subquery()
    return [(t, Decimal(str(w)).quantize(Decimal("0.001"))) for t, w in (await session.execute(
        select(T, grams).where(T.is_deleted.is_(False), T.status == ACTIVE, T.direction == PAY, T.txn_date >= a, T.txn_date <= b, ~has)
        .order_by(T.id))).unique().all() if w]


# ------------------------------------------------------------------ what is still open
async def exceptions(session: AsyncSession, m: Month, found: list[Check] | None = None) -> list[ExceptionRow]:
    found = found if found is not None else await checks(session, m)
    p = m.period
    start = await options.register_start(session)
    out: list[ExceptionRow] = []

    def add(code: str, kind: str, title: str, text: str, **kw) -> None:
        entity = (kw.get("entity_type", ""), kw.get("entity_id"))
        out.append(ExceptionRow(key=f"{p}:{code}:{entity[0]}:{entity[1] or ''}", period=p, code=code, type=kind, title=title,
                                text=text, **kw))

    def doc(d: GstDocument) -> dict:
        where = next((t, i) for t, i in (("sale", d.sale_id), ("dealer_transaction", d.dealer_transaction_id),
                                         ("purchase", d.purchase_id)) if i)
        return {"entity_type": "gst_document", "entity_id": d.id, "ref": d.doc_no, "open_type": where[0], "open_id": where[1],
                "amount": returns.sign(d) * d.taxable}

    # Blocking
    for c in found:
        if c.state == DIFFERS and not (c.no == 2 and len(c.problems) > 1):     # a placed correction already covers it
            add("check_failed", BLOCKING, f"Check {c.no} does not agree: {c.title}",
                "; ".join(c.problems[:3]) + (f"; and {len(c.problems) - 3} more" if len(c.problems) > 3 else ""),
                entity_type="check", entity_id=c.no)
    out += [missing_invoice(s) for s in await without_invoice(session, first_day(p), last_day(p))]
    issued = [d for d in m.documents if d.status == ISSUED]
    b2b = set((await session.execute(select(S.id).where(S.id.in_({d.sale_id for d in issued if d.sale_id}),
                                                        S.b2b.is_(True)))).scalars())
    for d in issued:
        if any(not ln.hsn_code for ln in m.lines[d.id]):
            add("missing_hsn", BLOCKING, "Document without an HSN code", f"{d.doc_no} has a line without a code.", **doc(d))
        if d.doc_type == INV and d.sale_id in b2b and not d.party_gstin:
            add("missing_gstin", BLOCKING, "Business invoice without a GSTIN", f"{d.doc_no}, {d.party_name}.", **doc(d))
    for c, d in await returns.corrections(session, GstCorrection.status == C_OPEN):
        late = (c.route == R_GSTR1A and c.period <= p) or (c.route == R_LATER and c.target_period < p)
        here = c.route == R_LATER and c.target_period == p
        kw = {"entity_type": "gst_correction", "entity_id": c.id, "ref": d.doc_no, "amount": returns.change(c, d).taxable}
        if late:
            add("correction_open", BLOCKING, "Correction not reported yet",
                f"{d.doc_no} of {c.period}: planned for {'GSTR-1A' if c.route == R_GSTR1A else 'GSTR-1'} of {c.target_period}.", **kw)
        elif here:
            add("correction_here", INFORMATION, "Correction to report in this month",
                f"{d.doc_no} of {c.period} is amended in this month's GSTR-1.", **kw)
    since = f"{start:%Y-%m}" if start else p
    for earlier in (await session.execute(select(GstPeriod.period).where(
            GstPeriod.period >= since, GstPeriod.period < p, GstPeriod.status.in_(FILED)).order_by(GstPeriod.period))).scalars():
        f, em = await filed(session, earlier), await returns.month(session, earlier)
        if f.total is not None and not f.total.plus(f.placed).agrees(returns.total(em.outward)):
            diff = returns.total(em.outward).plus(f.total, -1).taxable
            add("earlier_month_differs", BLOCKING, f"{earlier} was filed with other figures",
                "Enter a correction for the difference (Periods).", entity_type="gst_period", entity_id=int(earlier.replace("-", "")),
                ref=earlier, amount=diff)

    # Changed or special documents of the month
    consumers_revised = [d for d in issued if d.doc_type == INV and d.revision_no > 1 and not d.party_gstin]
    for d in issued:
        if d.doc_type == INV and d.revision_no > 1 and d.party_gstin:
            add("revised_business_invoice", INFORMATION, "Business invoice changed before its month ended",
                f"{d.doc_no}, revision {d.revision_no}, {d.party_name}.", **doc(d))
    if consumers_revised:
        add("revised_consumer_invoices", INFORMATION, "Consumer invoices changed before their month ended",
            f"{len(consumers_revised)} invoice(s): " + ", ".join(d.doc_no for d in consumers_revised[:10])
            + (" …" if len(consumers_revised) > 10 else ""),
            amount=sum((d.taxable for d in consumers_revised), _ZERO))
    gone = [d for d in m.documents if d.status == DOC_CANCELLED and d.doc_type == INV]
    back = {i for i, x in (await session.execute(select(SaleEvent.sale_id, SaleEvent.details).where(
        SaleEvent.kind == EV_CANCEL, SaleEvent.sale_id.in_({d.sale_id for d in gone})))).all() if (x or {}).get("items_returned")}
    for d in gone:
        if d.sale_id in back:
            add("cancelled_after_delivery", INFORMATION, "Bill cancelled after the goods were handed over",
                f"{d.doc_no}: the goods came back.", **doc(d))
    counter = [d for d in issued if d.doc_type == INV and d.supply_rule == COUNTER_OTHER_STATE and d.supply == "intra"]
    if counter:
        add("counter_sale_other_state", INFORMATION, "Counter sales to customers of other States",
            f"{len(counter)} invoice(s) with CGST + SGST: " + ", ".join(d.doc_no for d in counter[:10])
            + (" …" if len(counter) > 10 else ""), amount=sum((d.taxable for d in counter), _ZERO))
    for d in issued:
        if d.supply_reason:
            add("tax_type_chosen", INFORMATION, "Tax type chosen by hand", f"{d.doc_no}. Reason on the bill: {d.supply_reason}", **doc(d))
    for x in await repair_advances(session, p):
        add("repair_advance", INFORMATION, "Repair advance held at the end of the month",
            f"{x.order_no}: {x.amount:,.2f} received, not billed by the month end"
            + (f"; GST inside {x.tax:,.2f}." if x.tax is not None else "."), ref=x.order_no, entity_type="product_order",
            entity_id=x.order_id, amount=x.amount, open_type="product_order", open_id=x.order_id)
    missing = set((await session.execute(select(D.id).where(D.reporting_period == p, *document_views.missing_address()))).scalars())
    added = set((await session.execute(select(GstDocumentDetail.document_id).where(
        GstDocumentDetail.document_id.in_([d.id for d in issued])))).scalars())
    for d in issued:
        if d.id in missing:
            add("note_without_address", INFORMATION, "Credit note without the customer's address", f"{d.doc_no}, {d.party_name}.", **doc(d))
        elif d.id in added:
            add("address_added_later", INFORMATION, "Customer's address added after the note was issued",
                f"{d.doc_no}: the note itself is unchanged.", **doc(d))
        if d.supply_date and d.doc_type == INV:
            add("missed_sale", INFORMATION, "Missed sale of an earlier month", f"{d.doc_no}: sold on {_day(d.supply_date)}. Its interest is "
                "in GSTR-3B, table 5.1.", **doc(d))
        if d.doc_type in (CN, DN) and any(k.related_document_id is None for k in m.links.get(d.id, [])):
            add("historical_note", INFORMATION, "Note on a bill from before the register",
                f"{d.doc_no} for {', '.join(k.original_no for k in m.links[d.id])}.", **doc(d))
    A, begin = DealerTransactionAllocation, await registers.since(session, first_day(p))
    targets = (await session.execute(
        select(T, G, A.target, Purchase.transaction_date, Purchase.receipt_no)
        .join(G, (G.transaction_id == T.id) & (G.version == T.version))
        .join(A, (A.transaction_id == T.id) & (A.version == T.version))
        .outerjoin(Purchase, Purchase.id == A.purchase_id)
        .where(T.status == ACTIVE, T.txn_date >= begin, T.txn_date <= last_day(p)).order_by(T.id))).unique().all()
    seen = set()
    for t, g, target, day, no in targets:
        kw = {"entity_type": "dealer_transaction", "entity_id": t.id, "ref": t.txn_no, "amount": g.taxable,
              "open_type": "dealer_transaction", "open_id": t.id}
        if g.kind == GIVEN and (target == OPENING or (target == PURCHASE and start and day and day < start)) and (t.id, 11) not in seen:
            seen.add((t.id, 11))
            add("metal_invoice_older_purchase", INFORMATION, "Metal Invoice for silver of an older purchase",
                f"{t.txn_no} settles {no or 'the opening balance'}, from before the register.", **kw)
        if g.kind == RECEIVED and target == PURCHASE_RETURN and (t.id, 12) not in seen:
            seen.add((t.id, 12))
            add("silver_for_return", INFORMATION, "Silver received for goods we sent back", f"{t.txn_no}.", **kw)
    for t, grams in await silver_without_invoice(session, p):
        add("silver_without_invoice", TO_EXPLAIN, "Silver given to a dealer without a GST invoice", f"{t.txn_no}: {grams} g.", ref=t.txn_no, entity_type="dealer_transaction",
            entity_id=t.id, open_type="dealer_transaction", open_id=t.id)
    for r in returns.consumers(m):
        if any(getattr(r, k) < 0 for k in FIGURES):
            add("negative_consumer_total", TO_EXPLAIN, "Consumer total below zero",
                f"{r.place_of_supply or 'Unknown State'} at {r.rate.normalize():f}%.", amount=r.taxable,
                entity_type=f"table7:{r.supply}:{r.rate.normalize():f}"[:30], entity_id=int(r.place_of_supply[:2] or 0))
    if any(d.doc_type == SI for d in issued):
        add("self_invoices", TO_EXPLAIN, "Self-Invoices in the month", "Ask the accountant how they go into Table 13 before filing.",
            amount=sum((d.taxable for d in issued if d.doc_type == SI), _ZERO))
    f = await filed(session, p)
    if f.gstr3b is not None and not f.gstr3b.agrees(f.portal_gstr1.plus(f.gstr1a)):
        add("gstr3b_differs", TO_EXPLAIN, "GSTR-3B differs from GSTR-1",
            f"GSTR-3B sales GST {f.gstr3b.tax:,.2f}; GSTR-1 with GSTR-1A {f.portal_gstr1.plus(f.gstr1a).tax:,.2f}.",
            entity_type="gst_period", entity_id=int(p.replace("-", "")), amount=f.gstr3b.plus(f.portal_gstr1.plus(f.gstr1a), -1).tax)

    # Information
    for d in m.no_effect:
        add("note_no_effect", INFORMATION, "Credit note too late to lower the GST", f"{d.doc_no}, {d.party_name}.", **doc(d))
    for d in issued:
        if d.doc_type == CN and d.party_gstin and d.gst_effective:
            add("business_credit_note", INFORMATION, "The business buyer must reverse the credit", f"{d.doc_no}, {d.party_name}.",
                **doc(d))
    rows = await document_views.rows_out(session, [d for d in m.documents if d.party_gstin])
    for r in rows:
        if r.to_send:
            by_id = next(d for d in m.documents if d.id == r.id)
            add("not_sent", INFORMATION, "Changed business document not marked as sent", f"{r.doc_no}, {r.party_name}.", **doc(by_id))
    for c in (await session.execute(select(GstCorrection).where(GstCorrection.kind == TAX_TYPE, GstCorrection.target_period == p))
              ).scalars():
        add("tax_type_corrected", INFORMATION, "Tax type corrected by credit note and new invoice", c.reason,
            entity_type="gst_correction", entity_id=c.id, open_type="sale", open_id=c.sale_id)
    for g, no in (await session.execute(select(SchemeGiftIssue, S.bill_no).join(S, S.id == SchemeGiftIssue.sale_id).where(
            SchemeGiftIssue.status == GIFT_ISSUED, S.status == CANCELLED, SchemeGiftIssue.issue_date.between(
                begin, last_day(p))))).all():
        add("gift_on_cancelled_bill", INFORMATION, "Gift still with the customer of a cancelled bill", f"{g.item}, bill {no}.",
            ref=no, entity_type="gift", entity_id=g.id, open_type="sale", open_id=g.sale_id)
    for r, value, _ in await registers.waiting_returns(session, last_day(p), first_day(p)):
        add("waiting_dealer_note", INFORMATION, "Waiting for the dealer's credit note", f"{r.return_no} of {_day(r.return_date)}.",
            ref=r.return_no, entity_type="purchase_return", entity_id=r.id, amount=value, open_type="purchase_return", open_id=r.id)
    for r in await registers.purchases(session, p):
        kind = "purchase" if r.kind == "purchase" else "dealer_transaction"
        for w in r.warnings:
            add("purchase_" + ("gstin" if "GSTIN" in w else "number" if "number" in w else "split"), INFORMATION, w,
                f"{r.ref}, {r.dealer_name}.", ref=r.ref, entity_type=kind, entity_id=r.id, amount=r.tax, open_type=kind,
                open_id=r.id)
    out += await _self_invoices(session, m)
    out += await _carried(session, since, p)
    return await with_notes(session, out)


async def _self_invoices(session: AsyncSession, m: Month) -> list[ExceptionRow]:
    """A purchase changed after the month of its Self-Invoice: nobody has confirmed how that is corrected."""
    out = []
    issued = [d for d in m.documents if d.doc_type == SI and d.status == ISSUED and d.purchase_id is not None]
    purchases = {p.id: p for p in (await session.execute(select(Purchase).options(selectinload(Purchase.items)).where(
        Purchase.id.in_({d.purchase_id for d in issued})))).scalars()} if issued else {}
    for d in issued:
        p = purchases[d.purchase_id]
        if p.status != "posted" or not p.reverse_charge or sum((money(i.sub_total) for i in p.active_items), _ZERO) != d.taxable:
            out.append(ExceptionRow(key=f"{m.period}:self_invoice_differs:gst_document:{d.id}", period=m.period, code="self_invoice_differs",
                                    type=TO_EXPLAIN, title="Self-Invoice differs from its purchase",
                                    text=f"{d.doc_no}: the purchase {p.receipt_no} was changed or cancelled later.", ref=d.doc_no,
                                    entity_type="gst_document", entity_id=d.id, amount=d.taxable, open_type="purchase",
                                    open_id=p.id))
    return out


async def _carried(session: AsyncSession, since: str, period: str) -> list[ExceptionRow]:
    """Open points that earlier returns were filed with. They stay until a reason is written after the filing."""
    out: dict[str, ExceptionRow] = {}
    for f in (await session.execute(select(GstPeriodFiling).join(GstPeriod, GstPeriod.id == GstPeriodFiling.period_id).where(
            GstPeriod.period >= since, GstPeriod.period < period).order_by(GstPeriod.period, GstPeriodFiling.id))).scalars():
        for e in f.open_exceptions:
            row = ExceptionRow.model_validate(e)
            # What a GSTR-3B was filed with stays visible, but does not hold up the sales of later months.
            out[row.key] = row.model_copy(update={"type": INFORMATION if f.form == GSTR3B or row.code in ANSWERED else TO_EXPLAIN,
                                                  "carried": True, "state": "open", "note": ""})
    return list(out.values())


async def with_notes(session: AsyncSession, rows: list[ExceptionRow]) -> list[ExceptionRow]:
    """The last note on each point. A changed amount opens it again; a carried point that was settled is dropped. ``note_id`` of
    a carried point is the note it was filed with: that one is shown, but only a later one settles it."""
    N = GstExceptionNote
    notes = {}
    for n in (await session.execute(select(N).where(N.period.in_({r.period for r in rows})).order_by(N.id))).scalars():
        notes[n.period, n.code, n.entity_type, n.entity_id] = n
    out = []
    for r in rows:
        n = notes.get((r.period, r.code, r.entity_type, r.entity_id))
        if n is not None and (n.amount is None) == (r.amount is None) and (r.amount is None or money(n.amount) == money(r.amount)):
            if r.carried and n.id > (r.note_id or 0):
                continue
            # Until 2026-12-28 a note could also be the accountant's written position: who gave it stays readable.
            by = f" ({n.given_by}, {_day(n.given_on)}, {n.reference})" if n.state == POSITION else ""
            r = r.model_copy(update={"state": "open" if r.carried else EXPLAINED, "note": n.note + by, "note_id": n.id})
        out.append(r)
    order = {BLOCKING: 0, TO_EXPLAIN: 1, INFORMATION: 2}
    return sorted(out, key=lambda r: (order[r.type], r.carried, r.code, r.entity_id or 0))
