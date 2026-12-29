"""The shop's business date, from the configured business timezone (``settings.timezone``,
default "Asia/Kolkata"), so "today" does not depend on the server machine's clock zone."""
import datetime as dt
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings

# Windows has no system timezone database (and the optional ``tzdata`` package is not
# installed), so ZoneInfo("Asia/Kolkata") can be unavailable. India has used a fixed
# UTC+05:30 offset with no daylight saving since 1945, so this fallback is exact.
_IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")
_IST_NAMES = {"Asia/Kolkata", "Asia/Calcutta"}


@lru_cache
def business_tz() -> dt.tzinfo:
    try:
        return ZoneInfo(settings.timezone)
    except ZoneInfoNotFoundError:
        if settings.timezone in _IST_NAMES:
            return _IST
        raise


def business_today() -> dt.date:
    return dt.datetime.now(business_tz()).date()


def fy_code(day: dt.date) -> str:
    """The Indian financial year (April-March) of a date: 2026-27 -> '2627'."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"
