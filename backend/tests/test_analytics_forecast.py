"""Business analytics Phase 4 (ERP-DEV-098; docs/ANALYTICS_MODULE.md §5, §3.2 K4): Forecast & Suggestions.

Acceptance (§7): with today's data every card waits with the right date; synthetic 26-week series
match hand calculations. The methods are pure and tested on worked examples; the assembly is run
on synthetic history (monkeypatched series) and on the test database."""
import datetime as dt
from decimal import Decimal as D

from app.common.dates import business_today
from app.modules.analytics import forecast as f
from app.modules.analytics import series, sources
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h

d = dt.date


# ================================================================= availability dates (§4)
def test_dates_follow_the_specification():
    s = d(2026, 12, 15)                                         # §4: D0 = 15-12-2026, a Tuesday
    assert f.first_monday(s) == d(2026, 12, 21)
    assert f.weeks_date(s, f.DAILY_WEEKS) == d(2027, 2, 15)
    assert f.weeks_date(s, f.WEEKLY_MIN) == d(2027, 3, 15)
    assert f.weeks_date(s, f.COVER_MIN_WEEKS) == d(2027, 1, 18)
    assert f.months_date(s, f.MONTHLY_LOW) == d(2027, 7, 1)
    assert f.months_date(s, f.MONTHLY_MEDIUM) == d(2028, 1, 1)
    assert f.months_date(s, f.SEASON_MONTHS) == d(2029, 1, 1)
    assert s + dt.timedelta(days=90) == d(2027, 3, 15)              # slow-moving: 90 days observed
    assert f.first_monday(d(2026, 12, 14)) == d(2026, 12, 14)  # a Monday counts its own week
    assert f.first_month(d(2027, 3, 1)) == d(2027, 3, 1) and f.months_date(None, 6) is None


# ================================================================= confidence (§5.2)
def test_wape_range_and_labels():
    assert f.wape([D(10), D(20)], [D(12), D(14)]) == D("26.67")   # (2 + 6) ÷ 30
    assert f.wape([D(0)], [D(5)]) is None
    lo, hi = f.interval(D(100), [D(3), D(-4)])                     # RMSE √12.5 = 3.5355…; × 1.28
    assert (lo.quantize(D("0.01")), hi.quantize(D("0.01"))) == (D("95.47"), D("104.53"))
    assert f.interval(D(1), [D(-4)]) == (D(0), D("6.12"))          # 1 ± 5.12, never below 0
    errors = [D(i) for i in range(-10, 10)]                        # 20 errors: empirical 10th–90th
    assert f.interval(D(100), errors) == (D(91), D(107))           # ranks 2 and 18 of 20
    # Labels on the held-out estimates (§5.2 item 5): (weeks, WAPE, inside, tested, cap).
    assert f.confidence(26, D(15), 7, 10, f.HIGH) == f.HIGH
    assert f.confidence(26, D(15), 9, 9, f.HIGH) == f.MEDIUM       # High needs ≥ 10 tested
    assert f.confidence(25, D(10), 10, 10, f.HIGH) == f.MEDIUM     # ... and 26 weeks
    assert f.confidence(30, D(10), 6, 10, f.HIGH) == f.MEDIUM      # ... and 70 % inside
    assert f.confidence(30, D(10), 4, 10, f.HIGH) == f.LOW         # Medium needs 50 % inside ...
    assert f.confidence(30, D(10), 3, 3, f.HIGH) == f.LOW          # ... of ≥ 4 tested
    assert f.confidence(30, D("30.01"), 10, 10, f.HIGH) == f.LOW
    assert f.confidence(30, D("50.01"), 10, 10, f.HIGH) == f.WITHHELD
    assert f.confidence(30, D(5), 10, 10, f.LOW) == f.LOW          # never above the cap
    assert f.confidence(30, None, 0, 0, f.HIGH) == f.WITHHELD
    assert [f.split_origins(k) for k in (7, 8, 13, 24)] == [None, (4, 4), (7, 6), (12, 12)]


# ================================================================= 7-day estimate, worked example
def _week(tue: int) -> list[D]:
    return [D(0), D(tue), D(0), D(0), D(0), D(0), D(0)]


def test_a_weekday_without_sales_is_not_a_closed_day():
    """No shop calendar exists, so missing sales are not a closed day: an open Tuesday with sales in
    only 2 of the last 8 weeks (₹800 each) is estimated at their average, ₹200, not forced to 0, and
    reported as "no sales recorded on 6 of the last 8"."""
    weeks = [_week(800) if i in (2, 6) else _week(0) for i in range(8)]
    assert f.weekday_average(weeks)[1] == D(200)
    assert f.no_sale_weeks(weeks) == [8, 6, 8, 8, 8, 8, 8]
    assert f.weekday_baseline(weeks)[1] == D(200)                   # weeks 4–7: one ₹800 Tuesday
    assert not hasattr(f, "closed_weekdays")


def test_next_days_backtest_by_hand():
    """8 weeks → K = 4 origins (weeks 5–8): too few to compare methods (4 + 4 needed), so the baseline
    (last 4) is shown, measured on all 4 and capped at Low: estimates 2.5, 3.5, 4.5, 5.5 for 5…8 →
    WAPE 10 ÷ 26 = 38.46 %. Its errors are 2.5 each: range 6.5 ± 3.2. Only week 8 has 3 earlier
    errors: its range 5.5 ± 3.2 holds the actual 8, so 1 of 1 inside."""
    weeks = [_week(v) for v in range(1, 9)]
    est, errors, q = f._next_days_quality(weeks, 8)
    assert (q.method, q.selection, q.selection_origins, q.evaluation_origins) == (f.BASELINE, f.BASELINE_ONLY, 0, 4)
    assert (q.horizon_steps, q.selection_points, q.evaluation_points) == (1, 0, 28)    # 4 weeks × 7 days
    assert (q.method_select_wape_pct, q.baseline_select_wape_pct, q.wape_pct) == (None, None, D("38.46"))
    assert sum(est) == D("6.5") and errors == [D("2.5")] * 4
    assert f.interval(sum(est), errors) == (D("3.30"), D("9.70"))
    assert (q.inside, q.tested, q.coverage_pct, q.confidence) == (1, 1, D("100.00"), f.LOW)
    assert f._next_days_quality(weeks[:7], 7) is None              # K = 3 < 4


def test_selection_and_evaluation_use_different_weeks():
    """12 weeks → K = 8: origins 4–7 choose, 8–11 are held out. Tuesdays 10 for 8 weeks, then 10, 30,
    10, 30. Selection: both methods predict 10 exactly, a tie, so the baseline. The reported WAPE is the
    baseline's on weeks 9–12 only: estimates 10, 10, 15, 15 against 10, 30, 10, 30 → 40 ÷ 80 = 50 %."""
    weeks = [_week(10)] * 8 + [_week(v) for v in (10, 30, 10, 30)]
    est, errors, q = f._next_days_quality(weeks, 12)
    assert (q.selection, q.selection_origins, q.evaluation_origins) == (f.HOLDOUT, 4, 4)
    assert (q.selection_points, q.evaluation_points) == (28, 28)
    assert (q.method_select_wape_pct, q.baseline_select_wape_pct) == (D("0.00"), D("0.00"))
    assert (q.method, q.wape_pct, q.baseline_wape_pct) == (f.BASELINE, D("50.00"), D("50.00"))
    assert q.confidence == f.LOW


# ================================================================= Holt, worked examples
def test_holt_by_hand():
    # ℓ₁ 10, b₁ 2 → ℓ₂ 12, b₂ 2 → ℓ₃ 13.7, b₃ 1.97 → ℓ₄ 15.469, b₄ 1.9499 → 17.4189, 19.3688
    assert f.holt([D(10), D(12), D(13), D(15)], 2) == [D("17.4189"), D("19.3688")]
    assert f.holt([D(10), D(0), D(0)], 3) == [D(0)] * 3            # never below 0


def test_a_26_week_linear_series():
    """y = 100 + 10t: Holt tracks it exactly (level yₜ, trend 10), so every backtest error is 0 and
    the baseline (a flat 4-week average) is worse. K = min(24, 26 − 8) = 18 origins (weeks 9–26), 9 and
    9. Horizon-matched: only complete 4-week forecasts count. Choosing: those ending before week 18,
    from origins 9–14 (6 forecasts, 24 weekly values). Held out: origins 18–23, the last with all 4
    weeks known (6 forecasts, 24 values), each checked against ≥ 3 errors known at its origin, all
    inside their (zero-width) range: 26 weeks, WAPE 0, 24 of 24: High. Next 4 weeks: 370 … 400."""
    y = [D(100 + 10 * t) for t in range(1, 27)]
    ranges, q = f._holt_estimate(y, f.HOLT_FIT_MIN, f.BASELINE_WEEKS, f.HORIZON_WEEKS, 26, f.HIGH)
    assert [r.value for r in ranges] == [D("370.00"), D("380.00"), D("390.00"), D("400.00")]
    assert all(r.low == r.value == r.high for r in ranges)
    assert (q.selection, q.horizon_steps, q.selection_origins, q.evaluation_origins) == (f.HOLDOUT, 4, 6, 6)
    assert (q.selection_points, q.evaluation_points) == (24, 24)
    assert (q.method, q.method_select_wape_pct, q.wape_pct, q.inside, q.tested, q.confidence) == (
        f.HOLT, D("0.00"), D("0.00"), 24, 24, f.HIGH)
    assert q.baseline_select_wape_pct > 0 and q.baseline_wape_pct > 0


def test_the_choice_never_sees_held_out_weeks():
    """Changing only the held-out weeks (18–26) leaves the selection exactly as it was: a forecast made
    at a selection origin whose actual falls in the held-out weeks is left out of the choice."""
    y = [D(100 + 10 * t) for t in range(1, 27)]
    other = y[:17] + [D(5000)] * 9
    _, q1 = f._holt_estimate(y, f.HOLT_FIT_MIN, f.BASELINE_WEEKS, f.HORIZON_WEEKS, 26, f.HIGH)
    _, q2 = f._holt_estimate(other, f.HOLT_FIT_MIN, f.BASELINE_WEEKS, f.HORIZON_WEEKS, 26, f.HIGH)
    assert (q2.method, q2.method_select_wape_pct, q2.baseline_select_wape_pct) == (
        q1.method, q1.method_select_wape_pct, q1.baseline_select_wape_pct)
    assert q2.wape_pct > q1.wape_pct and q2.confidence != f.HIGH   # the held-out weeks judge it


def _split(bt):
    rows_m, rows_b, origins = bt
    n_sel, _ = f.split_origins(len(origins))
    return rows_m, origins, origins[n_sel]


def test_selection_never_uses_an_outcome_after_the_first_holdout_origin():
    """Overlapping horizons (origin i predicts i … i+H−1): the choice uses only complete H-step forecasts
    that end before the first held-out origin; a forecast reaching it is purged whole, at every step.
    7-day (H 1), 4-week (H 4) and monthly (H 3) separately."""
    weekly = [D(100 + 10 * t) for t in range(1, 27)]
    daily = [_week(v) for v in range(1, 25)]
    monthly = [D(1000 + 100 * t) for t in range(1, 17)]
    cases = ((f.backtest_days(daily), 1), (f.backtest_holt(weekly, f.HOLT_FIT_MIN, 4, 4), 4),
             (f.backtest_holt(monthly, f.MONTH_FIT_MIN, 3, 3), 3))
    for bt, horizon in cases:
        rows, origins, first = _split(bt)
        chosen = f.selection_rows(rows, first, horizon)
        used = {r[0] for r in chosen}
        assert len(used) >= f.SELECT_MIN and max(r[2] for r in chosen) < first     # all known at `first`
        assert all(sum(1 for r in chosen if r[0] == o) == horizon for o in used)     # whole forecasts only
        reaching = {r[0] for r in rows if r[0] < first and r[2] >= first}
        assert len(reaching) == horizon - 1 and not reaching & used                  # purged whole


def test_the_choice_is_unchanged_when_only_held_out_outcomes_change():
    """Perturb every outcome from the first held-out origin on: the choice and its selection WAPEs are
    identical for the 7-day, 4-week and monthly estimates; only the held-out measurement moves."""
    daily = [_week(v) for v in (10, 12, 9, 11, 10, 13, 9, 12, 11, 10, 12, 9, 11, 10, 12, 10)]  # 16 weeks, K 12
    d_first = 4 + 12 - 6                                                 # origins 4–15: 6 choose, 6 test
    loud = daily[:d_first] + [_week(500)] * (len(daily) - d_first)
    monthly = [D(1000 + 100 * t) for t in range(1, 17)]                  # 13 origins: 7 and 6, from month 10
    m_loud = monthly[:10] + [D(9000)] * 6
    for (a, b, fn) in (
            (daily, loud, lambda s: f._next_days_quality(s, 16)[2]),
            ([D(100 + 10 * t) for t in range(1, 27)], [D(100 + 10 * t) for t in range(1, 18)] + [D(5000)] * 9,
             lambda s: f._holt_estimate(s, f.HOLT_FIT_MIN, 4, 4, 26, f.HIGH)[1]),
            (monthly, m_loud, lambda s: f._holt_estimate(s, f.MONTH_FIT_MIN, 3, 3, 0, f.MEDIUM)[1])):
        q1, q2 = fn(a), fn(b)
        assert (q2.method, q2.method_select_wape_pct, q2.baseline_select_wape_pct, q2.selection_origins) == (
            q1.method, q1.method_select_wape_pct, q1.baseline_select_wape_pct, q1.selection_origins)
        assert q2.wape_pct != q1.wape_pct


def _rows(errors_by_step, origins=16, actual=D(100)):
    """Synthetic backtest rows: every origin forecasts steps 1 … H, actual 100, estimate 100 + error."""
    return [(o, h, o + h - 1, [actual], [actual + errors_by_step[h - 1]])
            for o in range(origins) for h in range(1, len(errors_by_step) + 1)]


def test_wape_is_pooled_and_weighted_by_actual_volume():
    """Pooled WAPE = Σ |actual − estimate| ÷ Σ actual. Actuals 100 and 300, estimates 120 and 300: 20 ÷ 400
    = 5.00 %, not the equal-weight mean of the per-period errors ((20 % + 0 %) ÷ 2 = 10 %). The same 20 out
    on the larger period weighs the same in ₹, so it is 5.00 % too. Over a whole forecast path the rows are
    pooled the same way: a 2-step forecast (100 → 120, 300 → 300) and a 7-day week pool all their values."""
    assert f.wape([D(100), D(300)], [D(120), D(300)]) == D("5.00")
    assert f.wape([D(100), D(300)], [D(100), D(320)]) == D("5.00")
    assert (D(20) / D(100) * 100 + 0) / 2 == D(10)                      # what equal weighting would give
    path = [(0, 1, 0, [D(100)], [D(120)]), (0, 2, 1, [D(300)], [D(300)])]
    assert f._wape_rows(path) == D("5.00")
    week = [(0, 1, 0, [D(0), D(100), D(0), D(0), D(0), D(0), D(300)], [D(10)] * 7)]
    assert f._wape_rows(week) == D("107.50")                            # (5×10 + 90 + 290) ÷ 400 = 430 ÷ 400


def test_ranges_are_per_step_from_available_outcomes():
    """(1) Ranges come from each step's own errors; (3) a forecast missing later steps still adds its
    available steps' errors; (2) coverage uses only errors whose actuals precede the origin checked."""
    y = [D(100 + 10 * t + (7 if t % 3 == 0 else -4)) for t in range(1, 27)]   # 26 weeks, 18 origins
    rows_m, _, origins = f.backtest_holt(y, f.HOLT_FIT_MIN, 4, 4)
    by_step = {h: sum(1 for r in rows_m if r[1] == h) for h in range(1, 5)}
    assert by_step == {1: 18, 2: 17, 3: 16, 4: 15}                      # origins 25, 24, 23 lack steps
    assert len(f.complete_paths(rows_m, 4)) == 15
    use, errors, _ = f.assess(rows_m, rows_m, origins, 4, f.HIGH, 26, f.HOLT)
    assert {h: len(e) for h, e in errors.items()} == by_step            # every available step counts
    ranges, _ = f._holt_estimate(y, f.HOLT_FIT_MIN, 4, 4, 26, f.HIGH)
    assert len({(r.high - r.value) for r in ranges}) > 1                # each step its own width
    # (2) Step 1: errors 0, 0, 0, 0, then 50 at origin 4, then the origin-5 forecast is 20 out. Without
    # hindsight origin 4 is checked against the four zero errors (outside); origin 5 against 0 … 0, 50
    # (± 1.28 × 22.36 = ± 28.62: inside). Using origin 4's own error for itself would put it inside.
    one = [(o, 1, o, [D(100)], [D(100) - (50 if o == 4 else 20 if o == 5 else 0)]) for o in range(6)]
    assert f.coverage(one, [r for r in one if r[0] >= 3]) == (2, 3)
    # Step 2: the origin-4 forecast's actual is period 5, unknown at origin 5, so it is not a prior there.
    two = [(o, 2, o + 1, [D(100)], [D(100) - (50 if o == 4 else 20 if o == 5 else 0)]) for o in range(6)]
    assert f.coverage(two, [two[5]]) == (0, 1)                          # zero-width range from origins 0–3


def test_a_model_good_one_step_ahead_cannot_win_the_4_week_choice():
    """The model is exact one week ahead but 20 out at weeks 2–4; the baseline is 14 out at every step.
    Judged on whole 4-week forecasts (pooled: Σ errors ÷ Σ actuals) the model's WAPE is 60 ÷ 400 = 15 % against 14 %:
    the baseline. Its short-horizon edge alone would have won: on the one-step forecasts it is 0 % against
    14 %, and the per-row purge used before (more 1-step than 4-step rows survive it) gives 13.85 %."""
    m, b = _rows([D(0), D(20), D(20), D(20)]), _rows([D(14)] * 4)
    use, _, q = f.assess(m, b, list(range(16)), 4, f.HIGH, 26, f.HOLT)
    assert not use and q.method == f.BASELINE
    assert (q.method_select_wape_pct, q.baseline_select_wape_pct) == (D("15.00"), D("14.00"))
    assert (q.selection_origins, q.evaluation_origins, q.selection_points, q.evaluation_points) == (5, 8, 20, 32)
    old = [r for r in m if r[0] < 8 and r[2] < 8]                                       # the earlier per-row rule
    assert f._wape_rows(old) == D("13.85") < D("14.00")
    one = f.assess(_rows([D(0)]), _rows([D(14)]), list(range(16)), 1, f.HIGH, 26, f.HOLT)
    assert one[0] and one[2].method == f.HOLT                                           # wins at its own horizon


def test_the_4_week_choice_needs_4_complete_forecasts_on_each_side():
    """A 4-week estimate is compared only with 4 complete 4-week forecasts to choose and 4 held out.
    21 weeks: 13 origins (7 and 6), held out complete only 3 → no comparison: the baseline, Low, though
    Holt is exact here. 22 weeks: 14 origins (7 and 7) → 4 and 4: Holt is chosen and measured."""
    y = [D(100 + 10 * t) for t in range(1, 23)]
    _, q21 = f._holt_estimate(y[:21], f.HOLT_FIT_MIN, 4, 4, 21, f.HIGH)
    assert (q21.selection, q21.method, q21.confidence, q21.selection_origins) == (
        f.BASELINE_ONLY, f.BASELINE, f.LOW, 0)
    assert q21.evaluation_origins == 10                                         # origins 8–17, every 4 weeks known
    _, q22 = f._holt_estimate(y, f.HOLT_FIT_MIN, 4, 4, 22, f.HIGH)
    assert (q22.selection, q22.method, q22.selection_origins, q22.evaluation_origins) == (f.HOLDOUT, f.HOLT, 4, 4)


def test_months_and_seasons():
    """6 months → 3 origins: no comparison, so the baseline (last 3 months) at Low: 1,500 a month. Its
    one-month-ahead errors are 200, 200, 200 (range ± 256). Only origin 3 has all 3 months known:
    1,200 against 1,400, 1,500, 1,600 → WAPE 900 ÷ 4,500 = 20.00 %. 16 months → 13 origins (7 and 6):
    complete 3-month forecasts, 5 choose (origins 3–7) and 4 are held out (10–13): Holt, Medium."""
    y = [D(1000 + 100 * t) for t in range(1, 7)]
    ranges, q = f._holt_estimate(y, f.MONTH_FIT_MIN, f.BASELINE_MONTHS, f.HORIZON_MONTHS, 0, f.LOW, "month")
    assert [r.value for r in ranges] == [D("1500.00")] * 3
    assert (ranges[0].low, ranges[0].high) == (D("1244.00"), D("1756.00"))
    assert (q.method, q.selection, q.step, q.evaluation_origins, q.wape_pct, q.tested, q.confidence) == (
        f.BASELINE, f.BASELINE_ONLY, "month", 1, D("20.00"), 0, f.LOW)
    y = [D(1000 + 100 * t) for t in range(1, 17)]
    ranges, q = f._holt_estimate(y, f.MONTH_FIT_MIN, f.BASELINE_MONTHS, f.HORIZON_MONTHS, 0, f.MEDIUM, "month")
    assert [r.value for r in ranges] == [D("2700.00"), D("2800.00"), D("2900.00")]
    assert (q.method, q.selection_origins, q.evaluation_origins, q.selection_points, q.evaluation_points) == (
        f.HOLT, 5, 4, 15, 12)
    assert (q.inside, q.tested, q.confidence) == (12, 12, f.MEDIUM)
    _, q15 = f._holt_estimate(y[:15], f.MONTH_FIT_MIN, 3, 3, 0, f.MEDIUM, "month")   # 12 origins: 6 and 6
    assert (q15.selection, q15.method, q15.confidence) == (f.HOLDOUT, f.HOLT, f.MEDIUM)  # 4 and 4: from 15 months
    _, q14 = f._holt_estimate(y[:14], f.MONTH_FIT_MIN, 3, 3, 0, f.MEDIUM, "month")   # 11 origins: 6 and 5 → 4, 3
    assert (q14.selection, q14.method, q14.confidence) == (f.BASELINE_ONLY, f.BASELINE, f.LOW)
    months = [(f"{2027 + i // 12}-{i % 12 + 1:02d}", D(200) if i % 12 == 9 else D(100)) for i in range(24)]
    s = f.season_factors(months)                                   # October twice the other months
    avg = (D(200) * 2 + D(100) * 22) / 24                          # 108.33…
    assert s[9].factor == (D(200) / avg).quantize(D("0.01")) == D("1.85") and s[0].factor == D("0.92")
    assert all(x.seen == 2 for x in s)


# ================================================================= K4 and the stock signals (owner 2026-12-28)
TODAY0 = d(2027, 6, 30)


def _row(available=10, sold=28, weeks=12, last=TODAY0, observed=200, reserved=0, slow=0, go_live=0, target=30,
         slow_days=90):
    return f.cover_row("Rings", available + reserved, reserved, slow, go_live, sold, weeks, last, TODAY0, observed,
                       target, slow_days)


def test_the_defaults_are_30_and_90_days():
    from app.core.config import Settings
    s = Settings()
    assert (s.analytics_cover_target_days, s.analytics_slow_moving_days) == (30, 90)


def test_days_of_cover_against_the_30_day_target():
    """28 pieces in 12 weeks = 1/3 a day; 30 days need 10.00 pieces. 10 available: 30.00 days, not below
    the target; 9: 27.00 days, may run out. Reserved pieces are not available."""
    r = _row(available=10)
    assert (r.per_week, r.needed_for_target, r.days_of_cover, r.pace, r.may_run_out) == (
        D("2.33"), D("10.00"), D("30.00"), "ok", False)
    assert _row(available=9).days_of_cover == D("27.00") and _row(available=9).may_run_out
    held = _row(available=9, reserved=5)                                     # 14 in stock, 5 reserved for orders
    assert (held.in_stock, held.available, held.days_of_cover, held.may_run_out) == (14, 9, D("27.00"), True)
    few = _row(available=2, sold=9)                                          # under 10 sold: no pace claimed
    assert (few.days_of_cover, few.pace, few.may_run_out) == (None, "too_few_sales", False)
    assert _row(sold=0).pace == "no_sales" and _row(weeks=0).pace == "waiting"
    assert _row(available=10, target=45).may_run_out                         # the target is a setting


def test_slow_moving_needs_90_days_of_observation():
    """Before 90 days since go-live nothing is called slow; a category without any sale reads "No sale
    recorded since Silvix go-live". From day 90, no sale for 90 days (or > 30 % of the available
    pieces held 90 days, or > 182 days to clear) means "may stay unsold"."""
    early = _row(last=None, observed=89, go_live=10, slow=10)
    assert (early.no_sale_since_go_live, early.may_stay_unsold, early.slow_pieces, early.go_live_pieces) == (
        True, False, 0, 10)
    due = _row(last=None, observed=90, go_live=10, slow=10)
    assert (due.no_sale_since_go_live, due.may_stay_unsold, due.slow_pieces, due.slow_share_pct) == (
        False, True, 10, D("100.00"))
    assert not _row(last=TODAY0 - dt.timedelta(days=89)).may_stay_unsold     # a sale 89 days ago
    assert _row(last=TODAY0 - dt.timedelta(days=90)).may_stay_unsold         # no sale for 90 days
    assert not _row(slow=3).may_stay_unsold and _row(slow=4).may_stay_unsold  # 30 % of 10 is not more than 30 %
    assert _row(available=70, sold=28).days_of_cover == D("210.00") and _row(available=70).may_stay_unsold
    assert not _row(available=0, last=None).may_stay_unsold                  # nothing available to stay unsold
    assert not _row(last=None, observed=200, slow_days=365).may_stay_unsold  # the threshold is a setting


def _flags(r):
    return (r.may_run_out, r.no_recent_sale, r.slow_share_high, r.slow_to_clear)


def test_the_stock_signals_are_separate():
    """Each approved indicator is its own flag, fired alone by its own rule (default row: 10 available,
    28 sold in 12 weeks = 30.00 days of cover, a sale today, 200 days observed)."""
    assert _flags(_row()) == (False, False, False, False)
    assert _flags(_row(available=9)) == (True, False, False, False)                  # 27 < 30 days of cover
    assert _flags(_row(last=TODAY0 - dt.timedelta(days=89))) == (False, False, False, False)
    assert _flags(_row(last=TODAY0 - dt.timedelta(days=90))) == (False, True, False, False)   # 90 days, no sale
    assert _flags(_row(slow=3)) == (False, False, False, False)                      # 30 % is not more than 30 %
    assert _flags(_row(slow=4)) == (False, False, True, False)                       # 40 % held ≥ 90 days
    r = _row(available=55)                                                           # 55 ÷ ⅓ = 165 days
    assert r.days_of_cover == D("165.00") and _flags(r) == (False, False, False, False)
    r = _row(available=61)                                                           # 183 days
    assert r.days_of_cover == D("183.00") and _flags(r) == (False, False, False, True)
    assert _flags(_row(available=61, observed=89)) == (False, False, False, False)  # none before 90 days
    assert _row(available=61).may_stay_unsold and _row(slow=4).may_stay_unsold     # the summary is their "any"


# ================================================================= assembly on synthetic history
def _synthetic(monkeypatch, today: dt.date, start: dt.date, value):
    daily = {}
    day = start
    while day < today:
        v = value(day)
        if v:
            daily[day] = (2, D(v))
        day += dt.timedelta(days=1)
    calls = {}

    async def records_start(session):
        return start

    async def daily_sales(session, a, b):
        assert b < today                                                     # never today or later
        return {k: v for k, v in daily.items() if a <= k <= b}

    async def category_sold(session, a, b, from_stock=False):
        assert b < today
        calls.setdefault("sold", []).append((a, b, from_stock))
        n = sum(1 for k in daily if a <= k <= b)
        return {1: ("Rings", n, D(100) * n), 2: ("Toe rings", 5, D(50)), 5: ("Chains", 24, D(2400))}

    async def category_stock(session, d0, cutoff):
        calls["stock"] = (d0, cutoff)
        return {1: ("Rings", 40, 4, 10, 0), 3: ("Idols", 4, 0, 3, 4), 5: ("Chains", 6, 0, 0, 0)}

    async def category_last_sale(session, day):
        return {1: today - dt.timedelta(days=1), 5: today - dt.timedelta(days=1)}


    async def seen(session):                         # no database here: one branch
        return (1,)
    monkeypatch.setattr(f.branches, "seen", seen)
    for name, fn in (("records_start", records_start), ("category_sold", category_sold),
                     ("category_stock", category_stock), ("category_last_sale", category_last_sale)):
        monkeypatch.setattr(series, name, fn)
    monkeypatch.setattr(sources, "daily_sales", daily_sales)
    monkeypatch.setattr(f, "business_today", lambda: today)
    f.clear_cache()
    return calls


async def test_26_weeks_of_history(monkeypatch):
    """26 complete weeks from Monday 06-07-2026 to Sunday 03-01-2027, Sundays closed, ₹1,000 on every
    other day: the 7-day estimate is ₹6,000 (6 open days), 12 bills, with a zero-width range."""
    today, start = d(2027, 1, 4), d(2026, 7, 6)
    calls = _synthetic(monkeypatch, today, start, lambda day: 0 if day.weekday() == 6 else 1000)
    out = await f.get_forecast(None, {"*"}, refresh=True)
    assert (out.records_start, out.complete_weeks, out.complete_months, out.as_of) == (start, 26, 5, d(2027, 1, 3))
    assert out.bills_in_weeks == 26 * 6 * 2 and len(out.weekly) == 26 and out.weekly[-1].sales == D("6000.00")
    nd = out.next_days
    assert (nd.sales.value, nd.sales.low, nd.sales.high, nd.bills.value) == (D("6000.00"), D("6000.00"), D("6000.00"), D(12))
    assert (nd.days[6].sales, nd.days[6].no_sale_weeks, nd.days[6].weeks_seen) == (D(0), 8, 8)
    assert nd.days[0].day == today and nd.days[0].no_sale_weeks == 0
    sq = nd.sales_quality                                          # 22 origins: 11 choose, 11 held out
    assert (sq.selection, sq.selection_origins, sq.evaluation_origins) == (f.HOLDOUT, 11, 11)
    assert (sq.confidence, sq.inside, sq.tested, sq.coverage_pct) == (f.HIGH, 11, 11, D("100.00"))
    nw = out.next_weeks
    assert [w.sales.value for w in nw.weeks] == [D("6000.00")] * 4 and nw.total == D("24000.00")
    assert nw.weeks[0].week_start == today
    # Category demand: Rings 72 pieces in 12 weeks × (24,000 ÷ 72,000) = 24; ₹: its share of item value × 24,000.
    cats = {c.category: c for c in out.categories}
    assert (cats["Rings"].pieces_12w, cats["Rings"].expected_pieces) == (72, 24)
    assert cats["Rings"].value_allocation == (D(7200) / D(9650) * 24000).quantize(D("0.01"))
    assert (cats["Chains"].expected_pieces, cats["Chains"].value_allocation, cats["Chains"].confidence) == (
        None, None, f.WITHHELD)                                              # 24 pieces < 30: no estimate
    # The 12 weeks end on the last complete Sunday; the stock pace leaves out order bills.
    assert calls["sold"] == [(d(2026, 10, 12), d(2027, 1, 3), False), (d(2026, 10, 12), d(2027, 1, 3), True)]
    assert calls["stock"] == (start, today - dt.timedelta(days=90))
    rows = {r.category: r for r in out.stock.rows}
    st = out.stock
    assert (st.state, st.weeks_used, st.cover_target_days, st.slow_moving_days, st.observed_days, st.slow_ready) == (
        "ready", 12, 30, 90, 182, True)
    assert (rows["Rings"].available, rows["Rings"].days_of_cover, rows["Rings"].needed_for_target) == (
        36, D("42.00"), D("25.71"))                                          # 72 in 84 days; 4 reserved
    assert not rows["Rings"].may_run_out and not rows["Rings"].may_stay_unsold   # 10 of 36 slow: 27.78 %
    assert rows["Chains"].days_of_cover == D("21.00") and rows["Chains"].may_run_out
    assert rows["Idols"].may_stay_unsold and rows["Idols"].pace == "no_sales"
    assert rows["Toe rings"].in_stock == 0 and rows["Toe rings"].pace == "too_few_sales"
    assert out.next_months is None and out.seasons is None
    assert [w.key for w in out.waiting] == ["next_months", "seasons", "purchase_quantity"]
    assert out.waiting[0].available_from == d(2027, 2, 1)           # 6 complete months from August 2026
    f.clear_cache()


async def test_an_open_weekday_without_sales_is_estimated_not_zeroed(monkeypatch):
    """26 weeks of ₹1,000 a day, except Tuesdays: ₹1,400 on 2 of the last 8 Tuesdays, nothing on the
    others. The Tuesday estimate is their average (₹350), labelled 6 of 8 without sales, not closed."""
    today, start = d(2027, 1, 4), d(2026, 7, 6)
    sold_tue = {d(2026, 11, 17), d(2026, 12, 15)}
    _synthetic(monkeypatch, today, start,
               lambda day: (1400 if day in sold_tue else 0) if day.weekday() == 1 else 1000)
    nd = (await f.get_forecast(None, {"sale:read"}, refresh=True)).next_days
    tue = nd.days[1]
    # 2,800 ÷ 8 Tuesdays = 350; the 4-week baseline (08-12 to 29-12: one ₹1,400) is 350 as well.
    assert tue.day.weekday() == 1 and (tue.sales, tue.no_sale_weeks, tue.weeks_seen) == (D("350.00"), 6, 8)
    f.clear_cache()


async def test_two_weeks_of_history_waits(monkeypatch):
    today, start = d(2026, 12, 28), d(2026, 12, 15)
    _synthetic(monkeypatch, today, start, lambda day: 500)
    out = await f.get_forecast(None, {"sale:read", "inventory:read"}, refresh=True)
    assert out.complete_weeks == 1 and out.next_days is None
    dates = {w.key: w.available_from for w in out.waiting}
    assert dates == {"next_days": d(2027, 2, 15), "next_weeks": d(2027, 3, 15), "next_months": d(2027, 7, 1),
                     "seasons": d(2029, 1, 1), "categories": d(2027, 3, 15), "stock": d(2027, 1, 18),
                     "slow_moving": d(2027, 3, 15), "purchase_quantity": None}
    st = out.stock                                                          # shown from go-live, without a pace
    rows = {r.category: r for r in st.rows}
    assert (st.state, st.observed_days, st.slow_ready, st.slow_ready_from) == ("waiting", 13, False, d(2027, 3, 15))
    assert rows["Idols"].no_sale_since_go_live and not rows["Idols"].may_stay_unsold
    assert rows["Idols"].go_live_pieces == 4 and rows["Idols"].slow_pieces == 0
    assert not rows["Rings"].no_sale_since_go_live and rows["Rings"].days_of_cover is None
    f.clear_cache()


async def test_the_90_day_availability_boundary(monkeypatch):
    """D0 14-12-2026: 89 complete days on 13-03-2027 (waiting), 90 on 14-03-2027 (assessed)."""
    start = d(2026, 12, 14)
    for today, ready in ((d(2027, 3, 13), False), (d(2027, 3, 14), True)):
        _synthetic(monkeypatch, today, start, lambda day: 500)
        out = await f.get_forecast(None, {"*"}, refresh=True)
        assert out.stock.slow_ready is ready and out.stock.slow_ready_from == d(2027, 3, 14)
        assert ("slow_moving" in {w.key for w in out.waiting}) is not ready
        assert {r.category: r for r in out.stock.rows}["Idols"].may_stay_unsold is ready
    f.clear_cache()


async def test_the_thresholds_are_settings(monkeypatch):
    from types import SimpleNamespace
    _synthetic(monkeypatch, d(2027, 1, 4), d(2026, 7, 6), lambda day: 1000)
    monkeypatch.setattr(f, "get_settings", lambda: SimpleNamespace(analytics_cover_target_days=45,
                                                                    analytics_slow_moving_days=200))
    st = (await f.get_forecast(None, {"*"}, refresh=True)).stock
    assert (st.cover_target_days, st.slow_moving_days, st.slow_ready, st.slow_ready_from) == (
        45, 200, False, d(2027, 1, 22))
    f.clear_cache()


# ================================================================= the test database
async def test_series_reconcile_with_reports(client, admin_token):
    from tests.test_purchase_transaction_type import _ctx
    from tests.test_sales import bill, customer, saved, weight_pieces
    h = _h(admin_token)
    c = await _ctx(client, h)
    await saved(client, h, bill(await customer(client, h), await weight_pieces(client, h, c)))   # at least one bill
    today = business_today()
    a = today - dt.timedelta(days=30)
    params = {"date_from": a.isoformat(), "date_to": today.isoformat()}
    rep = (await client.get("/api/reports/sales", headers=h, params=params)).json()
    from app.core.database import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        daily = await sources.daily_sales(session, a, today)
        cats = await series.category_sold(session, a, today)
        stock = await series.category_stock(session, today, today)
        pieces = await series.stock_pieces(session)
    assert {k.isoformat(): (n, str(v)) for k, (n, v) in daily.items()} == {
        r["period"]: (r["bills"], r["taxable"]) for r in rep["by_period"]}
    sold = {r["category"]: (r["pieces"], r["value"]) for r in rep["by_category"] if r["pieces"]}
    assert {name: (n, str(v)) for name, n, v in cats.values()} == sold
    assert sum(r[1] for r in stock.values()) == pieces
    # The same net sales as Business Trends (S1: after discounts, before GST; outstanding is not deducted).
    tr = (await client.get("/api/analytics/trends", headers=h, params={**params, "refresh": True})).json()
    shown = {p["date"]: (p["bills"], p["net_sales"]) for p in tr["sales"]["daily"] if p["bills"]}
    assert daily and shown
    assert {k.isoformat(): (n, str(v)) for k, (n, v) in daily.items()} == shown
    assert sum(v for _, v in daily.values()) == D(tr["sales"]["net_sales"]["value"])


async def test_forecast_today_waits_with_the_right_dates(client, admin_token):
    h = _h(admin_token)
    r = await client.get("/api/analytics/forecast", headers=h, params={"refresh": True})
    assert r.status_code == 200, r.text
    out = r.json()
    start = dt.date.fromisoformat(out["records_start"]) if out["records_start"] else None
    waits = {w["key"]: w for w in out["waiting"]}
    for key, needed, when in (("next_days", f.DAILY_WEEKS, f.weeks_date), ("next_weeks", f.WEEKLY_MIN, f.weeks_date),
                              ("next_months", f.MONTHLY_LOW, f.months_date),
                              ("seasons", f.SEASON_MONTHS, f.months_date)):
        have = out["complete_weeks"] if when is f.weeks_date else out["complete_months"]
        if have < needed:
            assert waits[key]["available_from"] == (when(start, needed).isoformat() if start else None), key
        else:
            assert key not in waits
    assert waits["purchase_quantity"]["state"] == "not_available"


async def test_forecast_permissions(client, admin_token):
    h = _h(admin_token)
    none = await _user(client, h, ["inventory:read"])
    assert (await client.get("/api/analytics/forecast", headers=none)).status_code == 403
    seller = await _user(client, h, ["sale:read"])
    out = (await client.get("/api/analytics/forecast", headers=seller, params={"refresh": True})).json()
    assert out["stock"] is None and not {"stock", "unsold"} & {w["key"] for w in out["waiting"]}
    keeper = await _user(client, h, ["sale:read", "inventory:read"])
    out = (await client.get("/api/analytics/forecast", headers=keeper, params={"refresh": True})).json()
    assert out["stock"] is not None or "stock" in {w["key"] for w in out["waiting"]}
    f.clear_cache()


async def test_reserved_and_order_pieces_are_not_open_stock(client, admin_token):
    """A piece reserved for a Product Order stays in stock (the Stock Report counts it) but is not available;
    its delivery bill is a sale of the category, not consumption of open stock."""
    from tests.test_product_orders import deliver, ok, order, ready
    from tests.test_tagging_phase3 import _stored
    from tests.test_purchase_transaction_type import _ctx
    from tests.test_sales import weight_pieces
    from app.core.database import AsyncSessionLocal
    h = _h(admin_token)
    c = await _ctx(client, h)
    (piece,) = await weight_pieces(client, h, c)
    today = business_today()

    async def snap():
        async with AsyncSessionLocal() as s:
            return ((await series.category_stock(s, today, today)).get(c["cat"]),
                    (await series.category_sold(s, today, today)).get(c["cat"], ("", 0, D(0)))[1],
                    (await series.category_sold(s, today, today, from_stock=True)).get(c["cat"], ("", 0, D(0)))[1])

    before = await snap()
    o = await order(client, h, c)
    await ok(client, h, f"/{o['id']}/link", {"order_item_id": o["items"][0]["id"],
                                             "tag_number": (await _stored(piece)).tag_number})
    held = await snap()
    assert held[0][1] == before[0][1] and held[0][2] == before[0][2] + 1          # still in stock, now reserved
    assert (held[0][3], held[0][4]) == (before[0][3] - 1, before[0][4] - 1)     # no longer available
    o2 = await ready(client, h, c)
    r = await deliver(client, h, o2, ["6000"])
    assert r.status_code == 201, r.text
    after = await snap()
    assert after[1] == held[1] + 1 and after[2] == held[2]                        # a sale, not from open stock
