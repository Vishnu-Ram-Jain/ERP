"""Business analytics (ERP-DEV-098): how much history a figure rests on, and when a period may be
compared with the one before it. Pure functions only (no database), so every rule is unit-tested.
Specification: docs/ANALYTICS_MODULE.md §3.4 and §4.

The thresholds are the proposed values of ANALYTICS_MODULE §8 (owner decision 2 is still open);
they live here, in one place, so a change is one reviewed edit."""
import calendar
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

MIN_BILLS_TO_COMPARE = 20       # each period, for the KPI cards
MIN_PIECES_TO_COMPARE = 10      # each period, for a category
SAME_BAND_PCT = Decimal("5")    # a change within ±5 % reads "about the same"
EARLY_WEEKS = 8                 # fewer complete weeks: every comparison is an "early observation"

# Comparison states
OK = "ok"
NO_HISTORY = "no_history"       # the previous period starts before the first Silvix bill
TOO_FEW = "too_few"             # fewer than the minimum in either period

UP, DOWN, SAME = "up", "down", "same"

_PCT = Decimal("0.01")


def _month_end(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


WEEK, MONTH, FY, CUSTOM = "week", "month", "fy", "custom"
BASES = (WEEK, MONTH, FY, CUSTOM)


def _is_month_end(d: dt.date) -> bool:
    return d.day == _month_end(d.year, d.month)


def _year_earlier(d: dt.date) -> dt.date:
    """The same date a year earlier; the last day of February maps to the last day of February."""
    y = d.year - 1
    if d.month == 2 and _is_month_end(d):
        return dt.date(y, 2, _month_end(y, 2))
    return d.replace(year=y, day=min(d.day, _month_end(y, d.month)))


def basis_error(date_from: dt.date, date_to: dt.date, basis: str) -> str | None:
    """Why a period cannot be compared on this basis, or None."""
    if basis not in BASES:
        return "Choose week, month, fy or custom."
    if basis == WEEK and (date_from.weekday() != 0 or (date_to - date_from).days > 6):
        return "A week period starts on a Monday and ends in the same week."
    if basis == MONTH and (date_from.day != 1 or (date_from.year, date_from.month) != (date_to.year, date_to.month)):
        return "A month period starts on the 1st and ends in the same month."
    if basis == FY and ((date_from.month, date_from.day) != (4, 1) or date_to >= dt.date(date_from.year + 1, 4, 1)):
        return "A financial-year period starts on 1 April and ends by the next 31 March."
    return None


def previous_period(date_from: dt.date, date_to: dt.date, basis: str = CUSTOM) -> tuple[dt.date, dt.date]:
    """The period a period is compared with (ANALYTICS_MODULE §3.4 rule 1, owner 2026-12-27):

    * week  (This Week, Last Week): the same weekdays of the week before. Mon–Wed → Mon–Wed.
    * month (This Month, Last Month): the same dates of the month before. 1–27 Dec → 1–27 Nov.
      The month before may be shorter: its dates stop at its last day (1–30 Mar → 1–28 Feb).
      A complete month is compared with the complete month before (all of April → all of March).
    * fy    (This FY): the same dates of the year before. 1 Apr–27 Dec 2027 → 1 Apr–27 Dec 2026;
      the last day of February maps to the last day of February (28 Feb 2029 → 29 Feb 2028).
    * custom: the same number of days, ending the day before the period starts.
    Call ``basis_error`` first: the shape of the period is not checked here.
    """
    if basis == WEEK:
        return date_from - dt.timedelta(days=7), date_to - dt.timedelta(days=7)
    if basis == MONTH:
        end = date_from - dt.timedelta(days=1)          # the last day of the month before
        start = end.replace(day=1)
        return start, end if _is_month_end(date_to) else start.replace(day=min(date_to.day, end.day))
    if basis == FY:
        return _year_earlier(date_from), _year_earlier(date_to)
    days = (date_to - date_from).days + 1
    end = date_from - dt.timedelta(days=1)
    return end - dt.timedelta(days=days - 1), end


def complete_weeks(records_start: dt.date | None, today: dt.date) -> int:
    """Monday-to-Sunday weeks lying wholly on or after the first bill and ended before today."""
    if records_start is None:
        return 0
    first_monday = records_start + dt.timedelta(days=(7 - records_start.weekday()) % 7)
    last_sunday = today - dt.timedelta(days=today.weekday() + 1)
    if last_sunday < first_monday:
        return 0
    return ((last_sunday - first_monday).days + 1) // 7


def comparison_state(records_start: dt.date | None, previous_from: dt.date,
                     current_bills: int | None = None, previous_bills: int | None = None) -> str:
    """OK only when the whole previous period has records and both periods have enough bills."""
    if records_start is None or previous_from < records_start:
        return NO_HISTORY
    if current_bills is not None and previous_bills is not None and (
            current_bills < MIN_BILLS_TO_COMPARE or previous_bills < MIN_BILLS_TO_COMPARE):
        return TOO_FEW
    return OK


def change_pct(current: Decimal, previous: Decimal) -> Decimal | None:
    """(current − previous) ÷ previous × 100, 2 dp ROUND_HALF_UP; None when previous is 0."""
    if not previous:
        return None
    return ((Decimal(current) - Decimal(previous)) * 100 / Decimal(previous)).quantize(_PCT, rounding=ROUND_HALF_UP)


def direction(pct: Decimal | None) -> str | None:
    """up / down, or "same" when the change is within the ±5 % band."""
    if pct is None:
        return None
    if abs(pct) <= SAME_BAND_PCT:
        return SAME
    return UP if pct > 0 else DOWN


def share_pct(part: Decimal, whole: Decimal) -> Decimal | None:
    """part ÷ whole × 100, 2 dp ROUND_HALF_UP; None when whole is 0."""
    if not whole:
        return None
    return (Decimal(part) * 100 / Decimal(whole)).quantize(_PCT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ Phase 2
SELL_WINDOW_DAYS = 90           # K3 window (shorter while records are shorter: an early observation)
RATE_EFFECT_DAYS = 30           # K5: today's rate against the rate this many days earlier
TOP_CUSTOMERS = 10              # C3
FIRST_READY_MONTHS = 6          # C2 is an early observation before this many complete months of records
SHARED_MIN_BILLS = 20           # walk-in check (owner 2026-12-27): a record with at least this many bills
SHARED_MIN_SHARE_PCT = Decimal("10")   # ... and at least this share of the period's customer bills
MARGIN_MIN_COVERAGE_PCT = Decimal("80")  # G2: the margin is hidden below this cost coverage (§3.3, §8)
MONTHLY_READY_MONTHS = 6        # G6 is an early observation before this many complete months of records


def complete_months(records_start: dt.date | None, today: dt.date) -> int:
    """Calendar months lying wholly on or after the first bill and ended before today."""
    if records_start is None:
        return 0
    y, m = records_start.year, records_start.month
    if records_start.day != 1:
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    first = y * 12 + m - 1
    last = today.year * 12 + today.month - 2          # the month before today's month
    return max(0, last - first + 1)


def sell_window(records_start: dt.date | None, today: dt.date) -> tuple[dt.date, int]:
    """K3: (first day, days) of the window ending today: 90 days, or since the first bill if later."""
    start = today - dt.timedelta(days=SELL_WINDOW_DAYS - 1)
    if records_start is not None and records_start > start:
        start = records_start
    return start, (today - start).days + 1


def week_spans(date_from: dt.date, date_to: dt.date) -> list[tuple[dt.date, dt.date]]:
    """K6: the Monday–Sunday weeks touching the period, each clipped to it."""
    out, a = [], date_from
    while a <= date_to:
        b = min(a + dt.timedelta(days=6 - a.weekday()), date_to)
        out.append((a, b))
        a = b + dt.timedelta(days=1)
    return out


def is_shared_record(bills: int, customer_bills: int) -> bool:
    """Walk-in check: at least 20 bills and at least 10 % of the period's customer bills."""
    return (bills >= SHARED_MIN_BILLS and customer_bills > 0
            and Decimal(bills) * 100 >= SHARED_MIN_SHARE_PCT * customer_bills)


def month_is_partial(month: str, date_from: dt.date, date_to: dt.date) -> bool:
    """G6: a month ("YYYY-MM") the period covers only in part is marked as partial."""
    y, m = int(month[:4]), int(month[5:7])
    return date_from > dt.date(y, m, 1) or date_to < dt.date(y, m, _month_end(y, m))


# ------------------------------------------------------------------ Phase 5 (insights, ANALYTICS_MODULE §9)
# Owner approval 2026-12-29. Comparison insights: the last 4 complete Monday–Sunday weeks against the 4 before.
INSIGHT_WINDOW_WEEKS = 4
INSIGHT_MIN_WEEKS = 8           # both windows wholly after the first bill
CLEAR_CHANGE_K = Decimal("2.5")  # a change is shown only when it is at least 2.5 × its bill-to-bill variation
CATEGORY_CHANGE_PCT = Decimal("20")      # GW1 / NA1, with ≥ MIN_PIECES_TO_COMPARE pieces in each window
SALES_CHANGE_PCT = Decimal("10")         # GW2 / NA13, with ≥ MIN_BILLS_TO_COMPARE bills in each window
DISCOUNT_RISE_POINTS = Decimal("1")      # NA6, with ≥ MIN_BILLS_TO_COMPARE bills in each window
MARGIN_CHANGE_POINTS = Decimal("3")      # GW4 / NA7, with cost coverage ≥ MARGIN_MIN_COVERAGE_PCT in both windows
MIN_KNOWN_COST_BILLS = 20                # ... and at least this many bills with a known cost in each window
BOUGHT_OVER_SOLD_PCT = Decimal("15")     # NA8: in each of the last 2 complete calendar months
BOUGHT_MONTHS = 2
BOUGHT_MIN_BILLS = MIN_BILLS_TO_COMPARE  # NA8, each month: Sales Bills ``totals.bills`` ≥ 20 ...
BOUGHT_MIN_PIECES = 20                   # ... and ``totals.items`` ≥ 20 (an activity threshold, owner 2026-12-29)
NO_COST_DAYS = 28                        # NA10: the 28 days ending yesterday (from the first bill if later)
INACTIVE_DAYS = 120                      # NA11: no active bill, order or savings payment for this many days
INACTIVE_MIN_RECORD_DAYS = 180           # ... shown only after this many days of records
INACTIVE_MIN_BILL_DATES = 2              # a regular customer: active bills on at least 2 different dates
INACTIVE_MAX_NAMES = 20
INSIGHTS_CACHE_SECONDS = 300


def insight_windows(today: dt.date) -> tuple[tuple[dt.date, dt.date], tuple[dt.date, dt.date]]:
    """(earlier, latest) 4-week windows: the latest ends on the last complete Sunday before today."""
    sunday = today - dt.timedelta(days=today.weekday() + 1)
    days = 7 * INSIGHT_WINDOW_WEEKS
    latest = (sunday - dt.timedelta(days=days - 1), sunday)
    return (latest[0] - dt.timedelta(days=days), latest[0] - dt.timedelta(days=1)), latest


def last_complete_months(today: dt.date, n: int) -> list[tuple[dt.date, dt.date]]:
    """The last ``n`` complete calendar months before today's month, oldest first."""
    out, end = [], today.replace(day=1) - dt.timedelta(days=1)
    for _ in range(n):
        out.append((end.replace(day=1), end))
        end = end.replace(day=1) - dt.timedelta(days=1)
    return out[::-1]
