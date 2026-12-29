"""The 180-day rule (CGST Act s.16(2), Rule 37; GST Phase 2, section 5 of the design).

GST claimed on an invoice that is not fully paid within 180 days is given back for the unpaid part, in the GSTR-3B of the
month after the 180th day, and claimed again when the supplier is paid. The ERP works out what is due from the payments as
they stood on the day that counts and proposes it; a person confirms. Nothing is written by itself, and GSTR-3B cannot be
recorded while a reversal is due and undecided.

* The first decision looks at the last day of the 180. Every later one looks at the end of the month it is made for, or at
  today in the running month.
* A decision that is not filed yet and was based on records changed since is made again in the same return.
* GST that was never claimed is not reversed: it can only be claimed as far as the supplier is paid (``decisions``).
"""
import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.gst import periods
from app.modules.gst.document_models import CN
from app.modules.gst.returns import last_day, next_month
from app.modules.itc import engine, payments
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import (
    ACTIVE,
    CLAIMED,
    ELIGIBLE,
    MOVE,
    PLANNED,
    REASON,
    REVERSE,
    TEMPORARY,
    UNPAID,
    WITHDRAWN,
    ItcDocument,
)
from app.modules.purchases.models import Purchase

GIVE_BACK, CLAIM_AGAIN, CHANGED = "reversal", "reclaim", "changed"


@dataclass
class Proposal:
    kind: str                                  # reversal, reclaim, or changed (the reason alone, no movement)
    period: str                                # the GSTR-3B it belongs in
    as_of: dt.date
    hold: Tax                                  # what the rule holds after it
    change: Tax                                # what is given back or claimed again
    redo: bool                                 # replaces a decision of the same return that is not filed yet
    standing: payments.Standing

    @property
    def calculation(self) -> dict:
        return {**self.standing.json(), "hold": self.hold.text()}


def _claims(entries: list) -> list:
    return [e for e in entries if e.kind == MOVE and e.to_state == CLAIMED and e.from_state in (ELIGIBLE, None) and e.status != WITHDRAWN]


def _effect(b: engine.Balance, was, hold: Tax) -> tuple[str, Tax]:
    """What replacing the open reason by ``hold`` moves, seeing every other reason too."""
    others = NONE
    for r in b.reasons:
        if r is not was:
            others = others.higher(Tax.of(r))
    taken = b.now[CLAIMED].plus(b.now[TEMPORARY])
    change = taken.minus(b.in_play.minus(hold.higher(others).lower(b.in_play))).above_zero().minus(b.now[TEMPORARY])
    if change.above_zero().total:
        return GIVE_BACK, change.above_zero()
    back = NONE.minus(change).above_zero()
    return (CLAIM_AGAIN, back) if back.total else (CHANGED, NONE)


def propose(doc: ItcDocument, entries: list, account: payments.Account, filed: set[str], today: dt.date) -> Proposal | None:
    """The next thing to decide on one invoice, or None."""
    limit = doc.last_day_180
    if doc.status != ACTIVE or doc.route == REVERSE or doc.doc_type == CN or limit is None or today <= limit:
        return None
    b = engine.balance(entries)
    current = periods.month_of(today)
    mine = [e for e in entries if e.kind == REASON and e.cause == UNPAID and e.status != WITHDRAWN]
    was = next((r for r in b.reasons if r.cause == UNPAID), None)

    def made(period: str, day: dt.date, hold: Tax, *, redo: bool = False) -> Proposal:
        kind, change = _effect(b, was, hold)
        return Proposal(kind, period, day, hold, change, redo, standing)

    def open_from(p: str) -> str:
        while p in filed:
            p = next_month(p)
        return p
    taken = b.now[CLAIMED].plus(b.now[TEMPORARY])
    if not mine:
        if not taken.total:
            return None
        early = any(e.period <= periods.month_of(limit) for e in _claims(entries))
        day, period = (limit, next_month(periods.month_of(limit))) if early else (today, current)
        period = open_from(period)
        standing = account.on(day)
        hold = standing.hold(b.in_play)
        if taken.minus(b.in_play.minus(hold)).above_zero().total:
            return made(period, day, hold)
        if not early:
            return None
        mine_from = period                     # paid by the last day; a payment cancelled since is looked at below
    else:
        last = mine[-1]
        planned = was if was is not None and was.status == PLANNED else None
        if planned is not None and planned.calculation and "as_of" in planned.calculation:
            standing = account.on(dt.date.fromisoformat(planned.calculation["as_of"]))
            hold = standing.hold(b.in_play)
            if hold != Tax.of(planned) and standing.target(b.in_play, Tax.of(planned)) != Tax.of(planned):
                return made(planned.period, standing.day, hold, redo=True)
        ends = [e.period for e in entries if e.kind == REASON and e.status != WITHDRAWN and e.reverses_id in {m.id for m in mine}]
        mine_from = open_from(max([last.period, *ends]))
    held = Tax.of(was) if was is not None else NONE
    p = mine_from
    while p <= current:
        if p not in filed:
            standing = account.on(min(today, last_day(p)))
            hold = standing.target(b.in_play, held)
            if hold != held and (was is not None or taken.minus(b.in_play.minus(hold)).above_zero().total):
                return made(p, standing.day, hold)
        p = next_month(p)
    return None


# ------------------------------------------------------------------ reading
@dataclass
class Case:
    doc: ItcDocument
    entries: list
    account: payments.Account
    proposal: Proposal | None


async def cases(session: AsyncSession, *where, until: dt.date | None = None) -> list[Case]:
    """The invoices under the rule. ``until``: only those whose last day is not later."""
    D = ItcDocument
    rule = [D.status == ACTIVE, D.route != REVERSE, D.doc_type != CN, *where]
    if until is not None:
        rule.append(D.last_day_180 <= until)
    docs = list((await session.execute(select(D).where(*rule).order_by(D.last_day_180, D.id))).scalars())
    entries = await engine.entries_of(session, [d.id for d in docs])
    accounts = await payments.accounts(session, docs)
    filed, today = await engine.filed_months(session), business_today()
    return [Case(d, entries[d.id], accounts[d.id], propose(d, entries[d.id], accounts[d.id], filed, today)) for d in docs]


async def due_reversals(session: AsyncSession, period: str) -> list[Case]:
    """Reversals nobody decided on that belong in the GSTR-3B of ``period`` or an earlier one."""
    return [c for c in await cases(session, until=last_day(period))
            if c.proposal is not None and c.proposal.kind == GIVE_BACK and c.proposal.period <= period]


async def limits(session: AsyncSession, docs: Iterable[ItcDocument]) -> dict[int, tuple[Tax, payments.Standing] | None]:
    """{record: (the most of its GST that may stand as credit today, its standing)} for a claim that is confirmed now."""
    docs = [d for d in docs if d.route != REVERSE and d.doc_type != CN]
    today, out = business_today(), {}
    accounts = await payments.accounts(session, docs)
    entries = await engine.entries_of(session, [d.id for d in docs])
    for d in docs:
        now, play = accounts[d.id].on(today), engine.balance(entries[d.id]).in_play
        held = now.hold(play) if d.last_day_180 is not None and today > d.last_day_180 else NONE
        out[d.id] = (play.minus(held).minus(now.waiting).above_zero(), now)
    return out


# ------------------------------------------------------------------ deciding
async def decide(session: AsyncSession, document_id: int, expected: Tax, actor: int, *, note: str = "") -> Proposal:
    """Confirm what the screen proposed. Worked out again under the locks; a different result is refused."""
    from app.modules.itc.decisions import _audit
    d = await session.get(ItcDocument, document_id)
    if d is None:
        raise NotFoundError("Input credit record not found")
    if d.purchase_id:
        await lock_row(session, Purchase, d.purchase_id, "updated_at")
    first = await _proposal(session, d)
    if first is None:
        raise ConflictError("Nothing is due on this invoice any more. Load the page again.")
    if first.period > periods.month_of(business_today()):
        raise ConflictError(f"This belongs in the GSTR-3B of {first.period}: decide it when that month has begun.")
    await engine.lock_unfiled(session, first.period)
    reg = (await engine.opened(session, [d.id], actor))[d.id]
    accounts = await payments.accounts(session, [reg.doc])
    p = propose(reg.doc, reg.entries, accounts[d.id], await engine.filed_months(session), business_today())
    if p is None or p.period != first.period or p.change != expected:
        raise ConflictError("The payments or the credit changed meanwhile. Load the page again. Nothing was saved.")
    text = f"Unpaid on {p.as_of:%d-%m-%Y}: {p.standing.unpaid:,.2f} of {p.standing.kept:,.2f}" + (f". {note.strip()}" if note.strip() else "")
    await reg.rehold(UNPAID, p.hold, p.period, text, redo=p.redo, calculation=p.calculation)
    await _audit(session, reg, "unpaid_180", p.change, p.period, text, kind=p.kind, **p.calculation)
    return p


async def _proposal(session: AsyncSession, d: ItcDocument) -> Proposal | None:
    entries = (await engine.entries_of(session, [d.id]))[d.id]
    return propose(d, entries, (await payments.accounts(session, [d]))[d.id], await engine.filed_months(session), business_today())


def at_risk(c: Case, today: dt.date) -> Decimal:
    """The GST that would have to be given back if nothing more were paid."""
    return c.account.on(today).hold(engine.balance(c.entries).in_play).total
