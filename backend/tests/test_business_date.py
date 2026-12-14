"""ERP-DEV-081: business dates are the shop's calendar date (``settings.timezone``, IST), never
the server machine's. Deterministic: the clock is pinned, so these pass at any time of day and
on a machine in any time zone (CI runs in UTC; 19:06 UTC is already the next day in IST)."""
import datetime as dt
import types
import uuid

from app.common import dates
from app.modules.customers import service as customers_service
from app.modules.inventory import service as inventory_service
from app.modules.purchases.receipts import fy_code


def _pin_clock(monkeypatch, utc_instant: dt.datetime):
    class _Pinned(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return utc_instant.astimezone(tz) if tz else utc_instant.replace(tzinfo=None)

    monkeypatch.setattr(dates, "dt", types.SimpleNamespace(datetime=_Pinned))


def test_shop_date_is_ist_when_utc_is_still_the_previous_day(monkeypatch):
    _pin_clock(monkeypatch, dt.datetime(2026, 12, 12, 19, 6, tzinfo=dt.timezone.utc))   # 00:36 IST
    assert dates.business_today() == dt.date(2026, 12, 13)


def test_financial_year_follows_the_shop_date_at_the_year_boundary(monkeypatch):
    # 31 March 18:30 UTC is 1 April 00:00 IST: the new financial year has started in the shop.
    _pin_clock(monkeypatch, dt.datetime(2027, 3, 31, 18, 30, tzinfo=dt.timezone.utc))
    assert dates.business_today() == dt.date(2027, 4, 1)
    assert fy_code(dates.business_today()) == "2728"
    _pin_clock(monkeypatch, dt.datetime(2027, 3, 31, 18, 29, tzinfo=dt.timezone.utc))
    assert fy_code(dates.business_today()) == "2627"


def test_piece_age_counts_from_the_shop_date(monkeypatch):
    monkeypatch.setattr(inventory_service, "business_today", lambda: dt.date(2026, 12, 13))
    assert inventory_service._age_days(dt.date(2026, 12, 12)) == 1
    assert inventory_service._age_days(dt.date(2026, 12, 14)) == 0     # never negative
    assert inventory_service._age_days(None) == 0


async def test_customer_enrolment_defaults_to_the_shop_date(client, admin_token, monkeypatch):
    # (A dealer's Enroll Date is required by the API; its service default is only a fallback.)
    h = {"Authorization": f"Bearer {admin_token}"}
    shop_day = dt.date(2031, 1, 2)
    monkeypatch.setattr(customers_service, "business_today", lambda: shop_day)

    types_ = (await client.get("/api/lookups/customer_type", headers=h)).json()
    mobile = "9" + str(uuid.uuid4().int)[:9]
    r = await client.post("/api/customers", headers=h, json={
        "name": "Shop Date", "mobile": mobile, "pincode": "500089",
        "customer_type_id": next(t["id"] for t in types_ if t["label"] == "Customer")})
    assert r.status_code == 201, r.text
    assert r.json()["enroll_date"] == shop_day.isoformat()

