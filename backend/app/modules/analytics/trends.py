"""Business analytics (ERP-DEV-098), Business Trends: the period's figures, compared with the
period before only when the history supports it. Specification: docs/ANALYTICS_MODULE.md §3–§4.

Every money figure is passed through from Reports (``sources``); this module only compares,
divides for shares and averages, and labels. Read-only: nothing is written."""
import datetime as dt
import time
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.analytics import coverage as cov
from app.modules.analytics import series, sources
from app.modules.analytics.schemas import (
    CategoryRow, Comparison, Coverage, CountFigure, DayPoint, MoneyFigure, SalesTrends, ToCollect, Trends,
)
from app.modules.dashboard.service import check_period
from app.modules.reports.schemas import SalesReport

CACHE_SECONDS = 300             # ANALYTICS_MODULE §6.2 (owner decision 5 still open); Refresh bypasses it
_CACHE_MAX = 128
_cache: dict[tuple, tuple[float, Trends]] = {}
_W3 = Decimal("0.001")


def clear_cache() -> None:
    _cache.clear()


def _has(codes: set[str], code: str) -> bool:
    return "*" in codes or code in codes


def _money_figure(value: Decimal | None, previous: Decimal | None, ok: bool) -> MoneyFigure:
    if not ok or value is None or previous is None:
        return MoneyFigure(value=value)
    pct = cov.change_pct(value, previous)
    return MoneyFigure(value=value, previous=previous, change_pct=pct, direction=cov.direction(pct))


def _count_figure(value: int, previous: int | None, ok: bool) -> CountFigure:
    if not ok or previous is None:
        return CountFigure(value=value)
    pct = cov.change_pct(Decimal(value), Decimal(previous))
    return CountFigure(value=value, previous=previous, change_pct=pct, direction=cov.direction(pct))


def _days(rep: SalesReport | None, date_from: dt.date, date_to: dt.date, start: dt.date | None) -> list[DayPoint]:
    """Every day of the period: 0 on a day without bills, null before the first Silvix bill."""
    got = {r.period: r for r in rep.by_period} if rep else {}
    out, d = [], date_from
    while d <= date_to:
        if start is None or d < start:
            out.append(DayPoint(date=d, net_sales=None, bills=None))
        else:
            r = got.get(d.isoformat())
            out.append(DayPoint(date=d, net_sales=r.taxable if r else money(0), bills=r.bills if r else 0))
        d += dt.timedelta(days=1)
    return out


def _categories(cur: SalesReport, prev: SalesReport | None, ok: bool) -> list[CategoryRow]:
    before = {r.category: r for r in prev.by_category} if prev else {}
    rows = []
    for r in cur.by_category:
        p = before.get(r.category)
        row = CategoryRow(category=r.category, pieces=r.pieces, net_wt=r.net_wt, value=r.value)
        if ok:
            row.previous_value = p.value if p else money(0)
            row.previous_pieces = p.pieces if p else 0
            row.comparable = (r.pieces >= cov.MIN_PIECES_TO_COMPARE
                              and row.previous_pieces >= cov.MIN_PIECES_TO_COMPARE)
            if row.comparable:
                row.change_pct = cov.change_pct(r.value, row.previous_value)
                row.direction = cov.direction(row.change_pct)
        rows.append(row)
    return rows


async def _sales(session: AsyncSession, date_from: dt.date, date_to: dt.date, start: dt.date | None,
                 prev_from: dt.date, prev_to: dt.date, state: str) -> tuple[SalesTrends, str]:
    cur = await sources.sales(session, date_from, date_to)
    prev = None
    if state != cov.NO_HISTORY:
        prev = await sources.sales(session, prev_from, prev_to)
        state = cov.comparison_state(start, prev_from, cur.revenue.bills, prev.revenue.bills)
    ok = state == cov.OK
    cn, ctx = await series.customer_bills(session, date_from, date_to)
    pn, ptx = await series.customer_bills(session, prev_from, prev_to) if prev else (0, money(0))
    avg = money(ctx / cn) if cn else None
    pavg = money(ptx / pn) if pn else None
    rv, pr = cur.revenue, prev.revenue if prev else None
    cat_total = money(sum((r.value for r in cur.by_category), Decimal(0)))
    rec = await sources.customer_receivable(session)
    return SalesTrends(
        net_sales=_money_figure(rv.taxable, pr.taxable if pr else None, ok),
        bills=_count_figure(rv.bills, pr.bills if pr else None, ok),
        average_bill=_money_figure(avg, pavg, ok),
        customer_bills=cn,
        items=_count_figure(cur.extra.pieces, prev.extra.pieces if prev else None, ok),
        weight_sold=sum((r.net_wt for r in cur.by_category), Decimal(0)).quantize(_W3),
        gross_sales=rv.subtotal,
        discount=_money_figure(rv.discount, pr.discount if pr else None, ok),
        discount_share_pct=cov.share_pct(rv.discount, rv.subtotal),
        previous_discount_share_pct=cov.share_pct(pr.discount, pr.subtotal) if ok else None,
        bill_total=rv.bill_total, exchange_applied=rv.exchange_applied,
        exchange_share_pct=cov.share_pct(rv.exchange_applied, rv.bill_total),
        money_collected=_money_figure(cur.extra.net_received, prev.extra.net_received if prev else None, ok),
        received=cur.extra.received, refunded=cur.extra.refunded, collections=cur.collections,
        daily=_days(cur, date_from, date_to, start),
        previous_daily=_days(prev, prev_from, prev_to, start) if ok else None,
        categories=_categories(cur, prev, ok),
        category_adjustment=money(rv.taxable - cat_total),
        to_collect=ToCollect(as_of=rec.as_of, receivable=rec.receivable, customers_owing=rec.customers_owing,
                             overdue=rec.overdue, overdue_bills=rec.overdue_bills),
    ), state


async def get_trends(session: AsyncSession, codes: set[str], date_from: dt.date, date_to: dt.date,
                     basis: str = cov.CUSTOM, refresh: bool = False) -> Trends:
    today = business_today()
    check_period(date_from, date_to, today)
    problem = cov.basis_error(date_from, date_to, basis)
    if problem:
        raise ValidationError(problem, details={"field": "basis"})
    can_sales = _has(codes, "sale:read")
    key = (can_sales, basis, date_from, date_to, today)
    hit = _cache.get(key)
    if hit and not refresh and hit[0] > time.monotonic():
        return hit[1]

    start = await series.records_start(session)
    weeks = cov.complete_weeks(start, today)
    prev_from, prev_to = cov.previous_period(date_from, date_to, basis)
    state = cov.comparison_state(start, prev_from)
    sales = None
    if can_sales:
        sales, state = await _sales(session, date_from, date_to, start, prev_from, prev_to, state)
    out = Trends(
        date_from=date_from, date_to=date_to, today=today, generated_at=dt.datetime.now(dt.timezone.utc),
        coverage=Coverage(records_start=start, days=(today - start).days + 1 if start else 0,
                          complete_weeks=weeks, early=weeks < cov.EARLY_WEEKS),
        comparison=Comparison(state=state, basis=basis, date_from=prev_from, date_to=prev_to, early=weeks < cov.EARLY_WEEKS),
        sales=sales)
    if len(_cache) >= _CACHE_MAX:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    _cache[key] = (time.monotonic() + CACHE_SECONDS, out)
    return out
