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
