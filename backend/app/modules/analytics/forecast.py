"""Business analytics (ERP-DEV-098 Phase 4), Forecast & Suggestions. Specification:
docs/ANALYTICS_MODULE.md §5 (eligibility, confidence) and §3.2 K4.

Plain Python and ``Decimal``: no ML library, no AI service, no LLM producing numbers. Only complete
days up to yesterday and complete Monday–Sunday weeks (IST) are used; today and the partial go-live
week are left out. Read-only: nothing is written. The silver rate is not forecast.

Owner decisions 2026-12-28: Holt weights are fixed (α 0.3, β 0.1); category demand is shown in
pieces, with its ₹ share alongside; the stock-cover target is 30 days and a piece held 90 days without a
recorded sale is slow-moving (both configurable: ``ANALYTICS_COVER_TARGET_DAYS``,
``ANALYTICS_SLOW_MOVING_DAYS``)."""
import datetime as dt
import time
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.config import get_settings
from app.core.exceptions import ConflictError
from app.modules.analytics import coverage as cov
from app.modules.analytics import series, sources
from app.modules.analytics.sources import NOT_RECONCILED
from app.modules.branches import service as branches
from app.modules.analytics.schemas import (
    CategoryDemand, CoverRow, DayEstimate, Forecast, MonthEstimate, NextDays, NextMonths, NextWeeks, Quality, Range,
    SeasonFactor, StockOutlook, Waiting, WeekEstimate, WeekPoint,
)

# ---------------------------------------------------------------- parameters (§5.1, §5.2, §8)
ALPHA = Decimal("0.3")              # Holt level weight (owner 2026-12-28)
BETA = Decimal("0.1")               # Holt trend weight (owner 2026-12-28)
Z80 = Decimal("1.28")               # estimate ± 1.28 × RMSE: a 10th–90th percentile range
PERCENTILE_MIN_ERRORS = 20          # from this many backtest errors, the empirical percentiles are used
BACKTEST_MIN = 4                    # an estimate needs at least 4 backtest origins
ORIGINS_MAX = 24                    # at most 24 rolling origins: the older ones choose, the newer ones test
SELECT_MIN, EVAL_MIN, EVAL_MAX = 4, 4, 12   # a method is compared only with ≥ 4 + ≥ 4 origins; ≤ 12 tested
DAILY_WEEKS = 8                     # 7-day estimate: weekday average of the last 8 complete weeks
DAILY_FIT_MIN = 4                   # ... a backtest fit needs at least 4 earlier weeks
BASELINE_WEEKS = 4                  # baseline: the last 4 same weekdays / the last 4 weeks
WEEKLY_MIN = 12                     # 4-week estimate: 12 complete weeks (8 to fit, 4 to test)
HOLT_FIT_MIN = 8
HORIZON_WEEKS = 4
MONTHLY_LOW, MONTHLY_MEDIUM = 6, 12  # 1–3-month estimate: Low from 6 complete months, Medium from 12
MONTH_FIT_MIN = 3
BASELINE_MONTHS = 3
HORIZON_MONTHS = 3
SEASON_MONTHS = 24                  # month-of-year factors: each month seen twice
CATEGORY_WEEKS, CATEGORY_MIN_PIECES = 12, 30
HIGH_WEEKS = 26                     # High needs 26 complete weeks ...
HIGH_WAPE, MEDIUM_WAPE, LOW_WAPE = Decimal(15), Decimal(30), Decimal(50)
HIGH_INSIDE_PCT = Decimal(70)       # ... and 70 % of ≥ 10 held-out estimates inside their range
HIGH_TESTED_MIN = 10
MEDIUM_INSIDE_PCT, MEDIUM_TESTED_MIN = Decimal(50), 4   # Medium: ≥ 50 % of ≥ 4 held-out estimates inside
COVER_MIN_WEEKS, COVER_READY_WEEKS, COVER_MAX_WEEKS = 4, 12, 12   # K4: N = min(12, complete weeks)
COVER_MIN_PIECES = 10               # K4 needs ≥ 10 pieces sold (under 10 the pace is ±30 %)
CLEAR_DAYS_MAX = Decimal(182)       # "may stay unsold": more than 26 weeks to clear the available stock ...
SLOW_SHARE_PCT = Decimal(30)        # ... or more than this share of it slow-moving, or no sale for the slow-moving days
PRIOR_ERRORS_MIN = 3                # a backtest estimate is checked against a range built from ≥ 3 earlier errors
# The cover target (30 days) and the slow-moving days (90) are settings (owner 2026-12-28), read per call.
WEEKLY_CHART_WEEKS = 26

HIGH, MEDIUM, LOW, WITHHELD = "high", "medium", "low", "withheld"
_RANK = {WITHHELD: 0, LOW: 1, MEDIUM: 2, HIGH: 3}
WEEKDAY, HOLT, BASELINE = "weekday_average", "holt", "baseline"
HOLDOUT, BASELINE_ONLY = "holdout", "baseline_only"
_Q2 = Decimal("0.01")
_ZERO = Decimal(0)

CACHE_SECONDS = 300
_cache: dict[tuple, tuple[float, Forecast]] = {}


def clear_cache() -> None:
    _cache.clear()


def _q(v: Decimal) -> Decimal:
    return v.quantize(_Q2, rounding=ROUND_HALF_UP)


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _mean(xs: list[Decimal]) -> Decimal:
    return sum(xs, _ZERO) / len(xs) if xs else _ZERO


# ---------------------------------------------------------------- availability dates (§4)
def first_monday(records_start: dt.date) -> dt.date:
    return records_start + dt.timedelta(days=(7 - records_start.weekday()) % 7)


def weeks_date(records_start: dt.date | None, weeks: int) -> dt.date | None:
    """The first day on which ``weeks`` complete weeks exist (as of yesterday)."""
    return first_monday(records_start) + dt.timedelta(weeks=weeks) if records_start else None


def _add_months(d: dt.date, months: int) -> dt.date:
    """The 1st of the month ``months`` after ``d``'s month."""
    k = d.year * 12 + d.month - 1 + months
    return dt.date(k // 12, k % 12 + 1, 1)


def first_month(records_start: dt.date) -> dt.date:
    """The 1st of the first calendar month lying wholly on or after the first bill."""
    return records_start if records_start.day == 1 else _add_months(records_start, 1)


def months_date(records_start: dt.date | None, months: int) -> dt.date | None:
    """The first day on which ``months`` complete calendar months exist."""
    return _add_months(first_month(records_start), months) if records_start else None


# ---------------------------------------------------------------- confidence (§5.2)
def wape(actual: list[Decimal], estimate: list[Decimal]) -> Decimal | None:
    """Pooled WAPE: Σ |actual − estimate| ÷ Σ actual over all the periods given, as a percentage; None
    when nothing was sold. Aggregate forecast error across the periods, weighted by actual sales volume:
    a period counts in proportion to its actual, not equally (that would be the mean of per-period %)."""
    total = sum(actual, _ZERO)
    if total <= 0:
        return None
    return _q(sum((abs(a - e) for a, e in zip(actual, estimate)), _ZERO) * 100 / total)


def percentile(xs: list[Decimal], pct: int) -> Decimal:
    """Nearest-rank percentile (the smallest value with at least ``pct`` % of the values at or below it)."""
    s = sorted(xs)
    rank = max(1, -(-pct * len(s) // 100))
    return s[rank - 1]


def interval(estimate: Decimal, errors: list[Decimal]) -> tuple[Decimal, Decimal]:
    """estimate ± 1.28 × RMSE of the backtest errors (actual − estimate); the empirical 10th–90th
    percentiles from 20 errors. Never below 0."""
    if not errors:
        return estimate, estimate
    if len(errors) >= PERCENTILE_MIN_ERRORS:
        low, high = estimate + percentile(errors, 10), estimate + percentile(errors, 90)
    else:
        spread = Z80 * (sum((e * e for e in errors), _ZERO) / len(errors)).sqrt()
        low, high = estimate - spread, estimate + spread
    return max(_ZERO, low), max(_ZERO, high)


def confidence(weeks: int, wape_pct: Decimal | None, inside: int, tested: int, cap: str) -> str:
    """§5.2 item 5, on the held-out origins only, never above ``cap``:
    High: ≥ 26 complete weeks, WAPE ≤ 15 %, and ≥ 70 % of ≥ 10 held-out estimates inside their range;
    Medium: WAPE ≤ 30 % and ≥ 50 % of ≥ 4 held-out estimates inside; Low: WAPE ≤ 50 %;
    Withheld: WAPE above 50 %, or nothing sold in the held-out weeks."""
    if wape_pct is None:
        return WITHHELD
    inside_pct = Decimal(inside * 100) / tested if tested else _ZERO
    if (weeks >= HIGH_WEEKS and wape_pct <= HIGH_WAPE and tested >= HIGH_TESTED_MIN
            and inside_pct >= HIGH_INSIDE_PCT):
        label = HIGH
    elif wape_pct <= MEDIUM_WAPE and tested >= MEDIUM_TESTED_MIN and inside_pct >= MEDIUM_INSIDE_PCT:
        label = MEDIUM
    elif wape_pct <= LOW_WAPE:
        label = LOW
    else:
        return WITHHELD
    return label if _RANK[label] <= _RANK[cap] else cap


def split_origins(k: int) -> tuple[int, int] | None:
    """(selection origins, evaluation origins) of K rolling origins in date order: the newest
    min(12, K ÷ 2) test, the older ones choose. None under 4 + 4: no comparison is made."""
    if k < SELECT_MIN + EVAL_MIN:
        return None
    n_eval = min(EVAL_MAX, k // 2)
    return k - n_eval, n_eval


def _wape_rows(rows) -> Decimal | None:
    return wape([a for r in rows for a in r[3]], [e for r in rows for e in r[4]])


def _err(r) -> Decimal:
    return sum(r[3], _ZERO) - sum(r[4], _ZERO)


def complete_paths(rows, horizon: int) -> set[int]:
    """Origins whose forecast has an actual at every step 1 … horizon: a complete H-step forecast."""
    steps: dict[int, set[int]] = {}
    for r in rows:
        steps.setdefault(r[0], set()).add(r[1])
    return {o for o, hs in steps.items() if len(hs) == horizon}


def selection_rows(rows, eval_from: int, horizon: int = 1):
    """The rows the choice may use: complete H-step forecasts (horizon-matched: a 4-week estimate is
    chosen on whole past 4-week forecasts, every step included) whose last predicted period lies
    before the first held-out origin, whose fit sees indices < ``eval_from``. Overlapping forecasts that
    reach that origin are purged whole, so no outcome used to choose is one it could not yet know."""
    full = complete_paths(rows, horizon)
    return [r for r in rows if r[0] in full and r[0] + horizon - 1 < eval_from]


def evaluation_rows(rows, eval_from: int, horizon: int = 1):
    """The held-out rows: complete H-step forecasts made at origins ≥ ``eval_from``."""
    full = complete_paths(rows, horizon)
    return [r for r in rows if r[0] in full and r[0] >= eval_from]


def coverage(rows, held) -> tuple[int, int]:
    """(inside, tested) on the ``held`` rows, without hindsight: each estimate is checked against the
    range from the same-step errors whose actuals were known at its origin (at least ``PRIOR_ERRORS_MIN``)."""
    inside = tested = 0
    for r in held:
        prior = [_err(x) for x in rows if x[1] == r[1] and x[2] < r[0]]
        if len(prior) < PRIOR_ERRORS_MIN:
            continue
        low, high = interval(sum(r[4], _ZERO), prior)
        tested += 1
        inside += low <= sum(r[3], _ZERO) <= high
    return inside, tested


def assess(rows_m, rows_b, origins: list[int], horizon: int, cap: str, weeks_for_high: int, method: str,
           step: str = "week"):
    """Chronological, horizon-matched selection, then evaluation (§5.2). Rows are (origin, step h, index
    of the actual, actuals, estimates) for the method and for the baseline. The origins are split in date
    order (``split_origins``); the metric on both sides is the pooled WAPE over every period of the complete
    H-step forecasts (aggregate error weighted by actual volume). The older complete forecasts that end before the first held-out origin choose
    (the method only if its WAPE is lower); the complete forecasts from the held-out origins measure the
    choice. Fewer than 4 complete forecasts on either side: no comparison; the baseline is shown,
    measured on every complete forecast, capped at Low. Returns (use the method?, errors by step, Quality)."""
    split = split_origins(len(origins))
    sel_m = sel_b = []
    if split is not None:
        eval_from = origins[split[0]]
        sel_m, sel_b = selection_rows(rows_m, eval_from, horizon), selection_rows(rows_b, eval_from, horizon)
        n_sel = len({r[0] for r in sel_m})
        n_eval = len({r[0] for r in evaluation_rows(rows_b, eval_from, horizon)})
        if n_sel < SELECT_MIN or n_eval < EVAL_MIN:
            split = None
    if split is None:
        use, eval_from, n_sel, ms, bs = False, origins[0], 0, None, None
        cap = cap if _RANK[cap] <= _RANK[LOW] else LOW
    else:
        ms, bs = _wape_rows(sel_m), _wape_rows(sel_b)
        use = ms is not None and (bs is None or ms < bs)
    rows = rows_m if use else rows_b
    held, held_b = evaluation_rows(rows, eval_from, horizon), evaluation_rows(rows_b, eval_from, horizon)
    n_eval = len({r[0] for r in held})
    w, wb = _wape_rows(held), _wape_rows(held_b)
    inside, tested = coverage(rows, held)
    q = Quality(method=method if use else BASELINE, selection=HOLDOUT if split else BASELINE_ONLY,
                horizon_steps=horizon, step=step, selection_origins=n_sel, evaluation_origins=n_eval,
                selection_points=sum(len(r[3]) for r in sel_m) if split else 0,
                evaluation_points=sum(len(r[3]) for r in held),
                method_select_wape_pct=ms, baseline_select_wape_pct=bs, wape_pct=w, baseline_wape_pct=wb,
                inside=inside, tested=tested,
                coverage_pct=_q(Decimal(inside * 100) / tested) if tested else None,
                confidence=confidence(weeks_for_high, w, inside, tested, cap))
    errors = {h: [_err(r) for r in rows if r[1] == h] for h in range(1, horizon + 1)}
    return use, errors, q


# ---------------------------------------------------------------- 7-day estimate (daily)
def no_sale_weeks(weeks: list[list[Decimal]]) -> list[int]:
    """For each weekday (0 = Monday), in how many of ``weeks`` it recorded no sale. There is no shop
    calendar in Silvix, so this is shown as it is ("no sales recorded on n of the last 8 …"), never as a
    closed day, and the estimate is not set to 0."""
    return [sum(1 for w in weeks if w[d] == 0) for d in range(7)]


def weekday_average(weeks: list[list[Decimal]]) -> list[Decimal]:
    """Each weekday's average over the last 8 complete weeks, days without a sale included as 0."""
    fit = weeks[-DAILY_WEEKS:]
    return [_mean([w[d] for w in fit]) for d in range(7)]


def weekday_baseline(weeks: list[list[Decimal]]) -> list[Decimal]:
    """The average of the last 4 same weekdays, days without a sale included as 0."""
    fit = weeks[-BASELINE_WEEKS:]
    return [_mean([w[d] for w in fit]) for d in range(7)]


def backtest_days(weeks: list[list[Decimal]]):
    """Rolling origins for the 7-day estimate: each of the last K = min(24, n − 4) weeks is predicted
    from the (≤ 8, ≥ 4) weeks before it. WAPE on daily values; errors on the 7-day total. None under 4."""
    n = len(weeks)
    k = min(ORIGINS_MAX, n - DAILY_FIT_MIN)
    if k < BACKTEST_MIN:
        return None
    rows_m, rows_b = [], []
    for i in range(n - k, n):
        fit = weeks[max(0, i - DAILY_WEEKS):i]
        rows_m.append((i, 1, i, weeks[i], weekday_average(fit)))
        rows_b.append((i, 1, i, weeks[i], weekday_baseline(fit)))
    return rows_m, rows_b, list(range(n - k, n))


def _next_days_quality(weeks, cap_weeks: int):
    bt = backtest_days(weeks)
    if bt is None:
        return None
    rows_m, rows_b, origins = bt
    use, errors, q = assess(rows_m, rows_b, origins, 1, HIGH, cap_weeks, WEEKDAY)
    est = weekday_average(weeks) if use else weekday_baseline(weeks)
    return est, errors[1], q


# ---------------------------------------------------------------- Holt (weekly and monthly)
def holt(y: list[Decimal], horizon: int, alpha: Decimal = ALPHA, beta: Decimal = BETA) -> list[Decimal]:
    """Holt linear smoothing: level ℓ₁ = y₁, trend b₁ = y₂ − y₁; for t ≥ 2
    ℓₜ = α·yₜ + (1−α)(ℓₜ₋₁ + bₜ₋₁), bₜ = β(ℓₜ − ℓₜ₋₁) + (1−β)bₜ₋₁; the estimate h ahead is
    ℓₙ + h·bₙ, never below 0."""
    level, trend = y[0], (y[1] - y[0]) if len(y) > 1 else _ZERO
    for v in y[1:]:
        prev = level
        level = alpha * v + (1 - alpha) * (level + trend)
        trend = beta * (level - prev) + (1 - beta) * trend
    return [max(_ZERO, level + h * trend) for h in range(1, horizon + 1)]


def backtest_holt(y: list[Decimal], fit_min: int, base_n: int, horizon: int):
    """Rolling origins: at each of the last K = min(24, n − fit_min) origins i, fit on y[:i] only and
    predict 1…horizon ahead; the baseline is the average of the ``base_n`` points before i."""
    n = len(y)
    k = min(ORIGINS_MAX, n - fit_min)
    if k < 1:
        return None
    rows_m, rows_b = [], []
    for i in range(n - k, n):
        hm = holt(y[:i], horizon)
        base = _mean(y[i - base_n:i])
        for h in range(1, min(horizon, n - i) + 1):
            rows_m.append((i, h, i + h - 1, [y[i + h - 1]], [hm[h - 1]]))
            rows_b.append((i, h, i + h - 1, [y[i + h - 1]], [base]))
    return rows_m, rows_b, list(range(n - k, n))


def _holt_estimate(y, fit_min, base_n, horizon, weeks_for_high, cap, step="week"):
    bt = backtest_holt(y, fit_min, base_n, horizon)
    if bt is None:
        return None
    rows_m, rows_b, origins = bt
    use, errors, q = assess(rows_m, rows_b, origins, horizon, cap, weeks_for_high, HOLT, step)
    est = holt(y, horizon) if use else [_mean(y[-base_n:])] * horizon
    return [Range(value=_q(e), low=_q(interval(e, errors[h + 1])[0]), high=_q(interval(e, errors[h + 1])[1]))
            for h, e in enumerate(est)], q


def season_factors(months: list[tuple[str, Decimal]]) -> list[SeasonFactor]:
    """Month-of-year factors: each calendar month's average ÷ the average of all complete months."""
    overall = _mean([v for _, v in months])
    out = []
    for m in range(1, 13):
        vals = [v for k, v in months if int(k[5:7]) == m]
        out.append(SeasonFactor(month=m, factor=_q(_mean(vals) / overall) if vals and overall else _ZERO,
                                seen=len(vals)))
    return out


# ---------------------------------------------------------------- K4 and the stock signals
def cover_row(category: str, in_stock: int, reserved: int, slow: int, go_live: int, sold: int, weeks_used: int,
              last_sale: dt.date | None, today: dt.date, observed_days: int, target_days: int,
              slow_days: int) -> CoverRow:
    """One category of the stock outlook (§3.2 K4, §5.1; owner 2026-12-28).

    available = in stock − reserved for a Product Order. Consumption forecast = the pace of the last
    ``weeks_used`` complete weeks (pieces sold from open stock ÷ their days). Days of cover = available ÷
    that pace, given only with at least 10 pieces sold. May run out: days of cover < the cover target.
    Slow-moving needs ``slow_days`` of observation since go-live; before that, a category with no sale is
    "No sale recorded since Silvix go-live", never called slow."""
    available = in_stock - reserved
    days = Decimal(7 * weeks_used)
    per_day = Decimal(sold) / days if days else _ZERO
    enough = sold >= COVER_MIN_PIECES
    cover = _q(Decimal(available) / per_day) if enough and per_day else None
    need = _q(per_day * target_days)
    slow_ready = observed_days >= slow_days
    since_sale = (today - last_sale).days if last_sale else None
    no_sale_long = since_sale is None or since_sale >= slow_days
    slow_share = cov.share_pct(Decimal(slow), Decimal(available)) if available and slow_ready else None
    run_out = enough and cover is not None and cover < target_days
    judged = slow_ready and available > 0          # three separate signals, each only after the observation
    no_recent_sale = judged and no_sale_long                                       # no sale for ≥ 90 days
    slow_share_high = judged and slow_share is not None and slow_share > SLOW_SHARE_PCT   # > 30 % held ≥ 90 days
    slow_to_clear = judged and cover is not None and cover > CLEAR_DAYS_MAX        # > 182 days to clear
    return CoverRow(
        category=category, in_stock=in_stock, reserved=reserved, available=available, sold=sold,
        per_week=_q(per_day * 7), needed_for_target=need, days_of_cover=cover,
        pace="waiting" if not weeks_used else "ok" if enough else ("no_sales" if sold == 0 else "too_few_sales"),
        last_sale=last_sale,
        slow_pieces=slow if slow_ready else 0, slow_share_pct=slow_share,
        go_live_pieces=go_live if not slow_ready else 0,
        no_sale_since_go_live=not slow_ready and last_sale is None and available > 0,
        may_run_out=run_out, no_recent_sale=no_recent_sale, slow_share_high=slow_share_high,
        slow_to_clear=slow_to_clear, may_stay_unsold=no_recent_sale or slow_share_high or slow_to_clear)


# ---------------------------------------------------------------- assembly
def _week_rows(daily: dict[dt.date, tuple[int, Decimal]], start: dt.date, weeks: int):
    """Complete weeks as 7-day lists of net sales and of bills, oldest first."""
    monday = first_monday(start)
    sales, bills = [], []
    for w in range(weeks):
        days = [monday + dt.timedelta(days=7 * w + d) for d in range(7)]
        sales.append([daily.get(d, (0, _ZERO))[1] for d in days])
        bills.append([Decimal(daily.get(d, (0, _ZERO))[0]) for d in days])
    return monday, sales, bills


def _month_totals(daily: dict[dt.date, tuple[int, Decimal]], start: dt.date, months: int) -> list[tuple[str, Decimal]]:
    """Net sales of each complete calendar month, oldest first."""
    by_month: dict[str, Decimal] = {}
    for d, (_, v) in daily.items():
        by_month[d.strftime("%Y-%m")] = by_month.get(d.strftime("%Y-%m"), _ZERO) + v
    keys = [_add_months(first_month(start), i).strftime("%Y-%m") for i in range(months)]
    return [(k, money(by_month.get(k, _ZERO))) for k in keys]


def _wait(key, title, needs, has, date, state="waiting") -> Waiting:
    return Waiting(key=key, title=title, state=state, needs=needs, has=has, available_from=date)


async def get_forecast(session: AsyncSession, codes: set[str], refresh: bool = False) -> Forecast:
    today = business_today()
    can_stock = "*" in codes or "inventory:read" in codes
    key = (can_stock, await branches.seen(session), today)     # never another branch's figures
    hit = _cache.get(key)
    if hit and not refresh and hit[0] > time.monotonic():
        return hit[1]

    start = await series.records_start(session)
    n_weeks = cov.complete_weeks(start, today)
    n_months = cov.complete_months(start, today)
    yesterday = today - dt.timedelta(days=1)
    daily = await sources.daily_sales(session, start, yesterday) if start and start <= yesterday else {}
    if daily is None:     # the days do not add up to the Sales Bills report: no forecast is built on them
        raise ConflictError("Forecasts are temporarily unavailable: the daily sales could not be reconciled "
                            "with the Sales report.", details={"reason": NOT_RECONCILED})
    waiting: list[Waiting] = []
    weekly: list[WeekPoint] = []
    next_days = next_weeks = next_months = None
    seasons = categories = None
    bills_in_weeks = 0
    has_weeks = f"{n_weeks} complete week(s)"

    if n_weeks:
        monday, w_sales, w_bills = _week_rows(daily, start, n_weeks)
        bills_in_weeks = int(sum((sum(b, _ZERO) for b in w_bills), _ZERO))
        weekly = [WeekPoint(week_start=monday + dt.timedelta(weeks=i), week_end=monday + dt.timedelta(weeks=i, days=6),
                            sales=money(sum(s, _ZERO)), bills=int(sum(b, _ZERO)))
                  for i, (s, b) in enumerate(zip(w_sales, w_bills))][-WEEKLY_CHART_WEEKS:]

    # Sales and bills, next 7 days: 8 complete weeks.
    if n_weeks >= DAILY_WEEKS:
        s_est, s_err, s_q = _next_days_quality(w_sales, n_weeks)
        b_est, b_err, b_q = _next_days_quality(w_bills, n_weeks)
        quiet = no_sale_weeks(w_sales[-DAILY_WEEKS:])
        days = [today + dt.timedelta(days=i) for i in range(7)]
        s_tot, b_tot = sum(s_est, _ZERO), sum(b_est, _ZERO)
        sl, sh = interval(s_tot, s_err)
        bl, bh = interval(b_tot, b_err)
        next_days = NextDays(
            date_from=days[0], date_to=days[-1],
            sales=Range(value=_q(s_tot), low=_q(sl), high=_q(sh)),
            bills=Range(value=_whole(b_tot), low=_whole(bl), high=_whole(bh)),
            days=[DayEstimate(day=d, sales=_q(s_est[d.weekday()]), bills=_whole(b_est[d.weekday()]),
                              no_sale_weeks=quiet[d.weekday()], weeks_seen=min(DAILY_WEEKS, n_weeks))
                  for d in days],
            sales_quality=s_q, bills_quality=b_q)
    else:
        waiting.append(_wait("next_days", "Sales and bills, next 7 days", f"{DAILY_WEEKS} complete weeks", has_weeks,
                             weeks_date(start, DAILY_WEEKS)))

    # Sales, next 4 weeks: 12 complete weeks; High from 26.
    if n_weeks >= WEEKLY_MIN:
        y = [sum(s, _ZERO) for s in w_sales]
        ranges, q = _holt_estimate(y, HOLT_FIT_MIN, BASELINE_WEEKS, HORIZON_WEEKS, n_weeks, HIGH)
        week1 = today - dt.timedelta(days=today.weekday())                   # from this week
        next_weeks = NextWeeks(
            weeks=[WeekEstimate(week_start=week1 + dt.timedelta(weeks=i), week_end=week1 + dt.timedelta(weeks=i, days=6),
                                sales=r) for i, r in enumerate(ranges)],
            total=_q(sum((r.value for r in ranges), _ZERO)), quality=q)
    else:
        waiting.append(_wait("next_weeks", "Sales, next 4 weeks", f"{WEEKLY_MIN} complete weeks", has_weeks,
                             weeks_date(start, WEEKLY_MIN)))

    # Sales, next 1–3 months: 6 complete months (Low), 12 (Medium).
    has_months = f"{n_months} complete month(s)"
    months = _month_totals(daily, start, n_months) if start and n_months else []
    if n_months >= MONTHLY_LOW:
        cap = MEDIUM if n_months >= MONTHLY_MEDIUM else LOW
        ranges, q = _holt_estimate([v for _, v in months], MONTH_FIT_MIN, BASELINE_MONTHS, HORIZON_MONTHS, 0, cap,
                                   "month")
        keys = [_add_months(today, i).strftime("%Y-%m") for i in range(HORIZON_MONTHS)]   # from this month
        next_months = NextMonths(months=[MonthEstimate(month=k, sales=r) for k, r in zip(keys, ranges)], quality=q)
    else:
        waiting.append(_wait("next_months", "Sales, next 1–3 months", f"{MONTHLY_LOW} complete months", has_months,
                             months_date(start, MONTHLY_LOW)))

    # Festival and wedding seasons: 24 complete months.
    if n_months >= SEASON_MONTHS:
        seasons = season_factors(months)
    else:
        waiting.append(_wait("seasons", "Festival and wedding seasons", f"{SEASON_MONTHS} complete months", has_months,
                             months_date(start, SEASON_MONTHS)))

    # Category demand, next 4 weeks: the 4-week estimate and ≥ 30 pieces of the category in 12 weeks.
    if next_weeks is not None:
        w_from = first_monday(start) + dt.timedelta(weeks=n_weeks - CATEGORY_WEEKS)
        w_to = w_from + dt.timedelta(weeks=CATEGORY_WEEKS, days=-1)
        sold = await series.category_sold(session, w_from, w_to)
        net_12 = sum((sum(s, _ZERO) for s in w_sales[-CATEGORY_WEEKS:]), _ZERO)
        value_12 = sum((v for _, _, v in sold.values()), _ZERO)
        ratio = next_weeks.total / net_12 if net_12 else _ZERO
        categories = [
            CategoryDemand(category=name, pieces_12w=n,
                           expected_pieces=int(_whole(n * ratio)) if n >= CATEGORY_MIN_PIECES else None,
                           value_allocation=(_q(v / value_12 * next_weeks.total) if value_12 else _ZERO)
                           if n >= CATEGORY_MIN_PIECES else None,
                           confidence=next_weeks.quality.confidence if n >= CATEGORY_MIN_PIECES else WITHHELD)
            for name, n, v in sorted(sold.values(), key=lambda r: -r[1])]
    else:
        waiting.append(_wait("categories", "Category demand, next 4 weeks",
                             f"{WEEKLY_MIN} complete weeks and {CATEGORY_MIN_PIECES} pieces of a category in "
                             f"{CATEGORY_WEEKS} weeks", has_weeks, weeks_date(start, WEEKLY_MIN)))

    # Stock outlook (K4, may run out, slow-moving): inventory:read.
    stock = None
    if can_stock:
        cfg = get_settings()
        target_days, slow_days = cfg.analytics_cover_target_days, cfg.analytics_slow_moving_days
        observed = (today - start).days if start else 0          # complete days since go-live, D0 to yesterday
        slow_from = start + dt.timedelta(days=slow_days) if start else None
        if start is not None:
            used, sold = 0, {}
            if n_weeks >= COVER_MIN_WEEKS:       # the pace needs 4 complete weeks; the rest is shown from go-live
                used = min(COVER_MAX_WEEKS, n_weeks)
                s_from = first_monday(start) + dt.timedelta(weeks=n_weeks - used)
                sold = await series.category_sold(session, s_from, s_from + dt.timedelta(weeks=used, days=-1),
                                                  from_stock=True)
            held = await series.category_stock(session, start, today - dt.timedelta(days=slow_days))
            last = await series.category_last_sale(session, today)
            rows = []
            for c in set(held) | set(sold):
                name, in_stock, reserved, slow, go_live = held.get(c, (sold[c][0] if c in sold else "Not set", 0, 0, 0, 0))
                rows.append(cover_row(name, in_stock, reserved, slow, go_live, sold[c][1] if c in sold else 0, used,
                                      last.get(c), today, observed, target_days, slow_days))
            rows.sort(key=lambda r: (r.days_of_cover is None, r.days_of_cover or _ZERO, r.category))
            state = "waiting" if not used else ("ready" if n_weeks >= COVER_READY_WEEKS else "early")
            stock = StockOutlook(state=state, weeks_used=used, cover_target_days=target_days,
                                 slow_moving_days=slow_days, observed_days=observed, slow_ready=observed >= slow_days,
                                 slow_ready_from=slow_from, rows=rows)
        if n_weeks < COVER_MIN_WEEKS:
            waiting.append(_wait("stock", "Stock running low (days of stock left)",
                                 f"{COVER_MIN_WEEKS} complete weeks and {COVER_MIN_PIECES} pieces sold", has_weeks,
                                 weeks_date(start, COVER_MIN_WEEKS)))
        if observed < slow_days:
            waiting.append(_wait("slow_moving", "Slow-moving stock", f"{slow_days} days of records since go-live",
                                 f"{observed} day(s)", slow_from))

    waiting.append(_wait("purchase_quantity", "Suggested purchase quantity",
                         "expected demand by category, the dealers' delivery times and the 30-day stock target",
                         "a later update", None, state="not_available"))
    out = Forecast(today=today, as_of=yesterday, generated_at=dt.datetime.now(dt.timezone.utc), records_start=start,
                   complete_weeks=n_weeks, complete_months=n_months, bills_in_weeks=bills_in_weeks, weekly=weekly,
                   next_days=next_days, next_weeks=next_weeks, next_months=next_months, seasons=seasons,
                   categories=categories, stock=stock, waiting=waiting)
    if len(_cache) >= 16:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    _cache[key] = (time.monotonic() + CACHE_SECONDS, out)
    return out
