"""Interest on credit that is given back (GST Phase 2, section 5 of the design). Two readings of the law, worked out side by
side; which one enters the return is a setting that stays empty until the GST consultant has confirmed it.

* Method A (s.50(1), conservative): on the whole amount, from the day it was claimed to the day it is given back.
* Method B (s.50(3) with Rule 88B(3)): only on the parts of the credit that were used, each from the day it was used. The
  lines of the portal's Electronic Credit Ledger show that. When they do not cover the whole time without a gap, the result
  is "not known"; it is never taken as zero.

Simple interest by days ÷ 365, each part rounded to the paisa. The functions at the top only calculate.
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.modules.gst import options
from app.modules.gst.document_models import INTEREST_METHOD, REVERSAL_INTEREST
from app.modules.gst.return_models import GstPeriodFiling
from app.modules.gst.returns import first_day, next_month
from app.modules.itc import engine
from app.modules.itc.amounts import Tax
from app.modules.itc.models import (
    ACTIVE,
    CLAIMED,
    CREDIT,
    HEADS,
    MISTAKE,
    MOVE,
    NOT_RECEIVED,
    PERMANENT,
    PERSONAL,
    POSTED,
    RULE_BLOCKED,
    TEMPORARY,
    UNPAID,
    WITHDRAWN,
    GstCreditLedgerEntry,
    ItcEntry,
)

_ZERO = Decimal("0")
A, B = "a", "b"
METHOD_NAMES = {A: "Method A: the whole amount, from the claim", B: "Method B: only the credit used, from its use"}


@dataclass
class Lot:
    """A part of one reversal that was claimed on one day."""
    entry_id: int
    claimed_on: dt.date
    given_back_on: dt.date
    amount: Decimal


@dataclass
class Part:
    amount: Decimal
    since: dt.date
    until: dt.date
    days: int
    interest: Decimal


@dataclass
class Line:
    """A line of the Electronic Credit Ledger."""
    day: dt.date
    kind: str
    period: str | None
    amount: Tax
    balance: Tax


@dataclass
class Result:
    interest: Decimal | None                   # None = not known
    parts: list[Part] = field(default_factory=list)
    problem: str = ""


def due_date(period: str) -> dt.date:
    """GSTR-3B of a month is due on the 20th of the next one."""
    return first_day(next_month(period)).replace(day=20)


def _part(amount: Decimal, since: dt.date, until: dt.date, rate: Decimal) -> Part:
    days = max((until - since).days, 0)
    return Part(amount, since, until, days, money(amount * rate * days / 36500))


def _result(parts: list[Part]) -> Result:
    return Result(sum((p.interest for p in parts), _ZERO), parts)


def method_a(lots: list[Lot], rate: Decimal) -> Result:
    return _result([_part(x.amount, x.claimed_on, x.given_back_on, rate) for x in lots])


def gap(lines: list[Line], since: dt.date, until: dt.date) -> str:
    """Why the lines do not show the whole time from ``since`` to ``until``; "" = they do."""
    if not lines or lines[0].day > since:
        return f"The credit ledger has to start on or before {since:%d-%m-%Y}."
    for a, b in zip(lines, lines[1:]):
        if b.day < since or a.day > until:
            continue
        change = b.amount if b.kind == CREDIT else Tax().minus(b.amount)
        if a.balance.plus(change) != b.balance:
            return f"The balance of {b.day:%d-%m-%Y} does not follow from the line before."
    months = {(x.day.year, x.day.month) for x in lines}
    day = since.replace(day=1)
    while day <= until:
        if (day.year, day.month) not in months:
            return f"No line for {day:%B %Y}. Enter that nothing was used, if that is so."
        day = (day + dt.timedelta(days=32)).replace(day=1)
    if lines[-1].day < until:
        return f"The credit ledger ends on {lines[-1].day:%d-%m-%Y}; it is needed until {until:%d-%m-%Y}."
    return ""


def method_b(wanted: set[int], lots: list[Lot], lines: list[Line], rate: Decimal) -> Result:
    """``lots``: every credit given back at any time, because one balance cannot cover two of them. The oldest claim is
    used first. Only the lots of the reversals in ``wanted`` are reported."""
    mine = [x for x in lots if x.entry_id in wanted]
    if not mine:
        return Result(_ZERO)
    since, until = min(x.claimed_on for x in mine), max(x.given_back_on for x in mine)
    if problem := gap(lines, since, until):
        return Result(None, problem=problem)
    lots = sorted(lots, key=lambda x: (x.claimed_on, x.entry_id))
    used = [_ZERO] * len(lots)
    parts: list[Part] = []
    for n, line in enumerate(lines):
        last_of_day = n + 1 == len(lines) or lines[n + 1].day != line.day
        # The credit of the day is on the ledger only after the day's own lines; what goes back that day is not a use.
        there = [i for i, x in enumerate(lots) if x.given_back_on > line.day and (x.claimed_on < line.day or x.claimed_on == line.day and last_of_day)]
        short = sum((lots[i].amount - used[i] for i in there), _ZERO) - line.balance.total
        for i in there:
            part = min(short, lots[i].amount - used[i])
            if part <= 0:
                continue
            used[i], short = used[i] + part, short - part
            if lots[i].entry_id in wanted:
                start = min(line.day, due_date(line.period)) if line.period and line.kind != CREDIT else line.day
                parts.append(_part(part, start, lots[i].given_back_on, rate))
    return _result(parts)


# ------------------------------------------------------------------ from the records
def _lots(entries: list[ItcEntry], filed_on: dict[int, dt.date], assumed: dict[str, dt.date]) -> list[Lot]:
    """The reversals of one invoice with the claims they undo, the oldest claim first. ``assumed``: the filing day of a
    return that is not recorded yet."""
    def day(e: ItcEntry) -> dt.date:
        if e.filing_id is not None:
            return filed_on[e.filing_id]
        return e.entry_date if e.status == POSTED else assumed.get(e.period) or due_date(e.period)
    out: list[Lot] = []
    for head in HEADS:
        stack: list[list] = []                 # [day claimed, amount left]
        for e in entries:
            amount = Decimal(getattr(e, head))
            if e.kind != MOVE or e.status == WITHDRAWN or not amount:
                continue
            if e.to_state == CLAIMED:
                stack.append([day(e), amount])
            elif e.from_state == CLAIMED:
                for s in stack:
                    part = min(s[1], amount)
                    if part:
                        s[1], amount = s[1] - part, amount - part
                        if e.to_state in (TEMPORARY, PERMANENT):
                            out.append(Lot(e.id, s[0], day(e), part))
    merged: dict[tuple, Lot] = {}
    for x in out:                              # CGST and SGST of one claim are one amount
        key = (x.entry_id, x.claimed_on, x.given_back_on)
        if key in merged:
            merged[key].amount += x.amount
        else:
            merged[key] = x
    return list(merged.values())


async def ledger_lines(session: AsyncSession) -> list[Line]:
    G = GstCreditLedgerEntry
    return [Line(g.entry_date, g.kind, g.return_period, Tax.of(g), Tax(g.balance_cgst, g.balance_sgst, g.balance_igst))
            for g in (await session.execute(select(G).where(G.status == ACTIVE).order_by(G.entry_date, G.line_no))).scalars()]


async def rate(session: AsyncSession) -> Decimal | None:
    value = await options.value_on(session, REVERSAL_INTEREST, business_today())
    try:
        return Decimal(value) if value else None
    except InvalidOperation:
        return None


async def method(session: AsyncSession) -> str | None:
    return await options.value_on(session, INTEREST_METHOD, business_today())


@dataclass
class Interest:
    """Both results for one reversal, and the one that counts."""
    entry: ItcEntry
    given_back_on: dt.date
    a: Result
    b: Result
    method: str | None

    @property
    def chosen(self) -> Result | None:
        return {A: self.a, B: self.b}.get(self.method or "")


async def of_entries(session: AsyncSession, entry_ids, assumed: dict[str, dt.date] | None = None) -> dict[int, Interest]:
    """The interest of these reversals. Every other reversal is read too: one balance may have covered both."""
    moves = select(ItcEntry.document_id).where(ItcEntry.kind == MOVE, ItcEntry.from_state == CLAIMED, ItcEntry.status != WITHDRAWN,
                                               ItcEntry.to_state.in_((TEMPORARY, PERMANENT))).distinct()
    rows = await engine.entries_of(session, sorted((await session.execute(moves)).scalars()))
    filed_on = dict((await session.execute(select(GstPeriodFiling.id, GstPeriodFiling.filed_on))).all())
    lots = [x for e in rows.values() for x in _lots(e, filed_on, assumed or {})]
    per_year, chosen, lines = await rate(session), await method(session), await ledger_lines(session)
    by_id = {e.id: e for v in rows.values() for e in v}
    out = {}
    for i in entry_ids:
        mine = [x for x in lots if x.entry_id == i]
        if per_year is None:
            a = b = Result(None, problem="Enter the interest rate in Settings → GST → Options.")
        else:
            a, b = method_a(mine, per_year), method_b({i}, lots, lines, per_year)
        out[i] = Interest(by_id[i], mine[0].given_back_on if mine else business_today(), a, b, chosen)
    return out


def may_owe(e: ItcEntry) -> bool:
    """Credit that should not have been claimed, given back for another reason than the 180 days. Whether interest is due
    depends on the case: a person reviews it, and no method is needed for that. A gift or a credit note is not one."""
    return e.kind == MOVE and e.from_state == CLAIMED and e.to_state in (TEMPORARY, PERMANENT) and e.cause in (
        MISTAKE, NOT_RECEIVED, PERSONAL, RULE_BLOCKED)


def needs_interest(e: ItcEntry) -> bool:
    return e.kind == MOVE and e.from_state == CLAIMED and e.to_state == TEMPORARY and e.cause == UNPAID
