"""Helpers for the GST register tests (Phase 1B): a movable business date, the register switched on, and short ways to
read a bill's documents.

Documents can never be deleted, so a test ends by removing the options and the registration: the other tests then run
as before the register.
"""
import datetime as dt
import itertools
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import delete, update

from app.common import dates
from app.common.dates import business_today
from tests.test_gst_registration import _enter
from tests.test_purchase_transaction_type import _h
from tests.test_sales import _db
from tests.test_sales import bill as _bill

D = Decimal
GSTIN, OTHER_STATE, SAME_STATE = "36ABCDE1234F1Z1", "27AAPFU0939F1ZV", "36AABCU9603R1ZO"


class Clock:
    """Moves ``business_today`` for the whole application (every module reads ``app.common.dates``)."""

    def __init__(self, monkeypatch, years: int = 0):
        """``years``: a later financial year. A filed month stays filed, so a test that files needs a year of its own."""
        self.monkeypatch = monkeypatch
        first = (business_today().replace(day=1) + dt.timedelta(days=62)).replace(day=1)
        first = first.replace(year=first.year + years)
        # Three whole months in one financial year: April to June, or the next months that fit.
        while first.month in (1, 2, 3, 4) or (first.month > 10):
            first = (first + dt.timedelta(days=32)).replace(day=1)
        self.first = first
        self.go(0)

    def month(self, n: int) -> dt.date:
        d = self.first
        for _ in range(n):
            d = (d + dt.timedelta(days=32)).replace(day=1)
        return d

    def go(self, month: int, day: int = 10) -> dt.date:
        now = self.month(month).replace(day=day)
        self.today = now

        class _DateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime(now.year, now.month, now.day, 12, tzinfo=tz)

        class _Shim:
            datetime, timedelta, timezone, date = _DateTime, dt.timedelta, dt.timezone, dt.date
        self.monkeypatch.setattr(dates, "dt", _Shim)
        assert dates.business_today() == now
        return now

    def period(self, n: int = 0) -> str:
        return f"{self.month(n):%Y-%m}"


async def option(key: str, value: str, start: dt.date) -> None:
    from app.modules.gst.document_models import GstOption
    await _db(lambda s: _add(s, GstOption(option_key=key, value=value, valid_from=start, reason="Test option")))


async def _add(s, row):
    s.add(row)
    await s.flush()


async def clean() -> None:
    from app.modules.gst.document_models import GstOption
    from app.modules.gst.models import GstRegistration
    from app.modules.itc.models import ItcDocument
    await _db(lambda s: s.execute(delete(GstOption)))
    await _db(lambda s: s.execute(delete(GstRegistration)))
    # Credit records stay too: without a last day, an unpaid invoice of one test never holds up a later test's GSTR-3B.
    await _db(lambda s: s.execute(update(ItcDocument).values(last_day_180=None)))


@pytest_asyncio.fixture
async def clock(client, admin_token, monkeypatch):
    """The register runs from the first day of month 0; today is its 10th."""
    await clean()
    await _enter(client, _h(admin_token))
    c = Clock(monkeypatch)
    await option("register", "on", c.first)
    yield c
    await clean()


# ``test_receipt_numbers`` expects to be the only one posting in 2041 to 2048, and ``test_instance_numbers`` in 2081 to 2090 (a
# number shows two digits of the year).
_years = (n for n in itertools.count(2) if (business_today().year + n) % 100 not in (*range(39, 50), *range(80, 92)))
_early_years = iter([1])


@pytest.fixture
def this_century():
    """For a test whose screen takes only years of 20xx: ``filing_clock`` then gives it a year kept free for it."""


def _later_centuries(monkeypatch) -> None:
    """The GSTR-2B reader rightly refuses a month outside 20xx, but one run has more filing tests than years are left before
    2100. Only the century of a test's later year is read here; everything else is the reader's own check."""
    from app.modules.itc import gstr2b_file
    read = gstr2b_file._month

    def month(v: str, where: str) -> str:
        if v[2:4] not in ("21", "22"):
            return read(v, where)
        return v[2:4] + read(f"{v[:2]}20{v[4:]}", where)[2:]
    monkeypatch.setattr(gstr2b_file, "_month", month)


@pytest_asyncio.fixture
async def filing_clock(client, admin_token, monkeypatch, request):
    """Like ``clock``, in a financial year no other test uses."""
    await clean()
    await _enter(client, _h(admin_token))
    c = Clock(monkeypatch, next(_early_years if "this_century" in request.fixturenames else _years))
    if c.first.year >= 2099:
        _later_centuries(monkeypatch)
    await option("register", "on", c.first)
    yield c
    await clean()


def bill(party_id, product_ids, **kw):
    """A bill body whose due date follows the movable clock."""
    return _bill(party_id, product_ids, **{"due_date": str(business_today() + dt.timedelta(days=30)), **kw})


async def documents(client, h, sale_id) -> list[dict]:
    r = await client.get(f"/api/sales/{sale_id}/documents", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def short(rows: list[dict]) -> list[tuple]:
    """(type, revision, status, taxable, GST, total) of the tax documents."""
    return [(r["doc_type"], r["revision_no"], r["status"], r["taxable"], str(D(r["cgst"]) + D(r["sgst"]) + D(r["igst"])),
             r["total"]) for r in rows if r["statutory"]]


async def copy(client, h, document_id) -> dict:
    r = await client.get(f"/api/gst/documents/{document_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def net(client, h, sale_id) -> dict[str, Decimal]:
    """What the bill's documents add up to (invoices and debit notes less credit notes)."""
    live = [r for r in await documents(client, h, sale_id) if r["status"] == "issued" and r["statutory"]]
    return {k: sum((D(r[k]) * (-1 if r["doc_type"] == "CN" else 1) for r in live), D("0"))
            for k in ("taxable", "cgst", "sgst", "igst", "total")}
