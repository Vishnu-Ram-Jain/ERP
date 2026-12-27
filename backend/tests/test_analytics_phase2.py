"""Business analytics Phase 2 (ERP-DEV-098; docs/ANALYTICS_MODULE.md §3.2 P1–P4, K1–K3, K5–K6, C1–C3, R1).

Pure rules with worked examples, then figures that must equal the reports they come from: Reports →
Purchase, Dealer Outstanding, Stock and Stock Ageing, Sales and the Dashboard Summary. The test
database is shared, so period figures are compared with the report for the same period, and
changes a test makes are checked as deltas."""
import datetime as dt
from decimal import Decimal as D

from app.common.dates import business_today
from app.common.money import money
from app.modules.analytics import coverage as cov
from app.modules.analytics import series
from app.modules.analytics import trends as analytics_trends
from tests._idem import tag_headers
from tests.test_dashboard import _posted_today
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h, gm_line
from tests.test_sales import bill, customer, piece_piece, saved

TODAY = business_today()
FY = (dt.date(TODAY.year if TODAY.month >= 4 else TODAY.year - 1, 4, 1), TODAY)
d = dt.date


def _p(a: dt.date, b: dt.date) -> dict:
    return {"date_from": a.isoformat(), "date_to": b.isoformat()}


async def trends(client, h, a=TODAY, b=TODAY):
    r = await client.get("/api/analytics/trends", headers=h, params={**_p(a, b), "refresh": True})
    assert r.status_code == 200, r.text
    return r.json()


async def get(client, h, path, **params):
    r = await client.get(path, headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def n(v) -> D:
    return D(str(v))


# ================================================================= rules (pure)
def test_complete_months():
    assert cov.complete_months(None, d(2027, 7, 1)) == 0
    assert cov.complete_months(d(2026, 12, 15), d(2026, 12, 27)) == 0
    assert cov.complete_months(d(2026, 12, 15), d(2027, 1, 31)) == 0    # January ends today, not before it
    assert cov.complete_months(d(2026, 12, 15), d(2027, 2, 1)) == 1     # January
    assert cov.complete_months(d(2026, 12, 15), d(2027, 6, 30)) == 5
    assert cov.complete_months(d(2026, 12, 15), d(2027, 7, 1)) == 6     # C2 Ready on 01-07-2027 (§4)
    assert cov.complete_months(d(2026, 12, 1), d(2027, 1, 1)) == 1      # a first bill on the 1st: that month counts


def test_sell_window():
    assert cov.sell_window(d(2026, 12, 15), d(2026, 12, 27)) == (d(2026, 12, 15), 13)   # since D0: early
    assert cov.sell_window(d(2026, 12, 15), d(2027, 3, 14)) == (d(2026, 12, 15), 90)
    assert cov.sell_window(d(2026, 12, 15), d(2027, 3, 15)) == (d(2026, 12, 16), 90)    # 90 days ending today
    assert cov.sell_window(None, d(2027, 3, 15)) == (d(2026, 12, 16), 90)


def test_week_spans():
    assert cov.week_spans(d(2026, 12, 1), d(2026, 12, 14)) == [          # Tue 1 Dec .. Mon 14 Dec
        (d(2026, 12, 1), d(2026, 12, 6)), (d(2026, 12, 7), d(2026, 12, 13)), (d(2026, 12, 14), d(2026, 12, 14))]
    assert cov.week_spans(d(2026, 12, 27), d(2026, 12, 27)) == [(d(2026, 12, 27), d(2026, 12, 27))]


def test_shared_record_check():
    assert cov.is_shared_record(20, 200) is True          # 20 bills, exactly 10 %
    assert cov.is_shared_record(20, 201) is False         # under 10 %
    assert cov.is_shared_record(19, 50) is False          # under 20 bills
    assert cov.is_shared_record(0, 0) is False


# ================================================================= purchases and dealers
async def test_purchases_reconcile_with_the_purchase_report(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = (await trends(client, h, *FY))["purchases"]
    await _posted_today(client, h, c, [gm_line(c, pcs=2, gross="12")])
    t = await trends(client, h, *FY)
    p, rep = t["purchases"], await get(client, h, "/api/reports/purchases", **_p(*FY))
    tot = rep["totals"]
    assert (p["purchases"], p["gross_value"], p["gross_wt"], p["pure_wt"], p["earlier_calculation"]) == (
        tot["count"], tot["gross_value"], tot["gross_wt"], tot["pure_wt"], tot["earlier_calculation"])
    assert p["purchases"] == before["purchases"] + 1 and n(p["gross_wt"]) - n(before["gross_wt"]) == D("12.000")
    mine = {(r["dealer_id"], r["purchases"], r["gross_value"], r["gross_wt"]) for r in p["by_dealer"]}
    assert mine == {(r["dealer_id"], r["purchases"], r["gross_value"], r["gross_wt"]) for r in rep["by_dealer"]}
    if n(tot["gross_value"]):
        assert abs(sum(n(r["share_pct"]) for r in p["by_dealer"]) - 100) <= D("0.01") * len(p["by_dealer"])
    # Bought vs sold, by weight: the months add up to the report's gross weight and to the sold items.
    months = p["bought_vs_sold"]
    assert months[0]["month"] == FY[0].strftime("%Y-%m") and months[-1]["month"] == TODAY.strftime("%Y-%m")
    assert sum(n(m["bought_wt"]) for m in months) == n(tot["gross_wt"])


async def test_bought_vs_sold_moves_with_a_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    pid = await piece_piece(client, h, c, price="700")
    wt = n((await get(client, h, f"/api/inventory/{pid}"))["gross_wt"])
    before = (await trends(client, h))["purchases"]["bought_vs_sold"][0]
    await saved(client, h, bill(await customer(client, h), [pid], silver_rate=None))
    after = (await trends(client, h))["purchases"]["bought_vs_sold"][0]
    assert n(after["sold_wt"]) - n(before["sold_wt"]) == wt


async def test_dealers_owed_equal_dealer_outstanding(client, admin_token):
    h = _h(admin_token)
    o = (await trends(client, h))["dealers_owed"]
    rep = await get(client, h, "/api/reports/dealer-outstanding")
    assert o == {k: rep[k] for k in ("as_of", "dealers", "money_payable", "money_receivable", "metal_payable",
                                     "metal_receivable")}


# ================================================================= stock
async def test_stock_reconciles_with_the_stock_report(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    await piece_piece(client, h, c, price="900", purchase_value="610")
    s = (await trends(client, h, *FY))["stock"]
    rep = await get(client, h, "/api/reports/stock", page_size=1)
    sm = rep["summary"]
    assert (s["as_of"], s["pieces"], s["gross_wt"], s["net_wt"]) == (rep["as_of"], sm["pieces"], sm["gross_wt"],
                                                                     sm["net_wt"])
    assert s["cost"]["known_value"] == sm["known_value"] and s["cost"]["known_pieces"] == sm["known_value_pieces"]
    assert s["cost"]["unknown_cost_pieces"] == sm["unknown_cost_pieces"]
    assert s["ageing"] == rep["ageing"]                                    # K2 is Stock Ageing's own
    assert 0 <= s["tagged_by_records_start"] <= s["pieces"]
    # K3 over its window, against Reports → Sales for the same dates.
    st = s["sell_through"]
    window = await get(client, h, "/api/reports/sales", **_p(d.fromisoformat(st["window_from"]), TODAY))
    assert (st["sold"], st["in_stock"]) == (window["extra"]["pieces"], sm["pieces"])
    assert st["pct"] == str(cov.share_pct(D(st["sold"]), D(st["sold"] + st["in_stock"])))
    assert st["early"] == (st["days"] < 90)
    # K6: the weeks add up to the Summary's "Tagged in period" and to the period's pieces sold.
    dash = await get(client, h, "/api/dashboard/summary", **_p(*FY))
    sales = await get(client, h, "/api/reports/sales", **_p(*FY))
    assert sum(w["tagged"] for w in s["pieces_by_week"]) == dash["stock"]["tagged_in_period"]
    assert sum(w["sold"] for w in s["pieces_by_week"]) == sales["extra"]["pieces"]
    assert s["pieces_by_week"][0]["date_from"] == FY[0].isoformat()
    assert s["pieces_by_week"][-1]["date_to"] == TODAY.isoformat()


async def test_cost_only_with_view_cost(client, admin_token):
    h = _h(admin_token)
    viewer = await _user(client, h, ["inventory:read"])
    s = (await trends(client, viewer))["stock"]
    assert s["cost"] is None and all(a["known_value"] is None for a in s["ageing"])
    assert s["sell_through"] is None and s["rate_effect"] is None            # need sale:read / metal_rate:read
    costed = await _user(client, h, ["inventory:read", "sale:view_cost"])
    assert (await trends(client, costed))["stock"]["cost"] is not None


async def test_rate_effect_and_rate_history(client, admin_token):
    h = _h(admin_token)
    then = TODAY - dt.timedelta(days=30)
    for day, base in ((then, "240"), (TODAY, "252.50")):
        r = await client.put("/api/metal-rates/daily", headers=h, json={"rate_date": day.isoformat(), "base_rate": base})
        assert r.status_code == 200, r.text
    c = await _ctx(client, h)
    p = await _posted_today(client, h, c, [gm_line(c, pcs=1, gross="5")])
    t = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "items": [{"gross_wt": "5.000", "mc": "10", "mc_type": "/gm", "sale_mc": "15"}]})
    assert t.status_code == 201, t.text                          # a weight-priced 92.5 piece in stock
    t = await trends(client, h, then, TODAY)
    k5 = t["stock"]["rate_effect"]
    assert (k5["rate_date"], k5["then_date"], k5["state"]) == (TODAY.isoformat(), then.isoformat(), "ok")
    rates = {}
    for day in (then, TODAY):
        rates[day] = {x["purity_id"]: n(x["rate_per_gram"]) for x in await get(
            client, h, "/api/metal-rates/daily", date=day.isoformat()) if x["rate_per_gram"] is not None}
    assert k5["rows"]
    for row in k5["rows"]:                                       # Σ net weight × (rate now − rate then), per purity
        assert (n(row["rate_then"]), n(row["rate_now"])) == (rates[then][row["purity_id"]],
                                                             rates[TODAY][row["purity_id"]])
        assert n(row["effect"]) == money(n(row["net_wt"]) * (n(row["rate_now"]) - n(row["rate_then"])))
    assert n(k5["total"]) == sum(n(r["effect"]) for r in k5["rows"])
    # R1: the base purity's rates as set, gaps left as gaps.
    r1 = t["silver_rate"]
    dates = [p["date"] for p in r1["points"]]
    assert then.isoformat() in dates and TODAY.isoformat() in dates and dates == sorted(dates)
    assert r1["points"][-1]["rate"] == "252.50" and r1["days"] == 31
    assert r1["days_without_rate"] == 31 - len(dates)


# ================================================================= customers
async def test_customers_reconcile_with_customer_bills(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = (await trends(client, h))["customers"]
    who = await customer(client, h, name="Analytics Buyer")
    for _ in range(2):
        await saved(client, h, bill(who, [await piece_piece(client, h, c, price="400")], silver_rate=None))
    cu = (await trends(client, h))["customers"]
    assert cu["buying"] == before["buying"] + 1 and cu["first_in_silvix"] == before["first_in_silvix"] + 1
    assert cu["buying"] == cu["first_in_silvix"] + cu["returning"]
    assert cu["customer_bills"] == before["customer_bills"] + 2
    party = await get(client, h, "/api/reports/sales", **_p(TODAY, TODAY), party_type="customer")
    assert (cu["customer_bills"], cu["customer_net_sales"]) == (party["revenue"]["bills"], party["revenue"]["taxable"])
    assert len(cu["top"]) <= 10 and [x["net_sales"] for x in cu["top"]] == sorted(
        (x["net_sales"] for x in cu["top"]), key=n, reverse=True)
    assert cu["top_share_pct"] == str(cov.share_pct(sum(n(x["net_sales"]) for x in cu["top"]),
                                                    n(cu["customer_net_sales"])))
    assert cu["first_early"] is True


async def test_returning_customers_and_the_shared_record(monkeypatch):
    """The split and the walk-in flag on fixed rows: (id, name, code, bills, net sales, first bill)."""
    start = d(2026, 12, 1)
    rows = [(1, "Counter", "C1", 30, D("9000.00"), d(2026, 11, 2)),     # 30 of 100 bills: flagged, still counted
            (2, "Asha", "C2", 50, D("8000.00"), d(2026, 12, 3)),
            (3, "Ravi", "C3", 20, D("3000.00"), d(2026, 12, 9))]

    async def fake(session, a, b):
        return rows
    monkeypatch.setattr(series, "customer_totals", fake)
    cu = await analytics_trends._customers(None, start, d(2026, 12, 27), d(2026, 12, 27), d(2026, 11, 2))
    assert (cu.buying, cu.first_in_silvix, cu.returning, cu.customer_bills) == (3, 2, 1, 100)
    assert cu.customer_net_sales == D("20000.00") and cu.top_share_pct == D("100.00")
    assert (cu.shared_record.customer_id, cu.shared_record.bills, cu.shared_record.share_pct) == (2, 50, D("50.00"))
    rows[1] = (2, "Asha", "C2", 5, D("8000.00"), d(2026, 12, 3))          # now 30 of 55: the counter record
    cu = await analytics_trends._customers(None, start, d(2026, 12, 27), d(2026, 12, 27), d(2026, 11, 2))
    assert cu.shared_record.customer_id == 1 and cu.buying == 3


# ================================================================= permissions
async def test_sections_follow_permissions(client, admin_token):
    h = _h(admin_token)
    full = await trends(client, h)
    assert all(full[k] is not None for k in ("sales", "purchases", "dealers_owed", "stock", "customers"))
    buyer = await _user(client, h, ["purchase:read"])
    t = await trends(client, buyer)
    assert t["purchases"] is not None and t["purchases"]["by_dealer"] is None and t["purchases"]["bought_vs_sold"] is None
    assert all(t[k] is None for k in ("sales", "dealers_owed", "stock", "customers", "silver_rate"))
    dealer = await _user(client, h, ["purchase:read", "dealer:read", "dealer_transaction:read"])
    t = await trends(client, dealer)
    assert t["purchases"]["by_dealer"] is not None and t["dealers_owed"] is not None
    seller = await _user(client, h, ["sale:read", "metal_rate:read"])
    t = await trends(client, seller)
    assert t["customers"] is not None and t["purchases"] is None and t["stock"] is None
    assert t["silver_rate"] is not None
    analytics_trends.clear_cache()
