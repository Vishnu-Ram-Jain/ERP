"""Business analytics (ERP-DEV-098), Business Trends: the period's figures, compared with the
period before only when the history supports it. Specification: docs/ANALYTICS_MODULE.md §3–§4.

Every money figure is passed through from Reports (``sources``); this module only compares,
divides for shares and averages, and labels. Read-only: nothing is written."""
import datetime as dt
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.analytics import coverage as cov
from app.modules.analytics import series, sources
from app.modules.analytics.cache import TTLCache
from app.modules.analytics.schemas import (
    CategoryRow, Comparison, Coverage, CountFigure, CustomerTrends, DayPoint, DealerShare, DealersOwed, MoneyFigure,
    MonthWeight, ProfitMonth, ProfitTrends, PurchaseTrends, RateEffect, RateEffectRow, RateHistory, SalesTrends, SellThrough, SharedRecord,
    StockCost, StockTrends, ToCollect, TopCustomer, Trends, WeekPieces,
)
from app.modules.dashboard.schemas import RatePoint
from app.modules.dashboard.service import check_period
from app.modules.inventory.service import can_view_cost
from app.modules.reports.schemas import SalesReport

CACHE_SECONDS = 300             # ANALYTICS_MODULE §6.2; Refresh computes again (process-local, ``cache``)
_CACHE_MAX = 128
_cache: TTLCache[Trends] = TTLCache(CACHE_SECONDS, _CACHE_MAX)
_W3 = Decimal("0.001")


def clear_cache() -> None:
    _cache.clear()
    sources.clear_cache()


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
                 prev_from: dt.date, prev_to: dt.date, state: str, refresh: bool = False) -> tuple[SalesTrends, str]:
    cur = await sources.sales(session, date_from, date_to)
    prev = None
    if state != cov.NO_HISTORY:
        prev = await sources.sales(session, prev_from, prev_to)
        state = cov.comparison_state(start, prev_from, cur.revenue.bills, prev.revenue.bills)
    ok = state == cov.OK
    cn, ctx = await sources.customer_bills(session, date_from, date_to)
    pn, ptx = await sources.customer_bills(session, prev_from, prev_to) if prev else (0, money(0))
    avg = money(ctx / cn) if cn else None
    pavg = money(ptx / pn) if pn else None
    rv, pr = cur.revenue, prev.revenue if prev else None
    cat_total = money(sum((r.value for r in cur.by_category), Decimal(0)))
    rec = await sources.customer_receivable(session, refresh)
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


async def _purchases(session: AsyncSession, date_from: dt.date, date_to: dt.date, can_dealer: bool,
                     can_sales: bool) -> PurchaseTrends:
    """P1–P3. Every figure is Reports → Purchase's own, except the monthly weights (P3)."""
    rep = await sources.purchases(session, date_from, date_to)
    t = rep.totals
    by_dealer = [DealerShare(dealer_id=r.dealer_id, dealer=r.dealer, purchases=r.purchases, gross_wt=r.gross_wt,
                             gross_value=r.gross_value, share_pct=cov.share_pct(r.gross_value, t.gross_value))
                 for r in sorted(rep.by_dealer, key=lambda r: (-r.gross_value, -r.gross_wt, r.dealer))]
    months, unreconciled = None, False
    if can_sales:
        bought = await sources.bought_by_month(session, date_from, date_to, t.gross_wt)
        sold = await sources.sold_by_month(session, date_from, date_to)
        if bought is not None and sold is not None:   # either does not add up to its report: not shown
            months, d = [], date_from.replace(day=1)
            while d <= date_to:
                k = d.strftime("%Y-%m")
                months.append(MonthWeight(month=k, bought_wt=bought.get(k, Decimal(0)).quantize(_W3),
                                          sold_wt=sold.get(k, Decimal(0)).quantize(_W3)))
                d = (d.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        else:
            unreconciled = True
    return PurchaseTrends(purchases=t.count, gross_value=t.gross_value, gross_wt=t.gross_wt, pure_wt=t.pure_wt,
                          earlier_calculation=t.earlier_calculation, by_dealer=by_dealer if can_dealer else None,
                          bought_vs_sold=months, bought_vs_sold_unreconciled=unreconciled)


async def _dealers_owed(session: AsyncSession) -> DealersOwed:
    rep = await sources.dealer_owed(session)
    return DealersOwed(as_of=rep.as_of, dealers=rep.dealers, money_payable=rep.money_payable,
                       money_receivable=rep.money_receivable, metal_payable=rep.metal_payable,
                       metal_receivable=rep.metal_receivable)


async def _rate_effect(session: AsyncSession, today: dt.date) -> RateEffect:
    """K5, indicative only. A purity counts only with a rate on both days; the rest are left out."""
    then = today - dt.timedelta(days=cov.RATE_EFFECT_DAYS)
    now_rates = {r.purity_id: r for r in await sources.rates_on(session, today) if r.rate_per_gram is not None}
    then_rates = {r.purity_id: r for r in await sources.rates_on(session, then) if r.rate_per_gram is not None}
    rows, left_out = [], 0
    for purity_id, pieces, net in await series.stock_weight_by_purity(session):
        if purity_id in now_rates and purity_id in then_rates:
            a, b = then_rates[purity_id].rate_per_gram, now_rates[purity_id].rate_per_gram
            rows.append(RateEffectRow(purity_id=purity_id, purity=now_rates[purity_id].purity_label, pieces=pieces, net_wt=net,
                                      rate_then=a, rate_now=b, effect=money(net * (b - a))))
        else:
            left_out += pieces
    first = await series.first_rate_date(session)
    ready_on = first + dt.timedelta(days=cov.RATE_EFFECT_DAYS) if first else None
    return RateEffect(state="ok" if rows else "waiting", rate_date=today, then_date=then,
                      available_from=ready_on if ready_on and ready_on > today else None, rows=rows,
                      total=money(sum((r.effect for r in rows), Decimal(0))) if rows else None,
                      left_out_pieces=left_out)


async def _stock(session: AsyncSession, codes: set[str], date_from: dt.date, date_to: dt.date, today: dt.date,
                 start: dt.date | None, can_sales: bool, can_rates: bool) -> StockTrends:
    """K1–K3, K5, K6. K1 and K2 are Reports → Stock's own figures."""
    rep = await sources.stock_now(session, codes)
    s = rep.summary
    cost = None
    if can_view_cost(codes) and s.known_value is not None:
        cost = StockCost(known_value=s.known_value, known_pieces=s.known_value_pieces,
                         unknown_cost_pieces=s.unknown_cost_pieces,
                         coverage_pct=cov.share_pct(Decimal(s.known_value_pieces), Decimal(s.pieces)))
    sell = None
    if can_sales:
        wf, days = cov.sell_window(start, today)
        sold = await sources.pieces_sold(session, wf, today) if start else 0
        sell = SellThrough(window_from=wf, window_to=today, days=days, sold=sold, in_stock=s.pieces,
                           pct=cov.share_pct(Decimal(sold), Decimal(sold + s.pieces)),
                           early=days < cov.SELL_WINDOW_DAYS)
    tagged, sold_days = await series.pieces_by_day(session, date_from, date_to)

    def count(by_day: dict[dt.date, int], a: dt.date, b: dt.date) -> int:
        return sum(n for d, n in by_day.items() if a <= d <= b)
    return StockTrends(
        as_of=rep.as_of, pieces=s.pieces, gross_wt=s.gross_wt, net_wt=s.net_wt, cost=cost, ageing=rep.ageing,
        tagged_by_records_start=await series.tagged_by(session, start) if start else 0,
        sell_through=sell, rate_effect=await _rate_effect(session, today) if can_rates else None,
        pieces_by_week=[WeekPieces(date_from=a, date_to=b, tagged=count(tagged, a, b), sold=count(sold_days, a, b))
                        for a, b in cov.week_spans(date_from, date_to)])


async def _customers(session: AsyncSession, date_from: dt.date, date_to: dt.date, today: dt.date,
                     start: dt.date | None) -> CustomerTrends:
    """C1–C3 and the walk-in check (a record is flagged, never excluded: owner 2026-12-27)."""
    rows = await series.customer_totals(session, date_from, date_to)
    bills = sum(r[3] for r in rows)
    net = money(sum((r[4] for r in rows), Decimal(0)))
    first = sum(1 for r in rows if r[5] >= date_from)
    top = rows[:cov.TOP_CUSTOMERS]
    busiest = max(rows, key=lambda r: (r[3], r[4]), default=None)
    shared = None
    if busiest and cov.is_shared_record(busiest[3], bills):
        shared = SharedRecord(customer_id=busiest[0], name=busiest[1], code=busiest[2], bills=busiest[3],
                              share_pct=cov.share_pct(Decimal(busiest[3]), Decimal(bills)))
    return CustomerTrends(
        buying=len(rows), first_in_silvix=first, returning=len(rows) - first,
        first_early=cov.complete_months(start, today) < cov.FIRST_READY_MONTHS,
        customer_bills=bills, customer_net_sales=net,
        top=[TopCustomer(customer_id=r[0], name=r[1], code=r[2], bills=r[3], net_sales=r[4]) for r in top],
        top_share_pct=cov.share_pct(money(sum((r[4] for r in top), Decimal(0))), net), shared_record=shared)


async def _silver_rate(session: AsyncSession, date_from: dt.date, date_to: dt.date, today: dt.date
                       ) -> RateHistory | None:
    """R1: the base purity's rates as set (Silver Rate history); days without a rate stay gaps."""
    base = next((r for r in await sources.rates_on(session, today) if r.is_base), None)
    if base is None:
        return None
    points = sorted({r.rate_date: r.rate_per_gram for r in await sources.rate_history(
        session, base.purity_id, date_from, date_to) if r.rate_per_gram is not None}.items())
    days = (date_to - date_from).days + 1
    return RateHistory(purity=base.purity_label, points=[RatePoint(date=d, rate=v) for d, v in points],
                       days=days, days_without_rate=days - len(points))


async def _profit(session: AsyncSession, date_from: dt.date, date_to: dt.date, today: dt.date,
                  start: dt.date | None, prev_from: dt.date, prev_to: dt.date, state: str,
                  can_expenses: bool) -> ProfitTrends:
    """G1–G7 from Reports → Profit & Loss, under the profit display rule (§3.3)."""
    pl = await sources.profit(session, date_from, date_to)
    coverage = cov.share_pct(pl.known_net_sales, pl.net_sales)
    hidden = coverage is not None and coverage < cov.MARGIN_MIN_COVERAGE_PCT
    previous = None
    if state == cov.OK and pl.is_complete:          # an incomplete profit is never compared
        prev = await sources.profit(session, prev_from, prev_to)
        if prev.is_complete and cov.comparison_state(start, prev_from, pl.bills, prev.bills) == cov.OK:
            previous = prev.gross_profit
    return ProfitTrends(
        bills=pl.bills, net_sales=pl.net_sales, known_bills=pl.known_bills, known_net_sales=pl.known_net_sales,
        known_cost=pl.known_cost, coverage_pct=coverage,
        gross_profit=_money_figure(pl.gross_profit, previous, previous is not None),
        gross_margin_pct=None if hidden else pl.gross_margin_pct, margin_hidden=hidden,
        incomplete_bills=pl.incomplete_bills, incomplete_net_sales=pl.incomplete_net_sales,
        is_complete=pl.is_complete, expenses=pl.expenses, scheme_costs=pl.scheme_costs,
        net_profit=pl.net_profit if pl.is_complete else None, by_category=pl.by_category,
        by_month=[ProfitMonth(**m.model_dump(), partial=cov.month_is_partial(m.month, date_from, date_to))
                  for m in pl.by_month],
        months_early=cov.complete_months(start, today) < cov.MONTHLY_READY_MONTHS,
        expenses_by_category=pl.expenses_by_category if can_expenses else None)


async def get_trends(session: AsyncSession, codes: set[str], date_from: dt.date, date_to: dt.date,
                     basis: str = cov.CUSTOM, refresh: bool = False) -> Trends:
    today = business_today()
    check_period(date_from, date_to, today)
    problem = cov.basis_error(date_from, date_to, basis)
    if problem:
        raise ValidationError(problem, details={"field": "basis"})
    can_sales = _has(codes, "sale:read")
    can_purchase = _has(codes, "purchase:read")
    can_dealer = _has(codes, "dealer:read")
    can_dt = _has(codes, "dealer_transaction:read")
    can_stock = _has(codes, "inventory:read")
    can_rates = _has(codes, "metal_rate:read") or _has(codes, "metal_rate:manage")
    can_profit = _has(codes, "report:profit_loss")
    can_expenses = _has(codes, "expense:read")
    flags = (can_sales, can_purchase, can_dealer, can_dt, can_stock, can_view_cost(codes), can_rates, can_profit,
             can_expenses)
    key = (flags, basis, date_from, date_to, today)
    return await _cache.get(key, lambda: _compute(session, codes, date_from, date_to, basis, today, refresh, can_sales,
                                                  can_purchase, can_dealer, can_dt, can_stock, can_rates, can_profit,
                                                  can_expenses), refresh)


async def _compute(session: AsyncSession, codes: set[str], date_from: dt.date, date_to: dt.date, basis: str,
                   today: dt.date, refresh: bool, can_sales: bool, can_purchase: bool, can_dealer: bool, can_dt: bool,
                   can_stock: bool, can_rates: bool, can_profit: bool, can_expenses: bool) -> Trends:
    start = await series.records_start(session)
    weeks = cov.complete_weeks(start, today)
    prev_from, prev_to = cov.previous_period(date_from, date_to, basis)
    state = cov.comparison_state(start, prev_from)
    sales = None
    if can_sales:
        sales, state = await _sales(session, date_from, date_to, start, prev_from, prev_to, state, refresh)
    out = Trends(
        date_from=date_from, date_to=date_to, today=today, generated_at=dt.datetime.now(dt.timezone.utc),
        coverage=Coverage(records_start=start, days=(today - start).days + 1 if start else 0,
                          complete_weeks=weeks, early=weeks < cov.EARLY_WEEKS),
        comparison=Comparison(state=state, basis=basis, date_from=prev_from, date_to=prev_to, early=weeks < cov.EARLY_WEEKS),
        sales=sales,
        purchases=await _purchases(session, date_from, date_to, can_dealer, can_sales) if can_purchase else None,
        dealers_owed=await _dealers_owed(session) if can_dt else None,
        stock=await _stock(session, codes, date_from, date_to, today, start, can_sales, can_rates)
        if can_stock else None,
        customers=await _customers(session, date_from, date_to, today, start) if can_sales else None,
        silver_rate=await _silver_rate(session, date_from, date_to, today) if can_rates else None,
        profit=await _profit(session, date_from, date_to, today, start, prev_from, prev_to, state, can_expenses)
        if can_profit else None)
    return out
