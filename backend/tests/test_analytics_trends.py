"""Business analytics, Business Trends (ERP-DEV-098 Phase 1; docs/ANALYTICS_MODULE.md §3–§4).

Two kinds of test:
* the comparison and coverage rules, as pure functions with worked examples;
* the API: every figure equals its Reports counterpart for the same period (reconciliation), and
  moves exactly as the bills a test makes (the shared test database: deltas on today's period).
"""
import datetime as dt
from decimal import Decimal as D


from app.common.dates import business_today
from app.modules.analytics import coverage as cov
from app.modules.analytics import trends as analytics_trends
from tests.test_coupons_redemption import shop, used  # noqa: F401  (``shop`` is a fixture)
from tests.test_dealer_sale_settlement import dealer_bill
from tests.test_dealer_ledger import _dealer
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import bill, cancel, customer, piece_piece, saved
from tests.test_sales_edit import edit
from tests.test_repair_orders import bill_repair, repair
from tests.test_product_orders import cash as repair_cash

TODAY = business_today()
DAY = {"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()}
d = dt.date


async def trends(client, h, refresh=True, **period):
    r = await client.get("/api/analytics/trends", headers=h, params={**(period or DAY), "refresh": refresh})
    assert r.status_code == 200, r.text
    return r.json()


async def report(client, h, name, **params):
    r = await client.get(f"/api/reports/{name}", headers=h, params={**DAY, **params})
    assert r.status_code == 200, r.text
    return r.json()


def n(v) -> D:
    return D(str(v))


# ================================================================= rules (pure)
def test_previous_period():
    """Calendar-aligned comparisons (owner 2026-12-27; ANALYTICS_MODULE §3.4 rule 1)."""
    W, M, F = cov.WEEK, cov.MONTH, cov.FY
    # This Week / Last Week: the same weekdays of the week before.
    assert cov.previous_period(d(2026, 12, 21), d(2026, 12, 23), W) == (d(2026, 12, 14), d(2026, 12, 16))  # Mon–Wed
    assert cov.previous_period(d(2026, 12, 21), d(2026, 12, 27), W) == (d(2026, 12, 14), d(2026, 12, 20))
    assert cov.previous_period(d(2026, 12, 28), d(2027, 1, 1), W) == (d(2026, 12, 21), d(2026, 12, 25))    # over New Year
    # This Month: the same dates of the month before.
    assert cov.previous_period(d(2026, 12, 1), d(2026, 12, 27), M) == (d(2026, 11, 1), d(2026, 11, 27))
    assert cov.previous_period(d(2027, 1, 1), d(2027, 1, 5), M) == (d(2026, 12, 1), d(2026, 12, 5))        # over New Year
    # ... a shorter month before stops at its last day.
    assert cov.previous_period(d(2027, 3, 1), d(2027, 3, 29), M) == (d(2027, 2, 1), d(2027, 2, 28))
    assert cov.previous_period(d(2027, 3, 1), d(2027, 3, 30), M) == (d(2027, 2, 1), d(2027, 2, 28))
    assert cov.previous_period(d(2028, 3, 1), d(2028, 3, 29), M) == (d(2028, 2, 1), d(2028, 2, 29))        # leap year
    assert cov.previous_period(d(2027, 5, 1), d(2027, 5, 30), M) == (d(2027, 4, 1), d(2027, 4, 30))
    # ... a complete month (Last Month, or This Month on its last day) against the complete month before.
    assert cov.previous_period(d(2027, 4, 1), d(2027, 4, 30), M) == (d(2027, 3, 1), d(2027, 3, 31))
    assert cov.previous_period(d(2027, 3, 1), d(2027, 3, 31), M) == (d(2027, 2, 1), d(2027, 2, 28))
    assert cov.previous_period(d(2027, 2, 1), d(2027, 2, 28), M) == (d(2027, 1, 1), d(2027, 1, 31))
    # This FY: the same dates of the year before; the end of February maps to the end of February.
    assert cov.previous_period(d(2027, 4, 1), d(2027, 12, 27), F) == (d(2026, 4, 1), d(2026, 12, 27))
    assert cov.previous_period(d(2027, 4, 1), d(2028, 2, 29), F) == (d(2026, 4, 1), d(2027, 2, 28))
    assert cov.previous_period(d(2028, 4, 1), d(2029, 2, 28), F) == (d(2027, 4, 1), d(2028, 2, 29))
    assert cov.previous_period(d(2027, 4, 1), d(2028, 3, 31), F) == (d(2026, 4, 1), d(2027, 3, 31))        # a whole FY
    # Custom: the same number of days, ending the day before.
    assert cov.previous_period(d(2026, 12, 21), d(2026, 12, 23)) == (d(2026, 12, 18), d(2026, 12, 20))
    assert cov.previous_period(d(2026, 12, 1), d(2026, 12, 27)) == (d(2026, 11, 4), d(2026, 11, 30))
    assert cov.previous_period(d(2026, 12, 27), d(2026, 12, 27)) == (d(2026, 12, 26), d(2026, 12, 26))


def test_a_basis_needs_its_shape():
    assert cov.basis_error(d(2026, 12, 21), d(2026, 12, 27), cov.WEEK) is None
    assert cov.basis_error(d(2026, 12, 22), d(2026, 12, 27), cov.WEEK)                 # not a Monday
    assert cov.basis_error(d(2026, 12, 21), d(2026, 12, 28), cov.WEEK)                 # into the next week
    assert cov.basis_error(d(2026, 12, 1), d(2026, 12, 27), cov.MONTH) is None
    assert cov.basis_error(d(2026, 12, 2), d(2026, 12, 27), cov.MONTH)
    assert cov.basis_error(d(2026, 11, 1), d(2026, 12, 1), cov.MONTH)
    assert cov.basis_error(d(2026, 4, 1), d(2027, 3, 31), cov.FY) is None
    assert cov.basis_error(d(2026, 4, 1), d(2027, 4, 1), cov.FY)
    assert cov.basis_error(d(2026, 4, 2), d(2026, 12, 27), cov.FY)
    assert cov.basis_error(d(2026, 4, 2), d(2026, 12, 27), cov.CUSTOM) is None
    assert cov.basis_error(d(2026, 4, 2), d(2026, 12, 27), "year")


def test_complete_weeks():
    start = d(2026, 12, 15)                                      # a Tuesday: its week is partial
    assert cov.complete_weeks(None, d(2027, 1, 1)) == 0
    assert cov.complete_weeks(start, d(2026, 12, 27)) == 0       # 21–27 Dec ends today, not before it
    assert cov.complete_weeks(start, d(2026, 12, 28)) == 1
    assert cov.complete_weeks(start, d(2027, 2, 15)) == 8        # 21-12-2026 to 14-02-2027
    assert cov.complete_weeks(d(2026, 12, 21), d(2026, 12, 28)) == 1   # starting on a Monday counts that week


def test_comparison_state():
    start = d(2026, 12, 15)
    assert cov.comparison_state(None, d(2027, 1, 1)) == cov.NO_HISTORY
    assert cov.comparison_state(start, d(2026, 12, 1)) == cov.NO_HISTORY     # previous period before D0
    assert cov.comparison_state(start, d(2026, 12, 15)) == cov.OK             # starts on D0
    assert cov.comparison_state(start, d(2027, 1, 1), 20, 20) == cov.OK
    assert cov.comparison_state(start, d(2027, 1, 1), 20, 19) == cov.TOO_FEW
    assert cov.comparison_state(start, d(2027, 1, 1), 19, 40) == cov.TOO_FEW
    assert cov.comparison_state(start, d(2026, 12, 1), 50, 50) == cov.NO_HISTORY


def test_change_direction_and_share():
    assert cov.change_pct(D("642300"), D("573500")) == D("12.00")
    assert cov.change_pct(D("100"), D("300")) == D("-66.67")                  # half-up at 2 dp
    assert cov.change_pct(D("1"), D("0")) is None                             # never divides by 0
    assert [cov.direction(D(x)) for x in ("5.00", "-5.00", "5.01", "-5.01")] == ["same", "same", "up", "down"]
    assert cov.direction(None) is None
    assert cov.share_pct(D("1"), D("3")) == D("33.33") and cov.share_pct(D("1"), D("0")) is None


# ================================================================= API
async def test_trends_reconcile_with_the_sales_report(client, admin_token):
    """Every Phase 1 figure is the Reports figure of the same period (to the paisa)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [await piece_piece(client, h, c, price="900")], silver_rate=None,
                                payments=[{"mode": "UPI", "amount": "500"}]))
    await dealer_bill(client, h, await _dealer(client, h))
    t, rep = (await trends(client, h))["sales"], await report(client, h, "sales")
    cust_rep = await report(client, h, "sales", party_type="customer")
    owed = await report(client, h, "customer-outstanding")
    pl = await report(client, h, "profit-loss")
    rv = rep["revenue"]
    assert n(t["net_sales"]["value"]) == n(rv["taxable"]) == n(pl["net_sales"])
    assert n(t["discount"]["value"]) == n(pl["discount"]) and n(t["gross_sales"]) == n(pl["gross_sales"])
    assert t["bills"]["value"] == rv["bills"] and t["items"]["value"] == rep["extra"]["pieces"]
    assert n(t["gross_sales"]) == n(rv["subtotal"]) and n(t["discount"]["value"]) == n(rv["discount"])
    assert n(t["exchange_applied"]) == n(rv["exchange_applied"]) and n(t["bill_total"]) == n(rv["bill_total"])
    assert t["customer_bills"] == cust_rep["revenue"]["bills"] < rv["bills"]       # the dealer bill is left out
    assert n(t["average_bill"]["value"]) == (n(cust_rep["revenue"]["taxable"]) / cust_rep["revenue"]["bills"]).quantize(D("0.01"))
    assert n(t["money_collected"]["value"]) == n(rep["extra"]["net_received"])
    assert [(m["mode"], n(m["net"])) for m in t["collections"]] == [(m["mode"], n(m["net"])) for m in rep["collections"]]
    cats = {x["category"]: x for x in t["categories"]}
    assert {r["category"]: n(r["value"]) for r in rep["by_category"]} == {k: n(v["value"]) for k, v in cats.items()}
    assert sum(n(x["value"]) for x in t["categories"]) + n(t["category_adjustment"]) == n(rv["taxable"])
    assert n(t["weight_sold"]) == sum(n(r["net_wt"]) for r in rep["by_category"])
    day = next(p for p in t["daily"] if p["date"] == TODAY.isoformat())
    assert (n(day["net_sales"]), day["bills"]) == (n(rv["taxable"]), rv["bills"])
    assert n(t["to_collect"]["receivable"]) == n(owed["receivable"])
    assert (n(t["to_collect"]["overdue"]), t["to_collect"]["overdue_bills"]) == (n(owed["overdue"]), owed["overdue_bills"])


async def test_trends_move_with_bills_and_cancellations(client, admin_token):
    """Worked example: two customer bills (₹500 and ₹800 pieces) and a cancellation."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b = await piece_piece(client, h, c, price="500"), await piece_piece(client, h, c, price="800")
    before = (await trends(client, h))["sales"]
    s1 = await saved(client, h, bill(cust, [a], silver_rate=None))
    s2 = await saved(client, h, bill(cust, [b], silver_rate=None, payments=[{"mode": "Cash", "amount": "300"}]))
    after = (await trends(client, h))["sales"]
    taxable = n(s1["taxable_value"]) + n(s2["taxable_value"])
    assert n(after["net_sales"]["value"]) - n(before["net_sales"]["value"]) == taxable
    assert after["bills"]["value"] - before["bills"]["value"] == 2
    assert after["items"]["value"] - before["items"]["value"] == 2
    assert after["customer_bills"] - before["customer_bills"] == 2
    assert n(after["money_collected"]["value"]) - n(before["money_collected"]["value"]) == D("300")
    assert n(after["to_collect"]["receivable"]) - n(before["to_collect"]["receivable"]) == n(s1["amount_due"]) + n(s2["amount_due"])
    r = await cancel(client, h, s2["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    later = (await trends(client, h))["sales"]
    assert n(later["net_sales"]["value"]) - n(before["net_sales"]["value"]) == n(s1["taxable_value"])
    assert later["bills"]["value"] - before["bills"]["value"] == 1          # a cancelled bill counts nothing


async def test_an_edited_bill_counts_as_edited(client, admin_token):
    """A bill edited to a 5 % discount: Trends move with the edit exactly as Sales Report does."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [await piece_piece(client, h, c, price="2000")], silver_rate=None,
                                    discount_mode="percent", discount_pct="2", due_date=TODAY.isoformat()))
    before, rep0 = (await trends(client, h))["sales"], (await report(client, h, "sales"))["revenue"]
    r = await edit(client, h, s, discount_pct="5")
    assert r.status_code == 200, r.text
    e = r.json()
    after, rep1 = (await trends(client, h))["sales"], (await report(client, h, "sales"))["revenue"]
    moved = n(e["taxable_value"]) - n(s["taxable_value"])
    assert moved == D("-60.00")                                                   # 2,000 × (5 % − 2 %)
    assert n(after["net_sales"]["value"]) - n(before["net_sales"]["value"]) == moved
    assert n(after["discount"]["value"]) - n(before["discount"]["value"]) == D("60.00")
    assert after["bills"]["value"] == before["bills"]["value"]                    # still one bill
    assert (n(after["net_sales"]["value"]), n(after["discount"]["value"])) == (n(rep1["taxable"]), n(rep1["discount"]))
    assert n(before["net_sales"]["value"]) == n(rep0["taxable"])


async def test_a_repair_bill_is_its_own_category(client, admin_token):
    """The owner's repair example: a 1,000 charge is 1,000 of net sales under Repair Services, no pieces."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = (await trends(client, h))["sales"]
    r = await bill_repair(client, h, await repair(client, h, c), payments=repair_cash("880", "UPI"))
    assert r.status_code == 201, r.text
    after = (await trends(client, h))["sales"]
    rep = await report(client, h, "sales")
    assert n(after["net_sales"]["value"]) - n(before["net_sales"]["value"]) == D("1000.00")
    assert after["items"]["value"] == before["items"]["value"]                    # a repair sells no piece
    cat = lambda t: next((x for x in t["categories"] if x["category"] == "Repair Services"), None)  # noqa: E731
    assert n(cat(after)["value"]) - (n(cat(before)["value"]) if cat(before) else 0) == D("1000.00")
    assert cat(after)["pieces"] == 0
    assert n(cat(after)["value"]) == next(n(x["value"]) for x in rep["by_category"] if x["category"] == "Repair Services")
    assert n(after["money_collected"]["value"]) == n(rep["extra"]["net_received"])
    # Cancel it: a cancelled repair bill leaves the trends, and today's shared data keeps one repair bill
    # (test_repair_orders::test_the_owners_example expects only its own).
    x = await cancel(client, h, r.json()["id"], settlement="credit")
    assert x.status_code == 200, x.text
    assert n((await trends(client, h))["sales"]["net_sales"]["value"]) == n(before["net_sales"]["value"])


async def test_a_coupon_is_a_discount(client, shop):  # noqa: F811
    """The owner's coupon example: 3,000 + 2,000 of items, a 500 coupon: 500 discount, 4,500 net sales."""
    before = (await trends(client, shop.h))["sales"]
    await used(client, shop)
    after = (await trends(client, shop.h))["sales"]
    assert n(after["discount"]["value"]) - n(before["discount"]["value"]) == D("500")
    assert n(after["net_sales"]["value"]) - n(before["net_sales"]["value"]) == D("4500")
    assert n(after["gross_sales"]) - n(before["gross_sales"]) == D("5000")


async def test_comparison_follows_the_history(client, admin_token):
    h = _h(admin_token)
    t = await trends(client, h)
    start = t["coverage"]["records_start"]
    assert start is not None and start <= TODAY.isoformat()
    cmp, s = t["comparison"], t["sales"]
    assert (cmp["date_from"], cmp["date_to"]) == tuple(x.isoformat() for x in cov.previous_period(TODAY, TODAY))
    prev = await report(client, h, "sales", date_from=cmp["date_from"], date_to=cmp["date_to"])
    expected = cov.comparison_state(d.fromisoformat(start), d.fromisoformat(cmp["date_from"]),
                                    s["bills"]["value"], prev["revenue"]["bills"])
    assert cmp["state"] == expected
    if expected == cov.OK:
        assert n(s["net_sales"]["previous"]) == n(prev["revenue"]["taxable"]) and s["previous_daily"]
    else:
        assert s["net_sales"]["previous"] is None and s["net_sales"]["direction"] is None and s["previous_daily"] is None
    assert t["coverage"]["early"] == (t["coverage"]["complete_weeks"] < cov.EARLY_WEEKS)

    # A period before the first bill: nothing is drawn and nothing is compared.
    old = await trends(client, h, date_from="2000-01-03", date_to="2000-01-09")
    assert old["comparison"]["state"] == cov.NO_HISTORY
    assert all(p["net_sales"] is None for p in old["sales"]["daily"]) and len(old["sales"]["daily"]) == 7
    assert old["sales"]["bills"]["value"] == 0 and old["sales"]["average_bill"]["value"] is None


async def test_cache_and_refresh(client, admin_token):
    h = _h(admin_token)
    analytics_trends.clear_cache()
    first = await trends(client, h, refresh=False)
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [await piece_piece(client, h, await _ctx(client, h))], silver_rate=None))
    cached = await trends(client, h, refresh=False)
    assert cached == first                                                   # figures up to 5 minutes old
    fresh = await trends(client, h, refresh=True)
    assert fresh["sales"]["bills"]["value"] == first["sales"]["bills"]["value"] + 1
    assert fresh["generated_at"] > first["generated_at"]


async def test_permissions_and_period(client, admin_token):
    h = _h(admin_token)
    nobody = await _user(client, h, [])
    assert (await client.get("/api/analytics/trends", headers=nobody, params=DAY)).status_code == 403
    stock_only = await _user(client, h, ["inventory:read"])
    t = await trends(client, stock_only)
    assert t["sales"] is None and t["coverage"]["records_start"] is not None
    seller = await _user(client, h, ["sale:read"])
    assert (await trends(client, seller))["sales"] is not None
    monday = TODAY - dt.timedelta(days=TODAY.weekday())
    week = await trends(client, h, date_from=monday.isoformat(), date_to=TODAY.isoformat(), basis="week")
    assert week["comparison"]["basis"] == "week"
    assert (week["comparison"]["date_from"], week["comparison"]["date_to"]) == (
        (monday - dt.timedelta(days=7)).isoformat(), (TODAY - dt.timedelta(days=7)).isoformat())
    month = await trends(client, h, date_from=TODAY.replace(day=1).isoformat(), date_to=TODAY.isoformat(), basis="month")
    assert month["comparison"]["date_from"] == cov.previous_period(TODAY.replace(day=1), TODAY, cov.MONTH)[0].isoformat()
    for basis, start in (("week", TODAY - dt.timedelta(days=TODAY.weekday() + 1)), ("month", TODAY.replace(day=1) - dt.timedelta(days=1)),
                         ("year", TODAY)):
        r = await client.get("/api/analytics/trends", headers=h, params={
            "date_from": start.isoformat(), "date_to": TODAY.isoformat(), "basis": basis})
        assert r.status_code == 422 and r.json()["details"]["field"] == "basis", r.text
    for bad in ({"date_from": TODAY.isoformat(), "date_to": (TODAY + dt.timedelta(days=1)).isoformat()},
                {"date_from": TODAY.isoformat(), "date_to": (TODAY - dt.timedelta(days=1)).isoformat()},
                {"date_from": (TODAY - dt.timedelta(days=366)).isoformat(), "date_to": TODAY.isoformat()}):
        assert (await client.get("/api/analytics/trends", headers=h, params=bad)).status_code == 422
