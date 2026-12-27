"""The complete GSTR-3B of a month (GST Phase 2, batch 4; section 10 of the design). Read-only: the ERP prepares it, the
accountant files it on the portal, and ``months.record_filing`` keeps what was filed.

Three figures stand side by side and are never mixed: what the ERP works out, what the portal shows, and what was filed. A
difference stays an open point until it is explained. A recorded return is shown as it was recorded, whatever changed since.
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.gst import credit_use, options, portal, reconcile, registers, returns
from app.modules.gst.credit_use import Use
from app.modules.gst.document_models import (
    GSTR1_FILED,
    GSTR3B_FILED,
    ISSUED,
    LATE_FEE_CAP,
    LATE_FEE_CAP_MEDIUM,
    LATE_FEE_CAP_NIL,
    LATE_FEE_CAP_SMALL,
    LATE_FEE_DAY,
    LATE_FEE_NIL_DAY,
    LATE_INTEREST,
    INV,
    SI,
    GstDocument,
    GstPeriod,
)
from app.modules.gst.portal_models import CASH, CLOSING, CREDIT, LEDGERS, OPENING, RECLAIM, REVERSE_CHARGE
from app.modules.gst.reconcile import BLOCKING, TO_EXPLAIN, ExceptionRow
from app.modules.gst.return_models import C_WITHDRAWN, GSTR3B, MISSED_SALE, GstCorrection, GstPeriodFiling
from app.modules.gst.returns import Figures, Gstr3b, Missing
from app.modules.itc import filing as credit_filing
from app.modules.itc import interest, table4, unpaid, views
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import HEADS, MOVE, WITHDRAWN, ItcDocument, ItcEntry
from app.modules.itc.table4 import A3, A5, B1, B2, D1, D2, WAITING, Amount
from app.modules.purchases.receipts import fy_code

_ZERO = Decimal("0")
# Section 50(1): the yearly rate on tax paid late, confirmed by the accountant on 2026-12-27 for a missed sale. The rate in
# Settings, when there is one, comes first.
YEARLY_RATE = Decimal("18")
_CAPS = {"small": LATE_FEE_CAP_SMALL, "medium": LATE_FEE_CAP_MEDIUM, "large": LATE_FEE_CAP}
READY, NOT_READY, FILED = "ready", "provisional", "filed"
HEADINGS = {READY: "Ready to file: every figure agrees or is explained", FILED: "As recorded when it was filed on the portal",
            NOT_READY: "Provisional: not ready to file"}
LEDGER_NAMES = {CREDIT: "Credit ledger", CASH: "Cash ledger (tax)", RECLAIM: "Reversal and reclaim statement",
                REVERSE_CHARGE: "Reverse charge statement"}
TITLES = {"3.1a": "3.1(a) Sales", "3.1d": "3.1(d) Reverse charge", A3: "4(A)(3) Reverse charge credit", A5: "4(A)(5) All other credit",
          B1: "4(B)(1) Never claimable", B2: "4(B)(2) Given back for now", WAITING: "Table awaiting confirmation", "4C": "4(C) Net credit",
          D1: "4(D)(1) Claimed again", D2: "4(D)(2) Not available", "5.1i": "5.1 Interest", "5.1f": "5.1 Late fee"}


class Filed3b(BaseModel):
    """What was really submitted on the portal, typed by the Admin."""
    outward: Figures
    reverse: Figures = Figures()
    a3: Amount = Amount()
    a5: Amount = Amount()
    b1: Amount = Amount()
    b2: Amount = Amount()
    d1: Amount = Amount()
    d2: Amount = Amount()
    interest: Amount = Amount()
    late_fee: Amount = Amount()
    use: Use = Use()

    @property
    def net(self) -> Tax:
        return self.a3.tax.plus(self.a5.tax).minus(self.b1.tax).minus(self.b2.tax)


class Line3b(BaseModel):
    table: str
    title: str
    calculated: Figures
    portal: Figures | None = None
    filed: Figures | None = None


class Ledger(BaseModel):
    ledger: str
    name: str
    typed_opening: portal.BalanceOut | None = None
    typed_closing: portal.BalanceOut | None = None
    previous: Amount | None = None             # the closing balance of the month before
    previous_filed: bool = False               # that month's return is recorded
    opening: Amount = Amount()                 # the one used here
    known: bool = False                        # it was typed or follows from the month before
    closing: Amount = Amount()


class MissedInterest(BaseModel):
    """The interest of one sale that was missed in its own month: on its whole GST, however it is paid."""
    document_id: int
    sale_id: int
    doc_no: str
    sold_on: dt.date
    period: str                                # the month it belonged to
    due_on: dt.date                            # the last day to pay that month's GST
    paid_on: dt.date                           # the day the tax was paid; the filing day until that is entered
    days: int
    rate: Decimal
    tax: Amount
    interest: Amount


class LateFee(BaseModel):
    """How the late fee was worked out. The highest fee depends on the tax of the return and on the turnover of the year before."""
    days: int
    tax: Decimal                               # tax to pay before any credit is used; nil only when this is zero
    nil: bool
    turnover_year: str                         # the financial year before the one of the return: "2025-26"
    band: str = ""                             # its turnover group; empty = nobody entered it, or a nil return
    per_day: Decimal | None = None
    before_limit: Decimal | None = None
    limit: Decimal | None = None               # the highest fee used
    limit_name: str = ""
    fee: Decimal = _ZERO
    missing: list[str] = []                    # what Settings does not say yet


class Return3b(Gstr3b):
    """Everything has a default: a return recorded before Phase 2 has only the sales part."""
    state: str = NOT_READY
    complete: bool = False
    lines: list[Line3b] = []
    credit: table4.Credit | None = None
    ledgers: list[Ledger] = []
    due: Amount = Amount()                     # tax that credit may pay
    added: Amount = Amount()                   # of it: net credit below the opening balance
    available: Amount = Amount()
    use: Use = Use()
    cash: Amount = Amount()                    # tax on sales left for cash
    cash_reverse: Amount = Amount()            # reverse charge, always in cash
    interest_late: Amount = Amount()
    interest_reversals: Amount = Amount()
    interest_known: bool = True
    interest_missed: Amount = Amount()
    missed_sales: list[MissedInterest] = []
    late_fee: Amount = Amount()
    late_fee_known: bool = True
    late_fee_work: LateFee | None = None       # only of a late return
    tax_paid_on: dt.date | None = None         # entered with the filing when the return holds a missed sale
    days_late: int = 0
    paid: Amount = Amount()                    # challans of this month
    paid_interest: Decimal = _ZERO
    paid_late_fee: Decimal = _ZERO
    to_pay: Amount = Amount()                  # tax still missing in the cash ledger
    total_cash: Decimal = _ZERO                # tax, interest and late fee
    points: list[ExceptionRow] = []
    filed: Filed3b | None = None
    arn: str = ""
    filed_on: dt.date | None = None

    def line(self, table: str) -> Line3b:
        return next(x for x in self.lines if x.table == table)


def is_open(p: ExceptionRow) -> bool:
    """A point that keeps the return from being ready."""
    return p.type == BLOCKING or p.type == TO_EXPLAIN and p.state == "open"


# ------------------------------------------------------------------ one month after the other
@dataclass
class Before:
    """What a month hands to the next one."""
    held: dict[str, Amount] = field(default_factory=dict)
    closing: dict[str, Amount] = field(default_factory=dict)
    filed: bool = False


@dataclass
class _Core:
    month: returns.Month
    paper: Gstr3b
    credit: table4.Credit
    ledgers: dict[str, Ledger]
    due: Tax
    added: Tax
    available: Tax
    use: Use
    paid: tuple[Tax, Decimal, Decimal]

    @property
    def cash(self) -> Tax:
        return credit_use.cash(self.use, self.due)

    @property
    def short(self) -> Tax:
        """Tax that the cash ledger does not cover yet."""
        return self.cash.plus(self.credit.liability).minus(self.ledgers[CASH].opening.tax).minus(self.paid[0]).above_zero()

    def after(self) -> Before:
        return Before(self.credit.held, {k: x.closing for k, x in self.ledgers.items()})


def _amount(t: Tax) -> Amount:
    return Amount(**{k: money(v) for k, v in t.heads().items()})


def _figures(t: Tax, taxable: Decimal = _ZERO) -> Figures:
    return Figures(taxable=money(taxable), **{k: money(v) for k, v in t.heads().items()})


def _closings(opening: dict[str, Tax], *, net: Tax, added: Tax, used: Tax, b2: Tax, d1: Tax, liability: Tax, a3: Tax, cash_used: Tax,
              paid: Tax) -> dict[str, Amount]:
    return {CREDIT: _amount(opening[CREDIT].plus(net).plus(added).minus(used)),
            CASH: _amount(opening[CASH].plus(paid).minus(cash_used).above_zero()),
            RECLAIM: _amount(opening[RECLAIM].plus(b2).minus(d1)),
            REVERSE_CHARGE: _amount(opening[REVERSE_CHARGE].plus(liability).minus(a3))}


async def _core(session: AsyncSession, period: str, before: Before) -> _Core:
    m = await returns.month(session, period)
    paper = returns.gstr3b(m, await returns.gstr1(session, m))
    credit = await table4.month(session, period, before.held)
    typed = await portal.balances(session, [period])
    ledgers = {}
    for k in LEDGERS:
        mine, last = typed.get((period, k, OPENING)), before.closing.get(k)
        opening = mine.tax if mine else last.tax if last else NONE
        ledgers[k] = Ledger(ledger=k, name=LEDGER_NAMES[k], typed_opening=mine, typed_closing=typed.get((period, k, CLOSING)), previous=last,
                            previous_filed=before.filed, opening=_amount(opening), known=mine is not None or last is not None)
    have, added = credit_use.available(ledgers[CREDIT].opening.tax, credit.net)
    due = Tax.of(paper.outward).above_zero().plus(added)
    out = _Core(m, paper, credit, ledgers, due, added, have, credit_use.propose(have, due),
                (await portal.paid(session, [period])).get(period, (NONE, _ZERO, _ZERO)))
    for k, v in _closings({k: x.opening.tax for k, x in ledgers.items()}, net=credit.net, added=added, used=out.use.used, b2=credit.of(B2),
                          d1=credit.of(D1), liability=credit.liability, a3=credit.of(A3), cash_used=out.cash.plus(credit.liability),
                          paid=out.paid[0]).items():
        ledgers[k].closing = v
    return out


async def recorded(session: AsyncSession, *where) -> dict[str, GstPeriodFiling]:
    return {p: f for f, p in (await session.execute(select(GstPeriodFiling, GstPeriod.period).join(
        GstPeriod, GstPeriod.id == GstPeriodFiling.period_id).where(GstPeriodFiling.form == GSTR3B, *where))).all()}


async def before(session: AsyncSession, period: str) -> Before:
    """The state at the end of the month before: from its recorded return, else worked out month by month since the last one."""
    earlier = [p for p in await options.register_months(session) if p < period]
    done = await recorded(session, GstPeriod.period.in_(earlier)) if earlier else {}
    state, todo = Before(), []
    for p in reversed(earlier):
        figures = done[p].figures if p in done else {}
        if "closing" in figures:
            state = Before({k: Amount(**v) for k, v in figures["held"].items()}, {k: Amount(**v) for k, v in figures["closing"].items()}, True)
            break
        todo.append(p)
    for p in reversed(todo):
        state = (await _core(session, p, state)).after()
    return state


# ------------------------------------------------------------------ interest and late fee
def split(amount: Decimal, by: Tax) -> Tax:
    """An interest amount over the taxes it belongs to; a paisa left over goes to the last of them."""
    shares = by.share(amount, by.total)
    last = [k for k in HEADS if getattr(by, k)][-1:]
    return shares._replace(**{last[0]: getattr(shares, last[0]) + amount - shares.total}) if last else NONE


def late_interest(cash: Tax, lowest: Tax, days: int, rate: Decimal) -> Tax:
    """(tax paid in cash - the lowest cash balance since the due date) x days / 365 x rate, for each tax."""
    return Tax(*(money(a * days * rate / 36500) for a in cash.minus(lowest).above_zero()))


def missed_interest(tax: Tax, period: str, paid_on: dt.date, rate: Decimal) -> tuple[dt.date, int, Tax]:
    """(due day, days, interest): the whole tax x rate x days / 365, from the day after the due day to the day of payment. The
    amount is rounded once, then divided over the taxes."""
    due_on = interest.due_date(period)
    days = max((paid_on - due_on).days, 0)
    return due_on, days, split(money(tax.total * rate * days / 36500), tax)


async def _missed(session: AsyncSession, m: returns.Month, paid_on: dt.date, rate: Decimal) -> list[MissedInterest]:
    """The sales entered in this month as missed. An invoice of such a sale corrected in a later month is not one again."""
    sales = set((await session.execute(select(GstCorrection.sale_id).where(
        GstCorrection.kind == MISSED_SALE, GstCorrection.target_period == m.period, GstCorrection.status != C_WITHDRAWN))).scalars())
    out = []
    for d in m.outward:
        if d.doc_type != INV or d.sale_id not in sales or d.supply_date is None or not Tax.of(d).total:
            continue
        period = f"{d.supply_date:%Y-%m}"
        due_on, days, amount = missed_interest(Tax.of(d), period, paid_on, rate)
        out.append(MissedInterest(document_id=d.id, sale_id=d.sale_id, doc_no=d.doc_no, sold_on=d.supply_date, period=period, due_on=due_on,
                                  paid_on=paid_on, days=days, rate=rate, tax=_amount(Tax.of(d)), interest=_amount(amount)))
    return out


async def _reversals(session: AsyncSession, period: str, filed_on: dt.date | None) -> tuple[Tax, list[tuple[ItcEntry, ItcDocument, bool]]]:
    """(the interest of this month's reversals, every reversal that may carry some with whether its interest is known)"""
    rows = [tuple(r) for r in (await session.execute(select(ItcEntry, ItcDocument).join(ItcDocument, ItcDocument.id == ItcEntry.document_id)
                                                     .where(ItcEntry.period == period, ItcEntry.kind == MOVE, ItcEntry.status != WITHDRAWN)
                                                     .order_by(ItcEntry.id))).all()]
    rows = [(e, d) for e, d in rows if interest.needs_interest(e) or interest.may_owe(e)]
    worked = await interest.of_entries(session, [e.id for e, _ in rows if e.interest is None], {period: filed_on} if filed_on else None
                                       ) if rows else {}
    total, out = NONE, []
    for e, d in rows:
        amount = e.interest
        if amount is None and interest.needs_interest(e) and worked[e.id].chosen is not None:
            amount = worked[e.id].chosen.interest
        out.append((e, d, amount is not None))
        total = total.plus(split(amount, Tax.of(e))) if amount else total
    return total, out


async def _decimal(session: AsyncSession, key: str, day: dt.date) -> Decimal | None:
    v = await options.value_on(session, key, day)
    return None if v in (None, options.OFF) else Decimal(v)


async def late_fee(session: AsyncSession, period: str, days: int, tax: Decimal, day: dt.date) -> LateFee:
    """Days x the fee for a day, up to the highest fee. A return is nil only when it has no tax to pay before credit: one that
    credit pays in full is not. ``late_fee_cap`` alone keeps limiting the fee as it always did, but without the turnover group
    the highest fee counts as not known."""
    first = returns.first_day(period)
    before = first.replace(year=first.year - 1)
    year = fy_code(before)
    out = LateFee(days=days, tax=tax, nil=not tax, turnover_year=f"20{year[:2]}-{year[2:]}",
                  per_day=await _decimal(session, LATE_FEE_NIL_DAY if not tax else LATE_FEE_DAY, day))
    if out.per_day is None:
        out.missing.append("the fee for each day" + (" of a nil return" if out.nil else ""))
    if out.nil:
        key, name = LATE_FEE_CAP_NIL, "a return without tax to pay"
    else:
        out.band = await options.turnover_band(session, year, day) or ""
        key, name = _CAPS.get(out.band), f"turnover {options.BANDS[out.band]}" if out.band else ""
        if key is None:
            out.missing.append(f"the turnover group of {out.turnover_year}")
    if key is not None:
        out.limit, out.limit_name = await _decimal(session, key, day), name
        if out.limit is None:
            out.missing.append(f"the highest fee for {name}")
    if out.limit is None:
        out.limit = await _decimal(session, LATE_FEE_CAP, day)
        out.limit_name = "general highest fee" if out.limit is not None else ""
    if out.per_day is not None:
        out.before_limit = out.per_day * days
        out.fee = out.before_limit if out.limit is None else min(out.before_limit, out.limit)
    return out


# ------------------------------------------------------------------ the return
async def work(session: AsyncSession, period: str, filed_on: dt.date | None = None, tax_paid_on: dt.date | None = None) -> Return3b:
    """``filed_on``: the day it is or will be filed; today when the due date has passed. ``tax_paid_on``: the day the tax was
    really paid, which ends the interest of a missed sale; the filing day until it is entered."""
    done = (await recorded(session, GstPeriod.period == period)).get(period)
    if done is not None:
        return _recorded(done)
    c = await _core(session, period, await before(session, period))
    due_day, today = interest.due_date(period), business_today()
    day = filed_on or max(due_day, today)
    late = max((day - due_day).days, 0)
    if tax_paid_on is not None and not returns.first_day(period) <= tax_paid_on <= day:
        raise ValidationError("The tax is paid in the month of the return or later, and not after the day of filing.",
                              details={"field_errors": {"tax_paid_on": "Not before the month of the return, and not after the day of filing."}})
    credit, needed = c.credit, c.cash.plus(c.credit.liability)
    back, owing = await _reversals(session, period, filed_on)

    rate = await _decimal(session, LATE_INTEREST, day)
    cash = c.ledgers[CASH]
    lowest = cash.typed_opening.tax if cash.typed_opening else NONE
    if cash.typed_closing is not None:
        lowest = lowest.lower(cash.typed_closing.tax)
    missed = await _missed(session, c.month, tax_paid_on or day, rate or YEARLY_RATE)
    on_missed, theirs = NONE, NONE
    for x in missed:
        on_missed, theirs = on_missed.plus(x.interest.tax), theirs.plus(x.tax.tax)
    # A missed sale already carries interest on its whole GST for all of these days: it is not charged a second time here.
    on_late = late_interest(needed.minus(theirs).above_zero(), lowest, late, rate) if late and rate else NONE
    worked = await late_fee(session, period, late, c.due.total + credit.liability.total, day) if late else None
    on_fee = Tax(money(worked.fee / 2), money(worked.fee / 2)) if worked else NONE

    f = await reconcile.filed(session, period)
    gstr1 = f.portal_gstr1.plus(f.gstr1a) if f.gstr1 is not None else None
    shown = {k: _figures(v.tax) for k, v in credit.portal.items()} if credit.uploaded else {}
    figures = {"3.1a": (c.paper.outward, gstr1),
               "3.1d": (_figures(credit.liability, sum((x.taxable for x in credit.liabilities), _ZERO)), None),
               **{t: (_figures(credit.of(t)), shown.get(t)) for t in (A3, A5, B1, B2, WAITING)}, "4C": (_figures(credit.net), None),
               **{t: (_figures(credit.of(t)), shown.get(t)) for t in (D1, D2)},
               "5.1i": (_figures(on_late.plus(back).plus(on_missed)), None), "5.1f": (_figures(on_fee), None)}
    out = Return3b(
        **{**c.paper.model_dump(), "missing": await _missing(session, c.month), "inward_reverse": figures["3.1d"][0]}, complete=True,
        lines=[Line3b(table=t, title=TITLES[t], calculated=a, portal=b) for t, (a, b) in figures.items() if t != WAITING or not a.zero],
        credit=credit, ledgers=list(c.ledgers.values()), due=_amount(c.due), added=_amount(c.added), available=_amount(c.available), use=c.use,
        cash=_amount(c.cash), cash_reverse=_amount(credit.liability), interest_late=_amount(on_late), interest_reversals=_amount(back),
        interest_missed=_amount(on_missed), missed_sales=missed,
        interest_known=(not late or rate is not None or not needed.total) and all(known for *_, known in owing), late_fee=_amount(on_fee),
        late_fee_known=worked is None or not worked.missing, late_fee_work=worked, days_late=late,
        tax_paid_on=tax_paid_on if missed else None, paid=_amount(c.paid[0]), paid_interest=c.paid[1],
        paid_late_fee=c.paid[2], to_pay=_amount(c.short), total_cash=needed.total + on_late.total + back.total + on_missed.total + on_fee.total)
    out.points = await _points(session, out, c, owing, filed_on)
    out.state = NOT_READY if any(is_open(p) for p in out.points) else READY
    out.heading = HEADINGS[out.state]
    return out


def _recorded(f: GstPeriodFiling) -> Return3b:
    out = Return3b.model_validate(f.figures)
    out.state, out.heading, out.arn, out.filed_on = FILED, HEADINGS[FILED], f.arn, f.filed_on
    return out


async def _missing(session: AsyncSession, m: returns.Month) -> list[Missing]:
    """What this return leaves out, and why somebody should look at it."""
    advances = await reconcile.repair_advances(session, m.period)
    waiting = await registers.waiting_returns(session, min(returns.last_day(m.period), business_today()))
    silver = await reconcile.silver_without_invoice(session, m.period)
    return [
        Missing(code="dealer_notes", text="Purchase returns waiting for the dealer's credit note", count=len(waiting),
                value=sum((v for _, v, _ in waiting if v is not None), _ZERO) if waiting else None,
                tax=sum((t for *_, t in waiting if t is not None), _ZERO) if waiting else None),
        Missing(code="repair_advances", text="Repair advances held over the month end, with the GST inside", count=len(advances),
                value=sum((a.amount for a in advances), _ZERO) if advances else None,
                tax=sum((a.tax for a in advances), _ZERO) if advances else None),
        Missing(code="silver_without_invoice", text="Silver given to dealers without a Metal Invoice", count=len(silver))]


# ------------------------------------------------------------------ what is still open
async def _points(session: AsyncSession, r: Return3b, c: _Core, owing, filed_on: dt.date | None) -> list[ExceptionRow]:
    p, credit, out = r.period, c.credit, []

    def add(code: str, kind: str, title: str, text: str, **kw) -> None:
        out.append(ExceptionRow(key=f"{p}:r3_{code}:{kw.get('entity_type', '')}:{kw.get('entity_id') or ''}", period=p, code=f"r3_{code}",
                                type=kind, title=title, text=text, **kw))

    def record(x) -> dict:
        return {"entity_type": "itc_document", "entity_id": x.document_id, "ref": x.ref, "open_type": "itc_document", "open_id": x.document_id}

    # 1 the month and its GSTR-1
    status = (await session.execute(select(GstPeriod.status).where(GstPeriod.period == p))).scalar_one_or_none()
    if status not in (GSTR1_FILED, GSTR3B_FILED):
        add("gstr1", BLOCKING, "GSTR-1 is not recorded yet", "Review the month and record its GSTR-1 first.")
    # 2 GSTR-2B, line by line
    if not credit.uploaded:
        add("gstr2b", BLOCKING, "GSTR-2B is not uploaded", "Upload the GSTR-2B file of this month (Reconciliation → GSTR-2B).")
    for b in credit.bridge:
        if b.open:
            add("line", BLOCKING, "GSTR-2B line to decide", f"{b.supplier_name} {b.doc_no}: {b.text}.", ref=b.doc_no, amount=b.tax.total,
                entity_type="gstr2b_document", entity_id=b.line_id, open_type="gstr2b", open_id=b.line_id)
    # 3 decisions on our own records
    for x in await views.register(session, views.Filter()):
        if x.state == views.NEEDS or x.state == views.READY and x.claim_month and x.claim_month <= p:
            add("decide", BLOCKING, "Input credit to decide", f"{x.ref}, {x.supplier_name}: "
                + (x.waiting_for + "." if x.waiting_for else f"{x.ready:,.2f} can be confirmed."), ref=x.ref, amount=x.ready or x.pending,
                entity_type="itc_document", entity_id=x.id, open_type="itc_document", open_id=x.id)
    for q in await credit_filing.problems(session, p, filed_on):
        add(q.code, BLOCKING, {"undecided_180": "180 days: credit to give back", "interest": "Interest on credit given back",
                               "note_table": "Table awaiting confirmation"}[q.code], q.text, ref=q.ref, entity_type="itc_document",
            entity_id=q.document_id, open_type="itc_document", open_id=q.document_id)
    for x in await unpaid.cases(session, until=returns.last_day(p)):
        if x.proposal is not None and x.proposal.kind == unpaid.CLAIM_AGAIN and x.proposal.period <= p:
            add("reclaim", BLOCKING, "Paid: credit to claim again", f"{x.doc.source_ref}, {x.doc.supplier_name}: "
                f"{x.proposal.change.total:,.2f}.", ref=x.doc.source_ref, amount=x.proposal.change.total, entity_type="itc_document",
                entity_id=x.doc.id, open_type="itc_document", open_id=x.doc.id)
    for e, d, known in owing:
        if not known and not interest.needs_interest(e):
            add("interest_other", TO_EXPLAIN, "Interest on credit given back", f"{d.source_ref}: {Tax.of(e).total:,.2f} is given back. Review "
                "its interest, or note why there is none.", ref=d.source_ref, amount=Tax.of(e).total, entity_type="itc_entry", entity_id=e.id,
                open_type="itc_document", open_id=d.id)
    # 4 reverse charge documents
    for x in await _without_self_invoice(session, credit.liabilities):
        add("self_invoice", BLOCKING, "Self-Invoice missing", f"{x.ref}, {x.supplier_name}: reverse charge from a supplier without GST.",
            amount=x.tax.total, **record(x))
    # 5 opening balances
    moves = {CREDIT: True, CASH: True, RECLAIM: bool(credit.of(B2).total or credit.of(D1).total),
             REVERSE_CHARGE: bool(credit.liability.total or credit.of(A3).total)}
    for x in r.ledgers:
        n = LEDGERS.index(x.ledger) + 1
        if not x.known and moves[x.ledger]:
            add("opening_missing", TO_EXPLAIN, "Opening balance not entered", f"{x.name}: enter the balance the portal shows.",
                entity_type="ledger", entity_id=n)
        elif x.typed_opening is not None and x.previous is not None and x.typed_opening.tax != x.previous.tax:
            gap = x.typed_opening.tax.minus(x.previous.tax)
            add("opening_differs", TO_EXPLAIN, "Opening balance differs", f"{x.name}: the portal shows {x.typed_opening.tax.total:,.2f}, the "
                f"month before ended with {x.previous.tax.total:,.2f}.", entity_type="ledger", entity_id=n, amount=gap.total)
    # 6 calculated against the portal
    sales = r.line("3.1a")
    if sales.portal is not None and not sales.portal.agrees(sales.calculated):
        add("sales", TO_EXPLAIN, "Sales differ from GSTR-1", f"Calculated GST {sales.calculated.tax:,.2f}, filed in GSTR-1 "
            f"{sales.portal.tax:,.2f}.", amount=sales.calculated.plus(sales.portal, -1).tax)
    if credit.uploaded:
        rest = credit.of(A5).minus(credit.portal[A5].tax)
        for b in credit.bridge:
            rest = rest.minus(b.tax)
        if any(rest):
            add("credit", TO_EXPLAIN, "4(A)(5) differs from GSTR-2B", f"{rest.total:,.2f} is not explained by any record.", amount=rest.total)
    for name, taken, left in ((RECLAIM, credit.of(D1), c.ledgers[RECLAIM].opening.tax.plus(credit.of(B2))),
                              (REVERSE_CHARGE, credit.of(A3), c.ledgers[REVERSE_CHARGE].opening.tax.plus(credit.liability))):
        if c.ledgers[name].known and not taken.within(left):
            add("statement", BLOCKING, "More than the portal allows", f"{LEDGER_NAMES[name]}: {taken.total:,.2f} is claimed, at most "
                f"{left.total:,.2f} is possible.", entity_type="ledger", entity_id=LEDGERS.index(name) + 1, amount=taken.total)
    if not Tax.of(c.paper.outward).above_zero() == Tax.of(c.paper.outward):
        add("negative_sales", TO_EXPLAIN, "Sales GST below zero", "Credit notes are higher than the sales. The portal carries it forward.",
            amount=c.paper.outward.tax)
    # 7 money and lateness
    if c.short.total:
        add("cash", BLOCKING, "Cash ledger too low", f"{c.short.total:,.2f} of tax is not covered by the cash balance and the payments "
            "entered for this month.", amount=c.short.total)
    if r.days_late and not (r.late_fee_known and (r.interest_known or any(not k for *_, k in owing))):
        lacks = list(r.late_fee_work.missing) if r.late_fee_work else []
        if not r.interest_known and all(k for *_, k in owing):
            lacks.append("the interest rate")
        add("late", TO_EXPLAIN, "Filed late", f"{r.days_late} day(s) after the due date. Not entered yet: {', '.join(lacks)}. Enter it in "
            "Settings → GST → Options, or note the portal's figures.", amount=Decimal(r.days_late))
    return await reconcile.with_notes(session, out)


async def _without_self_invoice(session: AsyncSession, found: list[table4.Liability]) -> list[table4.Liability]:
    if not found:
        return []
    D, G = ItcDocument, GstDocument
    docs = {d.id: d for d in (await session.execute(select(D).where(D.id.in_([x.document_id for x in found]), D.supplier_gstin == "")
                                                    )).scalars()}
    have = (await session.execute(select(G.supplier_bill_id, G.purchase_id).where(G.doc_type == SI, G.status == ISSUED, (
        G.supplier_bill_id.in_([d.supplier_bill_id for d in docs.values() if d.supplier_bill_id])
        | G.purchase_id.in_([d.purchase_id for d in docs.values() if d.purchase_id]))))).all()
    bills, purchases = {b for b, _ in have}, {q for _, q in have}
    return [x for x in found if (d := docs.get(x.document_id)) is not None
            and not (d.supplier_bill_id in bills if d.supplier_bill_id else d.purchase_id in purchases)]


# ------------------------------------------------------------------ what was filed
def with_filed(r: Return3b, f: Filed3b) -> list[str]:
    """Put the filed figures beside the others. Returns what differs from the calculation."""
    given = {"3.1a": f.outward, "3.1d": f.reverse, A3: _figures(f.a3.tax), A5: _figures(f.a5.tax), B1: _figures(f.b1.tax),
             B2: _figures(f.b2.tax), "4C": _figures(f.net), D1: _figures(f.d1.tax), D2: _figures(f.d2.tax),
             "5.1i": _figures(f.interest.tax), "5.1f": _figures(f.late_fee.tax)}
    r.filed, out = f, []
    for x in r.lines:
        x.filed = given.get(x.table)
        if x.filed is not None and not x.filed.agrees(x.calculated):
            out.append(f"{x.title}: calculated {x.calculated.tax:,.2f}, filed {x.filed.tax:,.2f}")
    if f.use != r.use:
        out.append("Credit use")
    return out


def use_problems(r: Return3b, f: Filed3b) -> list[str]:
    """Why this use of credit cannot have been filed. Only when the opening credit is known."""
    credit = next(x for x in r.ledgers if x.ledger == CREDIT)
    have, added = credit_use.available(credit.opening.tax, f.net)
    due = Tax.of(f.outward).above_zero().plus(added)
    if not credit.known:
        have = have.higher(f.use.used)
    return credit_use.problems(f.use, have, due)


def cash_tax(r: Return3b) -> Tax:
    """The tax paid in cash: as filed, else as worked out."""
    f = r.filed
    if f is None:
        return r.cash.tax.plus(r.cash_reverse.tax)
    _, added = credit_use.available(next((x.opening.tax for x in r.ledgers if x.ledger == CREDIT), NONE), f.net)
    return credit_use.cash(f.use, Tax.of(f.outward).above_zero().plus(added)).plus(Tax.of(f.reverse))


def closings(r: Return3b, f: Filed3b) -> dict[str, Amount]:
    """The balances after what was filed: the next month starts with them."""
    opening = {x.ledger: x.opening.tax for x in r.ledgers}
    _, added = credit_use.available(opening[CREDIT], f.net)
    cash = cash_tax(r)
    out = _closings(opening, net=f.net, added=added, used=f.use.used, b2=f.b2.tax, d1=f.d1.tax, liability=Tax.of(f.reverse), a3=f.a3.tax,
                    cash_used=cash,
                    paid=r.paid.tax)
    return {**out, CREDIT: _amount(out[CREDIT].tax.above_zero())}


def as_calculated(r: Return3b) -> Filed3b:
    """The form filled with the ERP's own figures: what the accountant is expected to file."""
    line = {x.table: x.calculated for x in r.lines}

    def of(table: str) -> Amount:
        return _amount(Tax.of(line[table]))
    return Filed3b(outward=line["3.1a"], reverse=line["3.1d"], a3=of(A3), a5=of(A5), b1=of(B1), b2=of(B2), d1=of(D1), d2=of(D2),
                   interest=of("5.1i"), late_fee=of("5.1f"), use=r.use)
