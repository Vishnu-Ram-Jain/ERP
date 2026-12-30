"""One fixed date for every test run (owner 2026-12-30): a run that passes midnight, or happens on the last day of a month or a
financial year, gives the same answers as any other.

The clock of the program and of the test database starts at ``START`` and runs on from there. Only the tests load this file. What
a token or a second step compares with the real clock (``REAL``) stays on the real clock.
"""
import datetime as _dt
import sys
import types

IST = _dt.timezone(_dt.timedelta(hours=5, minutes=30))
START = _dt.datetime(2026, 12, 29, 10, 0, tzinfo=IST)
AHEAD = _dt.datetime.now(_dt.timezone.utc) - START                       # by how much the real clock is ahead of the tests' clock
REAL = {"app.core.security"}                                             # PyJWT checks the end of a token with the real clock


class _Meta(type(_dt.datetime)):
    def __instancecheck__(cls, value):
        return isinstance(value, _dt.datetime)


class _DateTime(_dt.datetime, metaclass=_Meta):
    @classmethod
    def now(cls, tz=None):
        return _dt.datetime.now(tz) - AHEAD


clock = types.ModuleType("datetime")
clock.__dict__.update(_dt.__dict__)
clock.datetime = _DateTime


def now(tz=_dt.timezone.utc) -> _dt.datetime:
    """The time of the tests' clock, for a test that needs it itself."""
    return _dt.datetime.now(tz) - AHEAD


def install() -> None:
    """Give every module of the program the tests' clock. Called once, after the program is imported."""
    for name, module in list(sys.modules.items()):
        if name.startswith("app.") and name not in REAL and getattr(module, "dt", None) is _dt:
            module.dt = clock


# now() in the test database: the program's tables use it for their times.
SQL = ("CREATE FUNCTION public.now() RETURNS timestamptz LANGUAGE sql STABLE AS "
       f"$$SELECT pg_catalog.now() - interval '{AHEAD.total_seconds():.0f} seconds'$$")
