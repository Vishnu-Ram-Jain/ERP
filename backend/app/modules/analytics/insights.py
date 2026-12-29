"""Business analytics (ERP-DEV-098 Phase 5): Suggestions (Going well / Needs attention).
Specification: docs/ANALYTICS_MODULE.md §9 (owner approval 2026-12-29).

Every figure is read from the report that defines it (``sources``): net sales, bills, discount share,
margin and cost coverage, sold weight and its bills and pieces, bought and returned weight, overdue dues,
bills without a cost, a customer's last purchase. The only new arithmetic is the clear-change check on
per-bill rows that must add up exactly to the report's total (``variation``; otherwise the insight is
withheld and the screen says so, P1), the three parts of a sales change, the NA8 percentage and NA11's
"regular" and "other recorded activity". The stock lines are the Forecast tab's stock outlook, read from
its cache. Read-only: nothing is written. No LLM, no AI service: plain rules.

The result is computed once per business date for full access, kept for 5 minutes (process-local,
``cache``) and is internal: ``for_user`` builds a new response from it for each request, with only what
that user's permissions allow. The internal result is never returned."""
import datetime as dt
from collections import Counter
import logging
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ConflictError
from app.modules.analytics import coverage as cov
from app.modules.analytics import forecast, series, sources, variation
from app.modules.analytics.cache import TTLCache
from app.modules.analytics.schemas import (
    InactiveCustomer, InsightCard, InsightLine, Insights, InsightWaiting, InsightWindows, StockOutlook,
)
from app.modules.customers.financials import financials
from app.modules.reports.outstanding import BUCKETS
from app.modules.reports.service import REPAIR_GROUP      # Reports → Sales' Repair Services row (left out, P3)

log = logging.getLogger(__name__)

SALE, PROFIT, STOCK = "sale:read", "report:profit_loss", "inventory:read"
PURCHASE, RETURNS, CUSTOMER = "purchase:read", "purchase_return:read", "customer:read"
GOING_WELL, NEEDS_ATTENTION = "going_well", "needs_attention"
FACT, ESTIMATE = "fact", "estimate"
# The fixed order of the cards (and of the lines in a card).
ORDER = ("GW1", "GW2", "GW4", "NA1", "NA13", "NA6", "NA7", "NA8", "NA2a", "NA2b", "NA3", "NA4", "NA5", "NA9",
         "NA10", "NA11")
OVERDUE_31 = BUCKETS[2:5]             # 31–60, 61–90 and over 90 days overdue
_ZERO = Decimal(0)
_FINANCIALS_CHUNK = 500

_cache: "TTLCache[_Shared]" = TTLCache(cov.INSIGHTS_CACHE_SECONDS, max_entries=4)


def clear_cache() -> None:
    _cache.clear()


# ------------------------------------------------------------------ the internal shared result
@dataclass
class _Line:
    rule: str
    kind: str
    figures: dict
    needs: frozenset[str]
    rank: Decimal = _ZERO                # larger first, within the same rule


@dataclass
class _Card:
    column: str
    subject_kind: str
    subject: str
    lines: list[_Line] = field(default_factory=list)
    customers: list[dict] | None = None  # NA11 names (customer:read)


@dataclass
class _Waiting:
    key: str
    rules: list[str]
    needs_text: str
    available_from: dt.date | None
    needs: frozenset[str]


@dataclass
class _Shared:
    today: dt.date
    generated_at: dt.datetime
    records_start: dt.date | None
    windows: tuple[tuple[dt.date, dt.date], tuple[dt.date, dt.date]]
    months: list[tuple[dt.date, dt.date]]
    cards: dict[tuple[str, str, str], _Card] = field(default_factory=dict)
    waiting: list[_Waiting] = field(default_factory=list)
    withheld: list[frozenset[str]] = field(default_factory=list)

    def add(self, column: str, subject_kind: str, subject: str, line: _Line) -> _Card:
        card = self.cards.setdefault((column, subject_kind, subject), _Card(column, subject_kind, subject))
        card.lines.append(line)
        return card

    def withhold(self, what: str, needs: frozenset[str], reason: str = "did not add up to its report") -> None:
        log.warning("analytics insights: %s %s; it is not shown", what, reason)
        self.withheld.append(needs)


def _needs(*codes: str) -> frozenset[str]:
    return frozenset(codes)


def _adds_up(values: list[Decimal], report_total: Decimal) -> bool:
    return money(sum(values, _ZERO)) == report_total


# ------------------------------------------------------------------ comparisons (GW1, GW2, GW4, NA1, NA13, NA6, NA7)
def _categories(sh: _Shared, s0, s1, rows0, rows1, stock: StockOutlook | None) -> None:
    def by_label(report) -> dict[str, tuple[int, Decimal]]:
        """Reports → Sales ``by_category`` by category name (the rows it gives), Repair Services left out (P3)."""
        out: dict[str, tuple[int, Decimal]] = {}
        for r in report.by_category:
            if r.category != REPAIR_GROUP:
                n, v = out.get(r.category, (0, _ZERO))
                out[r.category] = (n + r.pieces, v + r.value)
        return out

    rep0, rep1 = by_label(s0), by_label(s1)
    per0: dict[str, list] = {}
    per1: dict[str, list] = {}
    for per, rows in ((per0, rows0), (per1, rows1)):
        for _, _, lab, n, v in rows:
            per.setdefault(lab, []).append((n, v))
    available = {r.category: r.available for r in stock.rows} if stock is not None else None

    def reconciled(rep, per, label) -> bool:
        got = per.get(label, [])
        pieces, value = rep.get(label, (0, _ZERO))
        return _adds_up([v for _, v in got], value) and sum(n for n, _ in got) == pieces

    for label in sorted(set(rep0) | set(rep1)):
        r0, r1 = rep0.get(label), rep1.get(label)
        k = label
        if r0 is None or r0[0] < cov.MIN_PIECES_TO_COMPARE:
            continue
        if r1 is None:                                   # sales before, none in the latest 4 weeks (fact)
            if per1.get(k) or not reconciled(rep0, per0, k):
                sh.withhold(f"category {label} (no recent sales)", _needs(SALE))
                continue
            line = _Line("NA1", FACT, {"no_sales": True, "value_earlier": r0[1], "pieces_earlier": r0[0]},
                         _needs(SALE), Decimal(100))
        else:
            if r1[0] < cov.MIN_PIECES_TO_COMPARE:
                continue
            pct = cov.change_pct(r1[1], r0[1])
            if pct is None or abs(pct) < cov.CATEGORY_CHANGE_PCT:
                continue
            if not (reconciled(rep0, per0, k) and reconciled(rep1, per1, k)):
                sh.withhold(f"category {label}", _needs(SALE))
                continue
            if not variation.total_change_is_clear([v for _, v in per0[k]], [v for _, v in per1[k]]):
                continue
            line = _Line("GW1" if pct > 0 else "NA1", FACT,
                         {"value_earlier": r0[1], "value_latest": r1[1], "pieces_earlier": r0[0],
                          "pieces_latest": r1[0], "change_pct": pct}, _needs(SALE), abs(pct))
        column = GOING_WELL if line.rule == "GW1" else NEEDS_ATTENTION
        sh.add(column, "category", label, line)
        if line.rule == "NA1" and available is not None and available.get(label) == 0:
            sh.add(column, "category", label, _Line("NA1", FACT, {"available": 0}, _needs(SALE, STOCK)))


async def _shop(session: AsyncSession, sh: _Shared, s0, s1, bills0, bills1) -> None:
    (e0, e1), (l0, l1) = sh.windows
    rv0, rv1 = s0.revenue, s1.revenue
    if rv0.bills < cov.MIN_BILLS_TO_COMPARE or rv1.bills < cov.MIN_BILLS_TO_COMPARE:
        return
    pct = cov.change_pct(rv1.taxable, rv0.taxable)
    if pct is not None and abs(pct) >= cov.SALES_CHANGE_PCT:
        if not all(_adds_up([b[1] for b in rows], rv.taxable) and len(rows) == rv.bills
                   for rows, rv in ((bills0, rv0), (bills1, rv1))):
            sh.withhold("net sales by bill", _needs(SALE))
        elif variation.total_change_is_clear([b[1] for b in bills0], [b[1] for b in bills1]):
            n0, c0 = await sources.customer_bills(session, e0, e1)
            n1, c1 = await sources.customer_bills(session, l0, l1)
            figures = {"net_earlier": rv0.taxable, "net_latest": rv1.taxable, "bills_earlier": rv0.bills,
                       "bills_latest": rv1.bills, "change_pct": pct,
                       **variation.sales_parts(rv0.taxable, rv1.taxable, n0, c0, n1, c1)}
            up = pct > 0
            sh.add(GOING_WELL if up else NEEDS_ATTENTION, "shop", "shop",
                   _Line("GW2" if up else "NA13", FACT, figures, _needs(SALE), abs(pct)))
    share0, share1 = cov.share_pct(rv0.discount, rv0.subtotal), cov.share_pct(rv1.discount, rv1.subtotal)
    if share0 is not None and share1 is not None and share1 - share0 >= cov.DISCOUNT_RISE_POINTS:
        if not all(_adds_up([b[2] for b in rows], rv.discount) and _adds_up([b[3] for b in rows], rv.subtotal)
                   for rows, rv in ((bills0, rv0), (bills1, rv1))):
            sh.withhold("discounts by bill", _needs(SALE))
        elif variation.ratio_change_is_clear([(b[2], b[3]) for b in bills0], [(b[2], b[3]) for b in bills1]):
            sh.add(NEEDS_ATTENTION, "shop", "shop", _Line("NA6", FACT, {
                "share_earlier": share0, "share_latest": share1, "points": share1 - share0,
                "discount_earlier": rv0.discount, "discount_latest": rv1.discount,
                "subtotal_earlier": rv0.subtotal, "subtotal_latest": rv1.subtotal}, _needs(SALE), share1 - share0))


async def _margin(session: AsyncSession, sh: _Shared, bills0, bills1) -> None:
    (e0, e1), (l0, l1) = sh.windows
    p0, p1 = await sources.profit(session, e0, e1), await sources.profit(session, l0, l1)
    cov0, cov1 = cov.share_pct(p0.known_net_sales, p0.net_sales), cov.share_pct(p1.known_net_sales, p1.net_sales)
    if (cov0 is None or cov1 is None or cov0 < cov.MARGIN_MIN_COVERAGE_PCT or cov1 < cov.MARGIN_MIN_COVERAGE_PCT
            or p0.known_bills < cov.MIN_KNOWN_COST_BILLS or p1.known_bills < cov.MIN_KNOWN_COST_BILLS
            or p0.gross_margin_pct is None or p1.gross_margin_pct is None):
        return
    points = p1.gross_margin_pct - p0.gross_margin_pct
    if abs(points) < cov.MARGIN_CHANGE_POINTS:
        return
    rows = []
    for p, bills in ((p0, bills0), (p1, bills1)):
        bad = {b.sale_id for b in p.incomplete}
        known = [b for b in bills if b[0] not in bad]
        if not (_adds_up([b[1] for b in known], p.known_net_sales) and _adds_up([b[4] for b in known], p.known_cost)
                and len(known) == p.known_bills):
            sh.withhold("margin by bill", _needs(PROFIT))
            return
        rows.append([(b[1] - b[4], b[1]) for b in known])
    if variation.ratio_change_is_clear(*rows):
        up = points > 0
        sh.add(GOING_WELL if up else NEEDS_ATTENTION, "shop", "shop", _Line("GW4" if up else "NA7", FACT, {
            "margin_earlier": p0.gross_margin_pct, "margin_latest": p1.gross_margin_pct, "points": points,
            "coverage_earlier": cov0, "coverage_latest": cov1, "known_bills_earlier": p0.known_bills,
            "known_bills_latest": p1.known_bills}, _needs(PROFIT), abs(points)))


# ------------------------------------------------------------------ NA8: bought more than sold
async def _bought(session: AsyncSession, sh: _Shared) -> None:
    lines = []
    for a, b in sh.months:                       # oldest first; stop at the first month that does not qualify
        pr = await sources.purchases_and_returns(session, a, b)
        bought = pr.totals.gross_wt
        returned = pr.returns.totals.gross_wt if pr.returns is not None else _ZERO
        st = await sources.sale_totals(session, a, b)
        if st.bills < cov.BOUGHT_MIN_BILLS or st.items < cov.BOUGHT_MIN_PIECES or st.gross_wt <= 0:
            return
        pct = variation.bought_over_sold_pct(bought, returned, st.gross_wt)
        if pct is None or pct <= cov.BOUGHT_OVER_SOLD_PCT:
            return
        lines.append((pct, {"month": a.strftime("%Y-%m"), "bought": bought, "returned": returned,
                            "net_bought": bought - returned, "sold": st.gross_wt, "over_pct": pct,
                            "bills": st.bills, "pieces": st.items}))
    if not lines:
        return
    rank = min(p for p, _ in lines)
    for _, figures in lines:
        sh.add(NEEDS_ATTENTION, "purchases", "purchases", _Line("NA8", FACT, figures, _needs(PURCHASE, RETURNS), rank))


def _drop_duplicated_names(sh: _Shared, sales_names: list[list[str]], stock_names: list[str]) -> None:
    """Option A (owner 2026-12-29): category names are not unique, and the Sales report and the stock outlook give
    one row per category (id), so two categories can share a name. Cards are keyed by name, so a name on more than
    one row of either window's Sales report or of the stock outlook gets no category or stock card (never two
    categories combined); the P1 warning tells those who may see the cards."""
    def repeated(names: list[str]) -> set[str]:
        return {n for n, c in Counter(names).items() if c > 1}
    sale_dup = set().union(*(repeated(n) for n in sales_names))
    stock_dup = repeated(stock_names)
    for key in [k for k in sh.cards if k[1] == "category" and k[2] in sale_dup | stock_dup]:
        for line in sh.cards.pop(key).lines:
            sh.withheld.append(line.needs)
    reason = "is the name of more than one category"
    for name in sorted(sale_dup):
        sh.withhold(f"category {name!r}", _needs(SALE), reason)
    for name in sorted(stock_dup):
        sh.withhold(f"category {name!r} (stock)", _needs(STOCK), reason)


# ------------------------------------------------------------------ the stock outlook (NA2a–NA5)
def _stock(sh: _Shared, stock: StockOutlook) -> None:
    needs = _needs(STOCK)
    for r in stock.rows:
        def add(rule, kind, figures, rank):
            sh.add(NEEDS_ATTENTION, "category", r.category, _Line(rule, kind, figures, needs, rank))
        if r.may_run_out and r.available > 0 and stock.state == "ready":
            add("NA2a", ESTIMATE, {"available": r.available, "reserved": r.reserved, "days_of_cover": r.days_of_cover,
                                   "per_week": r.per_week, "needed_for_target": r.needed_for_target,
                                   "cover_target_days": stock.cover_target_days},
                Decimal(stock.cover_target_days) - (r.days_of_cover or _ZERO))
        if r.available == 0 and r.pace == "ok":
            add("NA2b", FACT, {"available": 0, "in_stock": r.in_stock, "reserved": r.reserved, "per_week": r.per_week},
                r.per_week)
        if r.slow_share_high:
            add("NA3", FACT, {"slow_pieces": r.slow_pieces, "available": r.available, "slow_share_pct": r.slow_share_pct,
                              "slow_moving_days": stock.slow_moving_days}, r.slow_share_pct or _ZERO)
        if r.no_recent_sale and r.available > 0:
            add("NA4", FACT, {"last_sale": r.last_sale, "available": r.available,
                              "slow_moving_days": stock.slow_moving_days}, Decimal(r.available))
        if r.slow_to_clear:
            add("NA5", ESTIMATE, {"days_of_cover": r.days_of_cover, "available": r.available, "per_week": r.per_week},
                r.days_of_cover or _ZERO)


def _stock_waiting(sh: _Shared, stock: StockOutlook | None) -> None:
    start, needs = sh.records_start, _needs(STOCK)
    if stock is None or stock.state == "waiting":
        sh.waiting.append(_Waiting("stock_none_left", ["NA2b"], f"{forecast.COVER_MIN_WEEKS} complete weeks",
                                   forecast.weeks_date(start, forecast.COVER_MIN_WEEKS), needs))
    if stock is None or stock.state != "ready":
        sh.waiting.append(_Waiting("stock_running_low", ["NA2a"], f"{forecast.COVER_READY_WEEKS} complete weeks",
                                   forecast.weeks_date(start, forecast.COVER_READY_WEEKS), needs))
    if stock is None or not stock.slow_ready:
        days = stock.slow_moving_days if stock is not None else None
        sh.waiting.append(_Waiting("stock_slow", ["NA3", "NA4", "NA5"],
                                   f"{days} days of records" if days else "the slow-moving days of records",
                                   stock.slow_ready_from if stock is not None else None, needs))


# ------------------------------------------------------------------ current position (NA9, NA10, NA11)
async def _dues(session: AsyncSession, sh: _Shared, refresh: bool) -> None:
    rec = await sources.customer_receivable(session, refresh)
    rows = [b for b in rec.ageing if b.bucket in OVERDUE_31]
    value = money(sum((b.value for b in rows), _ZERO))
    if value > 0:
        over90 = next((b for b in rows if b.bucket == OVERDUE_31[-1]), None)
        sh.add(NEEDS_ATTENTION, "dues", "dues", _Line("NA9", FACT, {
            "bills": sum(b.count for b in rows), "value": value, "as_of": rec.as_of,
            "over_90_bills": over90.count if over90 else 0, "over_90_value": over90.value if over90 else _ZERO},
            _needs(SALE), value))


async def _missing_costs(session: AsyncSession, sh: _Shared) -> None:
    yesterday = sh.today - dt.timedelta(days=1)
    a = max(sh.records_start, yesterday - dt.timedelta(days=cov.NO_COST_DAYS - 1))
    p = await sources.profit(session, a, yesterday)
    if p.incomplete_bills >= 1:
        sh.add(NEEDS_ATTENTION, "costs", "costs", _Line("NA10", FACT, {
            "date_from": a, "date_to": yesterday, "incomplete_bills": p.incomplete_bills,
            "incomplete_items": len(p.incomplete_items), "incomplete_net_sales": p.incomplete_net_sales,
            "bills": p.bills, "net_sales": p.net_sales}, _needs(PROFIT), Decimal(p.incomplete_bills)))


async def _inactive(session: AsyncSession, sh: _Shared) -> None:
    cutoff = sh.today - dt.timedelta(days=cov.INACTIVE_DAYS)       # latest activity on or before this day
    candidates = await series.inactive_candidates(session, cutoff)
    if not candidates:
        return
    ids = sorted(candidates)
    other: dict[int, dt.date] = {}
    fin: dict[int, dict] = {}
    for i in range(0, len(ids), _FINANCIALS_CHUNK):
        other.update(await series.latest_other_activity(session, ids[i:i + _FINANCIALS_CHUNK]))
    left = [c for c in ids if other.get(c) is None or other[c] <= cutoff]
    for i in range(0, len(left), _FINANCIALS_CHUNK):
        fin.update(await financials(session, left[i:i + _FINANCIALS_CHUNK]))
    customer_bills = await series.customer_bill_count(session, sh.records_start, sh.today) if left else 0
    rows = []
    for c in left:
        last = fin.get(c, {}).get("last_purchase_date")
        if last != candidates[c]:                 # Customers' own last purchase must be the pre-filter's
            sh.withhold(f"customer {c} last purchase", _needs(SALE))
            continue
        if cov.is_shared_record(fin[c]["no_of_sales"], customer_bills):
            continue                              # the walk-in record
        rows.append((max(last, other.get(c, last)), last, c))
    if not rows:
        return
    rows.sort()                                   # oldest activity first
    names = await series.customer_names(session, [c for _, _, c in rows[:cov.INACTIVE_MAX_NAMES]])
    card = sh.add(NEEDS_ATTENTION, "customers", "customers", _Line("NA11", FACT, {
        "customers": len(rows), "inactive_days": cov.INACTIVE_DAYS}, _needs(SALE), Decimal(len(rows))))
    card.customers = [{"customer_id": c, "name": names.get(c, ("", ""))[0], "code": names.get(c, ("", ""))[1],
                       "last_purchase": last, "last_activity": act} for act, last, c in rows]


# ------------------------------------------------------------------ assembly
async def _compute(session: AsyncSession, today: dt.date, refresh: bool) -> _Shared:
    start = await series.records_start(session)
    sh = _Shared(today=today, generated_at=dt.datetime.now(dt.timezone.utc), records_start=start,
                 windows=cov.insight_windows(today), months=cov.last_complete_months(today, cov.BOUGHT_MONTHS))
    weeks_from = forecast.weeks_date(start, cov.INSIGHT_MIN_WEEKS)
    if start is None:
        for key, rules, text, needs in (
                ("comparisons", ["GW1", "GW2", "NA1", "NA13", "NA6"], "8 complete weeks", _needs(SALE)),
                ("margin", ["GW4", "NA7"], "8 complete weeks", _needs(PROFIT)),
                ("bought", ["NA8"], "2 complete months", _needs(PURCHASE, RETURNS)),
                ("missing_costs", ["NA10"], "1 complete day", _needs(PROFIT)),
                ("inactive", ["NA11"], f"{cov.INACTIVE_MIN_RECORD_DAYS} days of records", _needs(SALE))):
            sh.waiting.append(_Waiting(key, rules, text, None, needs))
        _stock_waiting(sh, None)
        await _dues(session, sh, refresh)
        return sh

    stock = None
    try:
        stock = (await forecast.get_forecast(session, {"*"}, refresh)).stock
    except ConflictError:                         # the Forecast tab's own reconciliation failed (P1)
        sh.withhold("stock outlook", _needs(STOCK))
    if stock is not None:
        _stock(sh, stock)
    _stock_waiting(sh, stock)

    sales_names: list[list[str]] = []
    if cov.complete_weeks(start, today) >= cov.INSIGHT_MIN_WEEKS:
        (e0, e1), (l0, l1) = sh.windows
        s0, s1 = await sources.sales(session, e0, e1), await sources.sales(session, l0, l1)
        sales_names = [[r.category for r in s.by_category if r.category != REPAIR_GROUP] for s in (s0, s1)]
        bills0, bills1 = await series.bill_values(session, e0, e1), await series.bill_values(session, l0, l1)
        _categories(sh, s0, s1, await series.bill_category_values(session, e0, e1),
                    await series.bill_category_values(session, l0, l1), stock)
        await _shop(session, sh, s0, s1, bills0, bills1)
        await _margin(session, sh, bills0, bills1)
    else:
        sh.waiting.append(_Waiting("comparisons", ["GW1", "GW2", "NA1", "NA13", "NA6"],
                                   f"{cov.INSIGHT_MIN_WEEKS} complete weeks", weeks_from, _needs(SALE)))
        sh.waiting.append(_Waiting("margin", ["GW4", "NA7"], f"{cov.INSIGHT_MIN_WEEKS} complete weeks", weeks_from,
                                   _needs(PROFIT)))
    _drop_duplicated_names(sh, sales_names, [r.category for r in stock.rows] if stock is not None else [])

    if cov.complete_months(start, today) >= cov.BOUGHT_MONTHS:
        await _bought(session, sh)
    else:
        sh.waiting.append(_Waiting("bought", ["NA8"], f"{cov.BOUGHT_MONTHS} complete months",
                                   forecast.months_date(start, cov.BOUGHT_MONTHS), _needs(PURCHASE, RETURNS)))

    await _dues(session, sh, refresh)

    if today - dt.timedelta(days=1) >= start:
        await _missing_costs(session, sh)
    else:
        sh.waiting.append(_Waiting("missing_costs", ["NA10"], "1 complete day", start + dt.timedelta(days=1),
                                   _needs(PROFIT)))

    if (today - start).days >= cov.INACTIVE_MIN_RECORD_DAYS:
        await _inactive(session, sh)
    else:
        sh.waiting.append(_Waiting("inactive", ["NA11"], f"{cov.INACTIVE_MIN_RECORD_DAYS} days of records",
                                   start + dt.timedelta(days=cov.INACTIVE_MIN_RECORD_DAYS), _needs(SALE)))
    return sh


def _has(codes: set[str], needs: frozenset[str]) -> bool:
    return "*" in codes or needs <= codes


def _order(rule: str) -> int:
    return ORDER.index(rule)


def for_user(sh: _Shared, codes: set[str]) -> Insights:
    """A new response from the shared result with only what ``codes`` allow (server-side filtering). The
    counts the screen shows are the lengths of these lists, so they follow the same filtering."""
    cards: dict[str, list[tuple]] = {GOING_WELL: [], NEEDS_ATTENTION: []}
    for card in sh.cards.values():
        lines = sorted((ln for ln in card.lines if _has(codes, ln.needs)), key=lambda ln: (_order(ln.rule), -ln.rank))
        if not lines:
            continue
        customers, more = None, 0
        if card.customers is not None and _has(codes, _needs(CUSTOMER)):
            customers = [InactiveCustomer(**c) for c in card.customers[:cov.INACTIVE_MAX_NAMES]]
            more = len(card.customers) - len(customers)
        out = InsightCard(key=f"{card.column}:{card.subject_kind}:{card.subject}", column=card.column,
                          rule=lines[0].rule, subject=card.subject,
                          lines=[InsightLine(rule=ln.rule, kind=ln.kind, figures=dict(ln.figures)) for ln in lines],
                          customers=customers, more_customers=more)
        cards[card.column].append(((_order(lines[0].rule), -lines[0].rank, card.subject), out))
    (e0, e1), (l0, l1) = sh.windows
    return Insights(
        today=sh.today, generated_at=sh.generated_at, records_start=sh.records_start,
        windows=InsightWindows(earlier_from=e0, earlier_to=e1, latest_from=l0, latest_to=l1),
        months=[a.strftime("%Y-%m") for a, _ in sh.months],
        going_well=[c for _, c in sorted(cards[GOING_WELL], key=lambda x: x[0])],
        needs_attention=[c for _, c in sorted(cards[NEEDS_ATTENTION], key=lambda x: x[0])],
        waiting=[InsightWaiting(key=w.key, rules=list(w.rules), needs=w.needs_text, available_from=w.available_from)
                 for w in sh.waiting if _has(codes, w.needs)],
        withheld=any(_has(codes, n) for n in sh.withheld))


async def get_insights(session: AsyncSession, codes: set[str], refresh: bool = False) -> Insights:
    today = business_today()
    shared = await _cache.get(today, lambda: _compute(session, today, refresh), refresh)
    return for_user(shared, codes)
