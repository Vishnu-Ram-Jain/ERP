"""Cash Book: the drawer of one branch day by day, its counts, and the payments of one day. Read-only."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.branches.stamp import CHOOSE
from app.modules.cash_book import balance, service
from app.modules.cash_book.models import (
    COUNT_DIFFERENCE,
    DEPOSIT,
    DIFFERENCE,
    DIFFERENCE_REVERSED,
    OPENING,
    OWNER_IN,
    OWNER_OUT,
    WITHDRAWAL,
    CashBookEntry,
    CashCount,
    CashTransfer,
    CashTransferEvent,
)
from app.modules.cash_book.schemas import BelowZero, CashBookOut, CashRow, CountOut, DayOut, EntryOut, NowOut
from app.modules.reports import daybook
from app.modules.reports.schemas import DayBookMode, Period
from app.modules.reports.service import period
from app.modules.sales.service import MONEY_MODES, user_names

KIND_NAMES = {OPENING: "Opening cash", DEPOSIT: "Deposited in the bank", WITHDRAWAL: "Taken from the bank", OWNER_IN: "Owner's money in",
              OWNER_OUT: "Taken by the owner", COUNT_DIFFERENCE: "Counted difference accepted"}
OWN = "cash_book"


async def one_branch(session: AsyncSession) -> Branch:
    """A drawer belongs to one branch, so All branches has no Cash Book."""
    seen = await branches.seen(session)
    if len(seen) != 1:
        raise ValidationError(CHOOSE.split(". ")[0] + ".", details={"field": "branch"})
    return await session.get(Branch, seen[0])


async def _now(session: AsyncSession, b: Branch) -> tuple[dict, balance.Drawer | None, list[CountOut]]:
    today = business_today()
    start = await balance.opening(session, b.id)
    drawer = await balance.drawer(session, b.id, today) if start else None
    counts = await _counts(session, b.id, drawer)
    cash = drawer.at_end_of(today) if drawer else None
    waiting = next((c for c in counts if c.state == "open"), None)
    return dict(branch_id=b.id, branch=b.name, opening_day=start.entry_date if start else None,
                opening_amount=money(start.amount) if start else None, cash=cash, below_zero=cash is not None and cash < 0,
                open_difference=None if waiting is None else waiting.difference if waiting.difference_now is None else waiting.difference_now,
                ), drawer, counts


async def now(session: AsyncSession) -> NowOut:
    return NowOut(**(await _now(session, await one_branch(session)))[0])


async def below_zero(session: AsyncSession) -> list[BelowZero]:
    """The drawers, of the branches shown, that hold less than nothing by the book: something was not written down."""
    today, out = business_today(), []
    for b in (await session.execute(select(Branch).where(Branch.id.in_(await branches.seen(session))).order_by(Branch.sort_order))).scalars().all():
        drawer = await balance.drawer(session, b.id, today)
        if drawer and (cash := drawer.at_end_of(today)) < 0:
            out.append(BelowZero(branch=b.name, cash=cash))
    return out


async def _counts(session: AsyncSession, branch_id: int, drawer: balance.Drawer | None, limit: int = 60) -> list[CountOut]:
    """The newest counts. Only the newest of all can be accepted; an older difference is part of what was counted later."""
    rows = (await session.execute(select(CashCount).where(CashCount.branch_id == branch_id).order_by(
        CashCount.count_date.desc(), CashCount.count_no.desc()).limit(limit))).scalars().all()
    accepted = set((await session.execute(select(CashBookEntry.count_id).where(
        CashBookEntry.count_id.in_([c.id for c in rows]), CashBookEntry.reverses_id.is_(None), CashBookEntry.is_reversed.is_(False)))).scalars())
    people, out = await user_names(session, {c.created_by for c in rows}), []
    for n, c in enumerate(rows):
        state, expected_now, difference_now, again = "exact" if not c.difference else "replaced", None, None, False
        if c.id in accepted:
            state = "accepted"
        elif n == 0 and drawer is not None and c.count_date >= drawer.opening.entry_date:
            at = drawer.at_end_of(c.count_date)
            difference, certain = await service.difference_now(session, c, at, drawer.opening.entry_date)
            if at != c.expected:
                expected_now, difference_now, again = at, difference if certain else None, not certain
            if again and not c.difference:
                again = False                       # an exact count, and the evening went on: nothing to do
            elif difference or again:
                state = "open"
            elif c.difference:
                state = "explained"
        out.append(CountOut(id=c.id, day=c.count_date, count_no=c.count_no, expected=money(c.expected), counted=money(c.counted),
                            difference=money(c.difference), reason=c.reason, by=people.get(c.created_by, ""), created_at=c.created_at,
                            state=state, expected_now=expected_now, difference_now=difference_now, count_again=again))
    return out


def _day(on: dt.date, before: Decimal, d: balance.Day, count_id: int | None = None) -> DayOut:
    return DayOut(day=on, opening=before, closing=money(before + d.change), count_id=count_id,
                  **{k: money(getattr(d, k)) for k in ("received", "paid", "transfers", "bank", "owner", "difference")})


async def book(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> CashBookOut:
    p, b = period(date_from, date_to), await one_branch(session)
    head, drawer, counts = await _now(session, b)
    days: list[DayOut] = []
    start = end = total = None
    if drawer is not None and drawer.opening.entry_date <= p.date_to:
        first = max(p.date_from, drawer.opening.entry_date)
        start = before = drawer.at_end_of(first - dt.timedelta(days=1))
        counted = {c.day: c.id for c in reversed(counts)}
        sums = balance.Day()
        for on in sorted({on for on in drawer.days if first <= on <= p.date_to} | {on for on in counted if first <= on <= p.date_to}):
            d = drawer.days.get(on, balance.Day())
            days.append(_day(on, before, d, counted.get(on)))
            before = days[-1].closing
            for k in vars(sums):
                setattr(sums, k, getattr(sums, k) + getattr(d, k))
        end, total = before, _day(p.date_to, start, sums)
    return CashBookOut(
        **head, period=p, start=start, end=end, days=days[::-1], totals=total, other_modes=await _other_modes(session, b.id, p),
        counts=[c for n, c in enumerate(counts) if n == 0 or p.date_from <= c.day <= p.date_to], entries=await _entries(session, b.id, p, counts),
        never_found=await _never_found(session, b.id, p), several_branches=bool(await branches.names(session)))


async def _other_modes(session: AsyncSession, branch_id: int, p: Period) -> list[DayBookMode]:
    u = balance.moved(p.date_from, p.date_to)
    rows = {m: (got, paid, n) for m, got, paid, n in (await session.execute(
        select(u.c.mode, func.sum(u.c.money_in), func.sum(u.c.money_out), func.count())
        .where(u.c.branch_id == branch_id, u.c.mode != balance.CASH).group_by(u.c.mode))).all()}
    return [DayBookMode(mode=m, money_in=money(rows[m][0]), money_out=money(rows[m][1]), net=money(money(rows[m][0]) - money(rows[m][1])),
                        count=rows[m][2]) for m in sorted(rows, key=lambda m: (MONEY_MODES.index(m) if m in MONEY_MODES else 99, m))]


async def _entries(session: AsyncSession, branch_id: int, p: Period, counts: list[CountOut]) -> list[EntryOut]:
    e = CashBookEntry
    rows = (await session.execute(select(e).where(e.branch_id == branch_id, or_(e.kind == OPENING, e.entry_date.between(p.date_from, p.date_to)))
                                  .order_by(e.entry_date.desc(), e.id.desc()))).scalars().all()
    people, last = await user_names(session, {x.created_by for x in rows}), counts[0].id if counts else None
    return [EntryOut(id=x.id, day=x.entry_date, kind=x.kind, amount=money(x.amount), reference=x.reference, reason=x.reason,
                     is_reversed=x.is_reversed, reverses_id=x.reverses_id, by=people.get(x.created_by, ""), created_at=x.created_at,
                     can_reverse=x.reverses_id is None and not x.is_reversed and x.kind != OPENING and (
                         x.kind != COUNT_DIFFERENCE or x.count_id == last)) for x in rows]


async def _never_found(session: AsyncSession, branch_id: int, p: Period) -> Decimal:
    e = CashTransferEvent
    rows = (await session.execute(select(e.kind, func.sum(e.amount)).join(CashTransfer, CashTransfer.id == e.transfer_id).where(
        CashTransfer.from_branch_id == branch_id, CashTransfer.method == balance.CASH, e.kind.in_((DIFFERENCE, DIFFERENCE_REVERSED)),
        e.event_date.between(p.date_from, p.date_to)).group_by(e.kind))).tuples().all()
    sums = dict(rows)
    return money(sums.get(DIFFERENCE)) - money(sums.get(DIFFERENCE_REVERSED))


async def day(session: AsyncSession, on: dt.date, codes: set[str]) -> list[CashRow]:
    """Every movement of one day. A module the person may not read shows its amount only, so that the drawer still adds up."""
    b = await one_branch(session)
    readable = daybook.allowed_sources(codes)
    u = balance.moved(on, on)
    rows = (await session.execute(select(u).where(u.c.branch_id == b.id).order_by(u.c.created_at, u.c.key))).all()
    own = (await session.execute(select(CashBookEntry).where(*balance.own_entries(b.id, on, on)).order_by(CashBookEntry.id))).scalars().all()
    people = await user_names(session, {r.user_id for r in rows} | {e.created_by for e in own})
    out = []
    for r in rows:
        label, hidden = daybook.SOURCES[r.source][0], r.source not in readable
        out.append(CashRow(
            key=r.key, source=r.source, source_label=label, txn_type=label if hidden else r.txn_type, doc_no="" if hidden else r.doc_no or "",
            doc_id=None if hidden else r.doc_id, party="" if hidden else r.party or "", mode=r.mode, reference="" if hidden else r.reference or "",
            money_in=money(r.money_in), money_out=money(r.money_out), user=people.get(r.user_id, ""), hidden=hidden))
    for e in own:
        out.append(CashRow(
            key=f"k{e.id}", source=OWN, source_label="Cash Book", txn_type=KIND_NAMES[e.kind] + (" (taken back)" if e.reverses_id else ""),
            doc_no="", doc_id=None, party=e.reason, mode=balance.CASH, reference=e.reference, money_in=money(max(e.amount, balance.ZERO)),
            money_out=money(max(-e.amount, balance.ZERO)), user=people.get(e.created_by, "")))
    return out
