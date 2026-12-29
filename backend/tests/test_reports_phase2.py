"""Reports Phase 2 (owner 2026-12-19): Day Book, Customer and Dealer Outstanding, Stock and
Ageing, Old Silver Register, Shop Metal Stock, Employee Sales, the Sales / Purchase detail rows
and the Phase 1 additions. The test database is shared by the whole run, so figures are checked
on the documents a test created (search / filters) or as the change one action makes."""
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.common.dates import business_today
from tests.test_dealer_ledger import _dealer
from tests.test_dealer_transactions import _save, cash, opening
from tests.test_expenses import added, body, category
from tests.test_inventory_edit import _user
from tests.test_purchase_payments import _cc
from tests.test_purchase_transaction_type import _create_paid, _ctx, _h, _post
from tests.test_sales import _db, bill, cancel, customer, piece_piece, saved
from tests.test_sales_stage4 import collect, unpaid_bill

pytestmark = pytest.mark.asyncio
TODAY = business_today().isoformat()
P = {"date_from": TODAY, "date_to": TODAY}


async def get(client, h, name, status=200, **params):
    r = await client.get(f"/api/reports/{name}", headers=h, params={**P, **params})
    assert r.status_code == status, r.text
    return r.json()


def d(v) -> D:
    return D(str(v))


# ------------------------------------------------------------------ Day Book
async def test_day_book_money_sources_dates_and_permissions(client, admin_token):
    h = _h(admin_token)
    s, _ids, _cust, c = await unpaid_bill(client, h, payments=[{"mode": "Cash", "amount": "200"}])
    r = await collect(client, h, s["id"], [{"mode": "UPI", "amount": "300", "reference": "UTR-DB1"},
                                           {"mode": "Cash", "amount": "50"}])
    assert r.status_code == 200, r.text
    book = await get(client, h, "day-book", search=s["bill_no"])
    rows = [(x["txn_type"], x["mode"], x["money_in"], x["money_out"]) for x in book["rows"]]
    assert sorted(rows) == sorted([("Sale payment", "Cash", "200.00", "0.00"),
                                   ("Customer collection", "UPI", "300.00", "0.00"),
                                   ("Customer collection", "Cash", "50.00", "0.00")])
    assert (book["money_in"], book["money_out"], book["net"], book["count"]) == ("550.00", "0.00", "550.00", 3)
    assert {m["mode"]: m["money_in"] for m in book["by_mode"]} == {"Cash": "250.00", "UPI": "300.00"}
    cash_only = await get(client, h, "day-book", search=s["bill_no"], mode="Cash")
    assert (cash_only["net"], cash_only["cash_only"]) == ("250.00", True)
    # An earlier period does not see today's money (actual payment date).
    assert (await get(client, h, "day-book", search=s["bill_no"], date_from="2026-04-01",
                      date_to="2026-04-30"))["count"] == 0

    # A refund on cancellation is money out on the day it is paid; the bill's money stays in.
    paid, _i, _c, _x = await unpaid_bill(client, h, payments=[{"mode": "Cash", "amount": "200"}])
    r = await cancel(client, h, paid["id"], items_returned=True, settlement="refund",
                     refunds=[{"mode": "Cash", "amount": "200"}])
    assert r.status_code == 200, r.text
    b2 = await get(client, h, "day-book", search=paid["bill_no"])
    assert (b2["money_in"], b2["money_out"], b2["net"]) == ("200.00", "200.00", "0.00")
    assert any(x["txn_type"] == "Customer refund" for x in b2["rows"])

    # Expenses (current version, active only), Cash and Carry purchases, Dealer Transactions.
    cid = await category(client, h)
    e = await added(client, h, body(cid, amount="75", payments=[{"mode": "Cash", "amount": "45"},
                                                                {"mode": "UPI", "amount": "30"}]))
    eb = await get(client, h, "day-book", search=e["expense_no"])
    assert (eb["money_out"], eb["count"], {x["source"] for x in eb["rows"]}) == ("75.00", 2, {"expense"})
    await client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"version": 1, "reason": "Entered twice"})
    assert (await get(client, h, "day-book", search=e["expense_no"]))["count"] == 0
    cc = await _post(client, h, (await _create_paid(client, h, _cc(c, transaction_date=TODAY, credit_date=TODAY)))["id"])
    pb = await get(client, h, "day-book", search=cc["receipt_no"])
    assert (d(pb["money_out"]), pb["rows"][0]["txn_type"]) == (d(cc["pay_amount"]), "Cash and Carry purchase")
    dealer = await _dealer(client, h, credit_value="500")
    txn = await _save(client, h, dealer, [opening(value_by_money="120")], payments=[cash("120", "Bank Transfer")])
    tb = await get(client, h, "day-book", search=txn["txn_no"])
    assert (tb["money_out"], tb["rows"][0]["txn_type"], tb["rows"][0]["mode"]) == ("120.00", "Dealer Pay",
                                                                                 "Bank Transfer")

    # A user who reads only sales sees only sales: no rows or totals of other sources.
    seller = await _user(client, h, ["sale:read"])
    only = await get(client, seller, "day-book", search=txn["txn_no"])
    assert only["count"] == 0 and "Dealer Transactions" in only["hidden_sources"]
    assert [x["key"] for x in only["sources"]] == ["sale"]
    assert (await get(client, seller, "day-book", search=s["bill_no"]))["money_in"] == "550.00"
    await get(client, await _user(client, h, []), "day-book", status=403)


# ------------------------------------------------------------------ Customer Outstanding
async def test_customer_outstanding_reconciles_with_ledger(client, admin_token):
    h = _h(admin_token)
    s, _ids, cust, _c = await unpaid_bill(client, h)
    rep = await get(client, h, "customer-outstanding", search=s["party_mobile"] or s["party_name"])
    row = next(r for r in rep["rows"] if r["customer_id"] == cust)
    assert (row["receivable"], row["bills"], row["credit"]) == (s["amount_due"], 1, "0.00")
    bal = (await client.get(f"/api/customers/{cust}", headers=h)).json()
    assert d(row["net_balance"]) == d(bal.get("balance", -d(s["amount_due"])))
    assert row["mismatch"] is False and row["earliest_due_date"] == s["due_date"]
    bills = await get(client, h, "customer-outstanding/bills", customer_id=cust)
    assert [(b["bill_no"], b["bucket"], b["due"]) for b in bills["items"]] == [(s["bill_no"], "Not yet due",
                                                                                 s["amount_due"])]
    assert (await get(client, h, "customer-outstanding/bills", customer_id=cust, bucket="No due date"))["total"] == 0
    await get(client, h, "customer-outstanding/bills", status=422, bucket="Soon")
    # Ageing totals cover every listed receivable.
    full = await get(client, h, "customer-outstanding")
    assert sum(d(a["value"]) for a in full["ageing"]) == d(full["receivable"])



async def test_customer_credit_details_show_where_the_credit_came_from(client, admin_token):
    """Customers with credit: the Credit details list (owner 2026-12-20) gives the open credit movements."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    pid = await piece_piece(client, h, c)
    s = await saved(client, h, bill(cust, [pid], payments=[{"mode": "Cash", "amount": "300"}]))
    r = await cancel(client, h, s["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    row = next(x for x in (await get(client, h, "customer-outstanding", only="credit"))["rows"] if x["customer_id"] == cust)
    cr = await get(client, h, "customer-outstanding/credits", customer_id=cust)
    assert [(i["bill_no"], i["source"], i["credit"], i["used"]) for i in cr["items"]] == [
        (s["bill_no"], "Kept as credit (bill cancelled)", "300.00", "0.00")]
    assert (cr["total"], cr["credit"], cr["used"]) == (1, "300.00", "0.00")
    assert d(cr["credit"]) - d(cr["used"]) == d(row["credit"])
    # A customer who owes and holds no credit has no credit details.
    _s, _ids, owing, _c = await unpaid_bill(client, h)
    assert (await get(client, h, "customer-outstanding/credits", customer_id=owing))["total"] == 0


async def test_shop_header_for_printed_reports(client, admin_token):
    """Any signed-in user gets the shop name, address and GSTIN for printed reports, and nothing else."""
    h = _h(admin_token)
    none = await _user(client, h, [])
    r = await client.get("/api/reports/shop-header", headers=none)
    assert r.status_code == 200 and set(r.json()) == {"name", "address", "gstin", "has_logo", "scope"}
    assert (await client.get("/api/reports/shop-header")).status_code == 401
    # The invoice logo, for receipts and vouchers: the image only, to any signed-in user, while it is shown.
    assert (await client.get("/api/reports/shop-header/logo")).status_code == 401
    logo = await client.get("/api/reports/shop-header/logo", headers=none)
    assert logo.status_code == (200 if r.json()["has_logo"] else 404)
    assert (await client.get("/api/print-settings/sale_invoice", headers=none)).status_code == 403   # settings stay closed
    import io
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (4, 4), "white").save(buf, "PNG"); png = buf.getvalue()
    had = r.json()["has_logo"]
    up = await client.post("/api/print-settings/sale_invoice/logo", headers=h, files={"file": ("l.png", png, "image/png")})
    assert up.status_code == 200, up.text
    try:
        assert (await client.get("/api/reports/shop-header", headers=none)).json()["has_logo"] is True
        got = await client.get("/api/reports/shop-header/logo", headers=none)
        assert got.status_code == 200 and got.headers["content-type"].startswith("image/")   # stored re-encoded
    finally:
        if not had:
            assert (await client.delete("/api/print-settings/sale_invoice/logo", headers=h)).status_code == 200

# ------------------------------------------------------------------ Dealer Outstanding
async def test_dealer_outstanding_keeps_payable_and_receivable_apart(client, admin_token):
    h = _h(admin_token)
    owed = await _dealer(client, h, credit_value="1000", credit_metal="5")
    owes = await _dealer(client, h, debit_value="400", debit_metal="2")
    rep = await get(client, h, "dealer-outstanding")
    rows = {r["dealer_id"]: r for r in rep["rows"]}
    assert (rows[owed]["balance_value"], rows[owed]["balance_metal"]) == ("1000.00", "5.000")
    assert (rows[owes]["balance_value"], rows[owes]["balance_metal"]) == ("-400.00", "-2.000")
    for r in rep["rows"]:     # open items reconcile with the ledger balance, for every dealer (bill credit too)
        assert (r["unexplained_value"], r["unexplained_metal"]) == ("0.00", "0.000"), r["dealer"]
    assert d(rep["money_payable"]) == sum(d(r["balance_value"]) for r in rep["rows"] if d(r["balance_value"]) > 0)
    assert d(rep["money_receivable"]) == -sum(d(r["balance_value"]) for r in rep["rows"] if d(r["balance_value"]) < 0)
    assert d(rep["net_money"]) == d(rep["money_payable"]) - d(rep["money_receivable"])
    one = await get(client, h, "dealer-outstanding", dealer_id=owes)
    assert [r["dealer_id"] for r in one["rows"]] == [owes] and one["rows"][0]["items"][0]["target"] == "opening"
    # The Dealer Ledger report adds the current balance beside the period closing.
    led = await get(client, h, "dealer-ledger", dealer_id=owed)
    assert [(r["current_value"], r["current_metal"]) for r in led["items"]] == [("1000.00", "5.000")]


# ------------------------------------------------------------------ Stock and Ageing
async def test_stock_report_matches_dashboard_and_hides_cost(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    pid = await piece_piece(client, h, c, price="900", purchase_value="610")
    rep = await get(client, h, "stock")
    dash = (await client.get("/api/dashboard/summary", headers=h, params=P)).json()
    assert (rep["summary"]["pieces"], rep["summary"]["gross_wt"], rep["summary"]["pure_wt"]) == (
        dash["stock"]["pieces"], dash["stock"]["gross_wt"], dash["stock"]["pure_wt"])
    assert sum(a["pieces"] for a in rep["ageing"]) == rep["summary"]["pieces"]
    assert sum(g["pieces"] for g in rep["groups"]["source"]) == rep["summary"]["pieces"]
    # A purity row carries its product type: two types can share a value such as 92.5 (owner 2026-12-20).
    assert all(g["product_type"] for g in rep["groups"]["purity"] if g["key"])
    assert len({(g["label"], g["product_type"]) for g in rep["groups"]["purity"]}) == len(rep["groups"]["purity"])
    assert all(g["product_type"] == "" for g in rep["groups"]["category"])
    tag = (await client.get(f"/api/inventory/{pid}", headers=h)).json()["tag_number"]
    one = await get(client, h, "stock", search=tag)
    row = one["rows"][0]
    assert (row["tag_number"], row["purchase_value"], row["age_bucket"], one["summary"]["known_value"]) == (
        tag, "610.00", "0-30 days", "610.00")
    viewer = await _user(client, h, ["inventory:read"])
    hidden = await get(client, viewer, "stock", search=tag)
    assert hidden["can_view_cost"] is False and hidden["rows"][0]["purchase_value"] is None
    assert hidden["summary"]["known_value"] is None and hidden["summary"]["expected_markup"] is None
    assert {x["key"] for x in rep["components"]} == {"pending_purchase", "pending_receipt", "awaiting",
                                                     "melting_pending", "shop_metal"}
    # Sold pieces leave saleable stock.
    await saved(client, h, bill(await customer(client, h), [pid], silver_rate=None))
    assert (await get(client, h, "stock", search=tag))["summary"]["pieces"] == 0
    await get(client, h, "stock", status=422, age_bucket="Ancient")


# ------------------------------------------------------------------ Sales details, employees, P&L
async def test_sales_bill_rows_employee_sales_and_pl_reconcile(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    b1 = await saved(client, h, bill(cust, [await piece_piece(client, h, c, price="1000", purchase_value="600")],
                                     silver_rate=None))
    rep = await get(client, h, "sales")
    rows = await get(client, h, "sales/bills", page_size=2000)
    t = rows["totals"]
    assert (t["bills"], t["taxable"], t["net_payable"]) == (rep["revenue"]["bills"], rep["revenue"]["taxable"],
                                                           rep["revenue"]["net_payable"])
    assert d(t["subtotal"]) - d(t["discount"]) == d(t["taxable"])
    assert sum(d(x["taxable"]) for x in rows["items"]) == d(t["taxable"])            # every row, once
    assert rep["extra"]["pieces"] == t["items"]
    mine = await get(client, h, "sales/bills", customer_id=cust)
    assert [x["bill_no"] for x in mine["items"]] == [b1["bill_no"]] and mine["items"][0]["purchase_value"] == "600.00"
    no_cost = await _user(client, h, ["sale:read"])
    hidden = await get(client, no_cost, "sales/bills", customer_id=cust)
    assert hidden["items"][0]["purchase_value"] is None and hidden["totals"]["purchase_value"] is None
    emp = await get(client, h, "employee-sales")
    assert (emp["totals"]["bills"], emp["totals"]["net_sales"]) == (rep["revenue"]["bills"], rep["revenue"]["taxable"])
    assert all(r["gross_profit"] is None for r in (await get(client, no_cost, "employee-sales"))["rows"])
    pl = await get(client, h, "profit-loss")
    assert d(pl["gross_sales"]) - d(pl["discount"]) == d(pl["net_sales"])
    assert sum(d(m["net_sales"]) for m in pl["by_month"]) == d(pl["net_sales"])
    assert sum(d(m["gross_profit"]) for m in pl["by_month"]) == d(pl["gross_profit"])
    assert d(emp["totals"]["gross_profit"]) == d(pl["gross_profit"])
    # A period with no sales: no division by zero, margins are not given.
    # (Long before the shop's records: no other test saves a bill there, in whatever order they run.)
    empty = await get(client, h, "profit-loss", date_from="2001-04-01", date_to="2001-04-02")
    assert d(empty["net_sales"]) == 0
    assert (empty["gross_margin_pct"], empty["operating_margin_pct"]) == (None, None)


async def test_purchase_rows_match_the_report(client, admin_token):
    h = _h(admin_token)
    rep = await get(client, h, "purchases", date_from="2026-04-01")
    rows = await get(client, h, "purchases/rows", date_from="2026-04-01", page_size=2000)
    assert (rows["count"], rows["net_payable"]) == (rep["totals"]["count"], rep["totals"]["net_payable"])
    assert d(rows["cash_and_carry"]) + d(rows["credit"]) == d(rows["net_payable"])
    assert rep["figures"]["count"] == rows["count"] and rep["figures"]["items"] == []
    for x in rows["items"]:
        if x["business_model"] == "Cash and Carry":
            assert x["paid_at_purchase"] == x["net_payable"] and x["outstanding_value"] is None
    ret = await get(client, h, "purchases/returns", date_from="2026-04-01")
    assert ret["count"] == (rep["returns"]["totals"]["notes"] if rep["returns"] else ret["count"])
    await get(client, await _user(client, h, ["purchase:read"]), "purchases/returns", status=403)


# ------------------------------------------------------------------ Shop Metal Stock, Old Silver
async def _moved_after(s, day) -> D:
    from app.modules.metal_stock.models import ShopMetalMovement as M
    return sum((D(str(x)) for x in (await s.execute(select(M.pure_wt).where(M.movement_date > day))).scalars()), D(0))


async def test_shop_metal_and_old_silver_reports_reconcile(client, admin_token):
    h = _h(admin_token)
    m = await get(client, h, "shop-metal", date_from="2026-04-01")
    assert d(m["closing"]) == d(m["brought_forward"]) + d(m["metal_in"]) - d(m["metal_out"]) + d(m["adjustments"])
    # The period ends today. In the shop nothing is dated later; tests that move the clock forward leave such entries.
    later = await _db(lambda s: _moved_after(s, business_today()))
    assert d(m["closing"]) + later == d(m["current"])
    if m["items"]:
        assert m["items"][-1]["running"] == m["closing"] or m["total"] > len(m["items"])
    reg = await get(client, h, "old-silver", date_from="2026-04-01")
    s = reg["summary"]
    assert s["items"] == s["own_items"] + s["other_items"] == reg["total"]
    assert s["other_items"] == s["awaiting_items"] + s["pending_items"] + s["processed_items"]
    for r in reg["receipts"]:
        if r["status"] != "cancelled" and r["value"] is not None:
            assert d(r["allocated_cost"]) + d(r["remaining_cost"]) == d(r["value"])
    no_cost = await _user(client, h, ["old_silver:read"])
    assert (await get(client, no_cost, "old-silver", date_from="2026-04-01"))["summary"]["value"] is None
    await get(client, no_cost, "shop-metal", status=403)


async def test_phase2_permissions(client, admin_token):
    h = _h(admin_token)
    none = await _user(client, h, [])
    for name in ("sales/bills", "employee-sales", "purchases/rows", "purchases/returns", "dealer-outstanding",
                 "customer-outstanding", "customer-outstanding/bills", "customer-outstanding/credits", "stock",
                 "old-silver", "shop-metal", "day-book"):
        r = await client.get(f"/api/reports/{name}", headers=none, params=P)
        assert r.status_code == 403, name
