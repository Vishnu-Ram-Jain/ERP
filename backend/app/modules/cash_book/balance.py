"""The cash in the drawer of one branch (ERP-DEV-099).

Cash now = opening cash + cash received - cash paid +- cash between branches +- bank, the owner's money and accepted differences.

Everything received and paid is read from the payments themselves, by the branch of each payment: the same rows as the Day Book
(``reports/daybook.py``), so nothing is entered twice. Only the mode Cash counts. There is no balance before the opening day.
"""
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_tz
from app.common.money import money
from app.common.types import UTCDateTime
from app.modules.cash_book.models import (
    COUNT_DIFFERENCE,
    DEPOSIT,
    OPENING,
    OWNER_IN,
    OWNER_OUT,
    WITHDRAWAL,
    CashBookEntry,
)
from app.modules.reports import daybook
from app.modules.reports.schemas import Period

CASH = "Cash"
ZERO = Decimal("0")
_PART = {DEPOSIT: "bank", WITHDRAWAL: "bank", OWNER_IN: "owner", OWNER_OUT: "owner", COUNT_DIFFERENCE: "difference"}


@dataclass
class Day:
    received: Decimal = ZERO
    paid: Decimal = ZERO
    transfers: Decimal = ZERO
    bank: Decimal = ZERO
    owner: Decimal = ZERO
    difference: Decimal = ZERO

    @property
    def change(self) -> Decimal:
        return self.received - self.paid + self.transfers + self.bank + self.owner + self.difference


@dataclass
class Drawer:
    """The drawer of a branch from its opening day to ``last``."""
    opening: CashBookEntry
    last: dt.date
    days: dict[dt.date, Day] = field(default_factory=lambda: defaultdict(Day))

    def at_end_of(self, day: dt.date) -> Decimal:
        return money(self.opening.amount + sum((d.change for on, d in self.days.items() if on <= day), ZERO))

    def closings(self) -> dict[dt.date, Decimal]:
        out, now = {}, self.opening.amount
        for on in sorted(self.days):
            now += self.days[on].change
            out[on] = money(now)
        return out


async def opening(session: AsyncSession, branch_id: int) -> CashBookEntry | None:
    return (await session.execute(select(CashBookEntry).where(
        CashBookEntry.branch_id == branch_id, CashBookEntry.kind == OPENING, CashBookEntry.reverses_id.is_(None),
        CashBookEntry.is_reversed.is_(False)))).scalar_one_or_none()


def moved(first: dt.date, last: dt.date):
    """Every payment of every module, by any mode."""
    return daybook.moves(Period(date_from=first, date_to=last), daybook.SOURCES)


def own_entries(branch_id: int, first: dt.date, last: dt.date):
    """What only the Cash Book records, without the opening. A reversal takes its entry back on the same day."""
    e = CashBookEntry
    return e.branch_id == branch_id, e.kind != OPENING, e.entry_date >= first, e.entry_date <= last


async def drawer(session: AsyncSession, branch_id: int, last: dt.date) -> Drawer | None:
    """None while the branch has no opening cash (or it is of a later day)."""
    start = await opening(session, branch_id)
    if start is None or start.entry_date > last:
        return None
    out = Drawer(start, last)
    u = moved(start.entry_date, last)
    for day, source, got, paid in (await session.execute(
            select(u.c.day, u.c.source, func.sum(u.c.money_in), func.sum(u.c.money_out))
            .where(u.c.branch_id == branch_id, u.c.mode == CASH).group_by(u.c.day, u.c.source))).all():
        d = out.days[day]
        if source == daybook.BETWEEN:
            d.transfers += money(got) - money(paid)
        else:
            d.received += money(got)
            d.paid += money(paid)
    for day, kind, amount in (await session.execute(
            select(CashBookEntry.entry_date, CashBookEntry.kind, func.sum(CashBookEntry.amount))
            .where(*own_entries(branch_id, start.entry_date, last)).group_by(CashBookEntry.entry_date, CashBookEntry.kind))).all():
        d = out.days[day]
        setattr(d, _PART[kind], getattr(d, _PART[kind]) + money(amount))
    return out


async def added_later(session: AsyncSession, branch_id: int, first: dt.date, day: dt.date) -> Decimal:
    """What was written down after ``day`` was over, for ``day`` or before."""
    over = literal(dt.datetime.combine(day + dt.timedelta(days=1), dt.time.min, business_tz()), UTCDateTime())
    u = moved(first, day)
    late = (await session.execute(select(func.coalesce(func.sum(u.c.money_in - u.c.money_out), 0)).where(
        u.c.branch_id == branch_id, u.c.mode == CASH, u.c.created_at >= over))).scalar_one()
    own = (await session.execute(select(func.coalesce(func.sum(CashBookEntry.amount), 0)).where(
        *own_entries(branch_id, first, day), CashBookEntry.created_at >= over))).scalar_one()
    return money(late) + money(own)
