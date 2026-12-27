"""The GST cards of the Overview (GST Phase 2, section 11 of the design). Each card is a count and an amount of a list that
exists already, worked out with the same functions as that list, so a card and its list can never differ. Read-only."""
from dataclasses import replace
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.modules.dealers.models import Dealer
from app.modules.gst import gstr3b, months, options, periods, reconcile, registers, returns
from app.modules.gst.document_models import GstPeriod
from app.modules.gst.portal_models import CREDIT
from app.modules.itc import unpaid_views, views
from app.modules.itc.models import REVERSE
from app.modules.purchases.receipts import fy_code

_ZERO = Decimal("0")
SOON_DAYS = 60


class Card(BaseModel):
    key: str
    count: int
    amount: Decimal | None = None


class Dashboard(BaseModel):
    months: list[str]
    cards: list[Card]
    opening_credit: Decimal | None = None
    unread: bool = False                       # filters of a dealer leave the shop's own figures out


async def cards(session: AsyncSession, f: views.Filter, fy: str = "") -> Dashboard:
    """``period`` or ``fy``: one month or a financial year; neither = the last month that ended."""
    every, today = await options.register_months(session), business_today()
    if f.period:
        wanted = [p for p in every if p == f.period]
    elif fy:
        wanted = [p for p in every if fy_code(returns.first_day(p)) == fy]
    else:
        wanted = [p for p in every if periods.ended(p, today)][-1:] or every[-1:]
    out: list[Card] = []

    def card(key: str, amounts) -> None:
        amounts = list(amounts)
        out.append(Card(key=key, count=len(amounts), amount=money(sum(amounts, _ZERO))))

    # The register as it stands now: older credit still waits, whatever month is chosen.
    narrow = bool(f.supplier.strip() or f.place or f.source or f.result)
    rows = {r.id: r for r in await views.register(session, replace(f, period=None))}
    card("pending", (r.pending for r in rows.values() if r.pending))
    card("unmatched", (r.pending for r in rows.values() if r.pending and not r.match_result and r.route != REVERSE))
    card("ready", (r.ready for r in rows.values() if r.ready))
    card("eligible", (r.eligible for r in rows.values() if r.eligible))
    card("claimed", (v for i, v in (await views.claimed_in(session, wanted)).items() if i in rows))
    card("blocked", (r.blocked + r.permanent for r in rows.values() if r.blocked or r.permanent))
    card("reversed", (r.temporary for r in rows.values() if r.temporary))
    card("unpaid", (r.at_risk for r in await unpaid_views.listing(session) if r.document_id in rows and r.at_risk
                    and r.state != unpaid_views.REVERSED and (r.days_left is None or r.days_left <= SOON_DAYS)))
    waiting = await registers.waiting_returns(session, today)
    dealers = {d.id: d for d in (await session.execute(select(Dealer).where(Dealer.id.in_({r.dealer_id for r, *_ in waiting}))
                                                       )).unique().scalars()}
    card("dealer_notes", (t or _ZERO for r, _, t in waiting if f.fits(dealers[r.dealer_id].name, dealers[r.dealer_id].gstin_number or "")))

    # The shop's own return. A dealer, state, source or result says nothing about it.
    dash = Dashboard(months=wanted, cards=out, unread=narrow)
    if narrow:
        return dash
    filed = await gstr3b.recorded(session, GstPeriod.period.in_(every))
    output = net = _ZERO
    points = 0
    for p in wanted:
        r = await gstr3b.work(session, p)
        output += r.outward.tax if r.filed is None else r.filed.outward.tax
        net += gstr3b.cash_tax(r).total
        if p not in filed:
            points += sum(gstr3b.is_open(x) for x in r.points)
        if len(wanted) == 1:
            credit = next((x for x in r.ledgers if x.ledger == CREDIT), None)
            dash.opening_credit = credit.opening.tax.total if credit is not None and credit.known else None
            points += sum(x.stops_review for x in await reconcile.exceptions(session, await returns.month(session, p)))
    dash.cards += [Card(key="output", count=len(wanted), amount=money(output)), Card(key="net", count=len(wanted), amount=money(net)),
                   Card(key="not_filed", count=sum(periods.ended(p, today) and p not in filed for p in every)), Card(key="points", count=points)]
    return dash
