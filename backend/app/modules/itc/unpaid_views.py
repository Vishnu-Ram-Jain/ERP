"""The 180-day list and the interest working, as the screens show them. Nothing is written here."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.modules.gst import periods
from app.modules.itc import engine, filing, interest, unpaid
from app.modules.itc.amounts import Tax, TaxOut
from app.modules.itc.models import CLAIMED, MOVE, PENDING, PLANNED, TEMPORARY, UNPAID, WITHDRAWN, ItcDocument, ItcEntry
from app.modules.itc.views import _source

_ZERO = Decimal("0")
WARN_DAYS = 60
DECIDE, SOON, REVERSED, WAITING, NO_DATE = "decide", "soon", "reversed", "waiting", "no_date"
_ORDER = {DECIDE: 0, NO_DATE: 1, SOON: 2, REVERSED: 3, WAITING: 4}


class ProposalOut(BaseModel):
    kind: str                                  # reversal | reclaim | changed
    period: str
    as_of: dt.date
    amount: TaxOut
    invoice: Decimal
    returned: Decimal
    kept: Decimal
    unpaid: Decimal
    redo: bool
    can_decide: bool                           # its month has begun


class UnpaidRow(BaseModel):
    document_id: int
    source: str
    source_id: int
    ref: str
    supplier_name: str
    supplier_gstin: str
    doc_no: str
    doc_date: dt.date | None
    last_day: dt.date | None
    days_left: int | None
    invoice: Decimal
    returned: Decimal
    unpaid: Decimal
    tax: Decimal
    claimed: Decimal
    pending: Decimal
    at_risk: Decimal                           # GST that may not stand as credit while this much is unpaid
    reversed: Decimal
    state: str
    proposal: ProposalOut | None


class PartOut(BaseModel):
    amount: Decimal
    since: dt.date
    until: dt.date
    days: int
    interest: Decimal


class ResultOut(BaseModel):
    interest: Decimal | None                   # null = not known, never zero
    problem: str
    parts: list[PartOut]


class AdjustmentOut(filing.Adjustment):
    actor_name: str = ""


class InterestRow(BaseModel):
    entry_id: int
    document_id: int
    ref: str
    doc_no: str
    supplier_name: str
    period: str
    cause: str = UNPAID                        # for 180 days the confirmed method counts, otherwise a person chooses
    amount: TaxOut
    given_back_on: dt.date
    planned: bool
    method_a: ResultOut
    method_b: ResultOut
    method: str | None                         # null = not confirmed by the consultant
    reviewed: Decimal | None
    adjustment: AdjustmentOut | None = None    # the reviewed amount is not the worked out one
    adjustments: list[AdjustmentOut] = []      # every one that was ever made, oldest first


async def listing(session: AsyncSession) -> list[UnpaidRow]:
    """Every invoice under the rule that needs an eye: due, close to its last day, reversed, or without a date."""
    D, today = ItcDocument, business_today()
    out = []
    for c in await unpaid.cases(session, or_(D.last_day_180.is_(None), D.last_day_180 <= today + dt.timedelta(days=WARN_DAYS))):
        d, b, now = c.doc, engine.balance(c.entries), c.account.on(today)
        held = sum((Tax.of(r).total for r in b.reasons if r.cause == UNPAID), _ZERO)
        p = c.proposal
        if p is None and not held and now.unpaid <= 0 or not b.in_play.total:
            continue
        left = (d.last_day_180 - today).days if d.last_day_180 else None
        state = (NO_DATE if left is None else DECIDE if p is not None else REVERSED if held else SOON if left >= 0 else WAITING)
        source, source_id = _source(d)
        out.append(UnpaidRow(
            document_id=d.id, source=source, source_id=source_id, ref=d.source_ref, supplier_name=d.supplier_name,
            supplier_gstin=d.supplier_gstin, doc_no=d.doc_no, doc_date=d.doc_date, last_day=d.last_day_180, days_left=left, invoice=now.invoice,
            returned=now.returned, unpaid=now.unpaid, tax=Tax.of(d).total, claimed=money(b.now[CLAIMED].total), pending=money(b.now[PENDING].total),
            at_risk=money(now.hold(b.in_play).total), reversed=money(b.now[TEMPORARY].total), state=state,
            proposal=None if p is None else ProposalOut(
                kind=p.kind, period=p.period, as_of=p.as_of, amount=p.change.out(), invoice=p.standing.invoice, returned=p.standing.returned,
                kept=p.standing.kept, unpaid=p.standing.unpaid, redo=p.redo, can_decide=p.period <= periods.month_of(today))))
    return sorted(out, key=lambda r: (_ORDER[r.state], r.last_day or dt.date.min, r.document_id))


def _result(r: interest.Result) -> ResultOut:
    return ResultOut(interest=r.interest, problem=r.problem, parts=[PartOut(**vars(p)) for p in r.parts])


async def interest_rows(session: AsyncSession, period: str | None = None, filed_on: dt.date | None = None) -> list[InterestRow]:
    """The reversals that carry interest: those of one month, or every one whose return is still open."""
    from app.modules.sales.service import user_names          # no import cycle
    E = ItcEntry
    where = [E.kind == MOVE, E.from_state == CLAIMED, E.status != WITHDRAWN,
             E.period == period if period else E.status == PLANNED]
    rows = [tuple(r) for r in (await session.execute(select(E, ItcDocument).join(ItcDocument, ItcDocument.id == E.document_id).where(*where)
                                                     .order_by(E.period, E.id))).all()]
    rows = [(e, d) for e, d in rows if interest.needs_interest(e) or interest.may_owe(e)]
    worked = await interest.of_entries(session, [e.id for e, _ in rows], {period: filed_on} if period and filed_on else None)
    made = await filing.adjustments(session, {e.id: d.id for e, d in rows})
    names = await user_names(session, {a.actor_user_id for v in made.values() for a in v.every})

    def shown(a: filing.Adjustment | None) -> AdjustmentOut | None:
        return None if a is None else AdjustmentOut(**a.model_dump(), actor_name=names.get(a.actor_user_id, ""))
    return [InterestRow(entry_id=e.id, document_id=d.id, ref=d.source_ref, doc_no=d.doc_no, supplier_name=d.supplier_name, period=e.period,
                        cause=e.cause, amount=Tax.of(e).out(), given_back_on=worked[e.id].given_back_on, planned=e.status == PLANNED,
                        method_a=_result(worked[e.id].a), method_b=_result(worked[e.id].b), method=worked[e.id].method, reviewed=e.interest,
                        adjustment=shown(made[e.id].now), adjustments=[shown(a) for a in made[e.id].every])
            for e, d in rows]
