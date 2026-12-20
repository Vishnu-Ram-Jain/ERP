"""Reports (owner 2026-12-18, Reporting Phase 1). The test database is shared by the whole run,
so figures are checked as the change one action makes (after - before) or on the rows a test
created. Covered: revenue by bill date vs collections by payment date, cancellations, the
purchase report with returns kept apart (and hidden without purchase_return:read), the all-dealer
ledger agreeing with Dealer Details -> Transactions, the expense report, and Profit & Loss with
unknown and reacquired (ERP-DEV-077) costs never taken as 0, exchange not double counted,
expenses subtracted, and every report's permission."""
import datetime as dt
from decimal import Decimal as D

from app.common.dates import business_today
from tests.test_dealer_ledger import _dealer
from tests.test_expenses import _DEFAULT_SUB, added, body, category, subcategory
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _set, bill, cancel, customer, piece_piece, saved, weight_pieces

TODAY = business_today().isoformat()
P = {"date_from": TODAY, "date_to": TODAY}


async def get(client, h, name, **params):
    r = await client.get(f"/api/reports/{name}", headers=h, params={**P, **params})
    assert r.status_code == 200, r.text
    return r.json()


def dd(a: dict, b: dict, *keys):
    return tuple(D(str(a[k])) - D(str(b[k])) for k in keys)


async def test_sales_report_revenue_and_collections(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    pc1, pc2 = await piece_piece(client, h, c, price="500"), await piece_piece(client, h, c, price="800")
    cust = await customer(client, h)
    before = await get(client, h, "sales")
    on_credit = await saved(client, h, bill(cust, [pc1], silver_rate=None))
    paid = await saved(client, h, bill(cust, [pc2], silver_rate=None))
    after = await get(client, h, "sales")
    taxable = D(on_credit["taxable_value"]) + D(paid["taxable_value"])
    assert dd(after["revenue"], before["revenue"], "bills", "taxable") == (2, taxable)
    gst = sum(D(b[k]) for b in (on_credit, paid) for k in ("cgst", "sgst", "igst"))
    assert dd(after["revenue"], before["revenue"], "gst")[0] == gst
    # Nothing was paid: revenue moved, collections did not (payment date, not bill date).
    assert dd(after["collections_total"], before["collections_total"], "received") == (0,)
    assert after["by_period"][-1]["period"] == TODAY
    month = await get(client, h, "sales", group="month")
    assert month["by_period"][-1]["period"] == TODAY[:7]
    # A cancelled bill counts nothing.
    r = await cancel(client, h, paid["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    later = await get(client, h, "sales")
    assert dd(later["revenue"], before["revenue"], "bills", "taxable") == (1, D(on_credit["taxable_value"]))
    r = await client.get("/api/reports/sales", headers=h, params={"date_from": TODAY, "date_to": "2020-01-01"})
    assert r.status_code == 422


async def test_purchase_report_returns_apart(client, admin_token):
    h = _h(admin_token)
    rep = await get(client, h, "purchases")
    assert rep["returns"] is not None and "totals" in rep["returns"]
    assert sum(r["purchases"] for r in rep["by_dealer"]) == rep["totals"]["count"]
    no_returns = await _user(client, h, ["purchase:read"])
    rep2 = await get(client, no_returns, "purchases")
    assert rep2["returns"] is None                                                  # never leaked
    assert rep2["totals"] == rep["totals"]


async def test_dealer_ledger_report_matches_dealer_details(client, admin_token):
    h = _h(admin_token)
    did = await _dealer(client, h, credit_value="1500.50", debit_metal="2.125")
    rep = await get(client, h, "dealer-ledger")
    row = next(r for r in rep["items"] if r["dealer_id"] == did)
    one = (await client.get(f"/api/dealers/{did}/ledger", headers=h, params=P)).json()
    for k in ("brought_forward_value", "brought_forward_metal", "debit_value", "credit_value", "debit_metal",
              "credit_metal", "closing_value", "closing_metal"):
        assert D(row[k]) == D(str(one[k])), k
    assert (D(row["closing_value"]), D(row["closing_metal"])) == (D("1500.50"), D("-2.125"))
    total = rep["totals"]
    assert D(total["closing_value"]) == sum(D(r["closing_value"]) for r in rep["items"])


async def test_dealer_ledger_account_statement(client, admin_token):
    """Point 7 (owner 2026-12-20): the Ledger Account for a financial year, brought forward to closing."""
    from app.modules.reports.statement import fy_bounds
    from tests.test_dealer_transactions import _save, cash, opening
    h = _h(admin_token)
    did = await _dealer(client, h, credit_value="1500.50", debit_metal="2.125")
    await _save(client, h, did, [opening(value_by_money="500")], payments=[cash("500")])
    start, end = fy_bounds(business_today())
    assert (start.month, start.day, end.month, end.day) == (4, 1, 3, 31) and start <= business_today() <= end
    st = await get(client, h, "dealer-ledger/statement", dealer_id=did, date_from=start.isoformat(),
                   date_to=business_today().isoformat())
    assert (st["opening_value"], st["opening_metal"]) == ("1500.50", "-2.125")        # brought forward
    assert [(x["side"], x["vch_type"], x["debit_value"], x["credit_value"]) for x in st["lines"]] == [
        ("To", "Payment", "500.00", "0.00")]
    assert (st["closing_value"], st["closing_metal"]) == ("1000.50", "-2.125")
    # Totals include the opening; the closing balance goes on the side that balances the account.
    assert (st["total_debit_value"], st["total_credit_value"], st["closing_value_side"]) == ("500.00", "1500.50", "To")
    assert st["grand_total_value"] == "1500.50" and st["has_metal"] is True
    assert (st["total_debit_metal"], st["total_credit_metal"], st["closing_metal_side"]) == ("2.125", "0.000", "By")
    assert D(st["total_credit_value"]) - D(st["total_debit_value"]) == D(st["closing_value"])
    # It matches the dealer's own ledger for the same period.
    one = (await client.get(f"/api/dealers/{did}/ledger", headers=h,
                            params={"date_from": start.isoformat(), "date_to": business_today().isoformat()})).json()
    assert (D(st["opening_value"]), D(st["closing_value"])) == (D(str(one["brought_forward_value"])),
                                                                 D(str(one["closing_value"])))
    # A later period starts from this one's closing.
    nxt = await get(client, h, "dealer-ledger/statement", dealer_id=did, date_from=(end + dt.timedelta(days=1)).isoformat(),
                    date_to=(end + dt.timedelta(days=2)).isoformat())
    assert (nxt["opening_value"], nxt["lines"], nxt["closing_value"]) == ("1000.50", [], "1000.50")
    r = await client.get("/api/reports/dealer-ledger/statement", headers=h,
                         params={"dealer_id": did, "date_from": "2026-04-02", "date_to": "2026-04-01"})
    assert r.status_code == 422
    none = await _user(client, h, [])
    r = await client.get("/api/reports/dealer-ledger/statement", headers=none,
                         params={"dealer_id": did, "date_from": start.isoformat(), "date_to": end.isoformat()})
    assert r.status_code == 403


async def test_expense_report(client, admin_token):
    h = _h(admin_token)
    cid = await category(client, h)
    sid = await subcategory(client, h, cid)
    await added(client, h, body(cid, sid, amount="400", payments=[{"mode": "Cash", "amount": "400"}]))
    await added(client, h, body(cid, amount="100.25", payments=[{"mode": "UPI", "amount": "100.25"}]))
    x = await added(client, h, body(cid, amount="9", payments=[{"mode": "Cash", "amount": "9"}]))
    await client.post(f"/api/expenses/{x['id']}/cancel", headers=h, json={"version": 1, "reason": "Duplicate"})
    rep = await get(client, h, "expenses", category_id=cid)
    assert (rep["count"], rep["amount"]) == (2, "500.25")
    rows = [(r["subcategory_id"], r["count"], r["amount"]) for r in rep["by_category"]]
    assert rows[0] == (None, 2, "500.25") and rep["by_category"][0]["subcategory"] == ""   # category total first
    assert sorted(rows[1:], key=str) == sorted([(_DEFAULT_SUB[cid], 1, "100.25"), (sid, 1, "400.00")], key=str)
    assert rep["by_mode"] == [{"mode": "Cash", "amount": "400.00"}, {"mode": "UPI", "amount": "100.25"}]
    assert rep["by_month"] == [{"month": TODAY[:7], "count": 2, "amount": "500.25"}]


async def test_profit_and_loss(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    known = await piece_piece(client, h, c, price="1000", purchase_value="600")
    unknown = await piece_piece(client, h, c, price="700")
    await _set(unknown, purchase_value=None)
    (w,) = await weight_pieces(client, h, c)
    buyer, other = await customer(client, h), await customer(client, h)
    cid = await category(client, h)
    before = await get(client, h, "profit-loss")

    good = await saved(client, h, bill(buyer, [known], silver_rate=None))
    bad = await saved(client, h, bill(buyer, [unknown], silver_rate=None))
    first = await saved(client, h, bill(buyer, [w]))
    tag = first["items"][0]["tag_number"]
    # The piece comes back as our own product in an exchange (stock, not income), then is sold
    # again: its cost is still its first purchase's (ERP-DEV-077), so that bill is unreliable.
    exch_piece = await piece_piece(client, h, c, price="2000", purchase_value="1500")
    back = await saved(client, h, bill(other, [exch_piece], silver_rate=None,
                                       exchange=[{"own_product": True, "tag_number": tag, "purity_pct": "90"}]))
    resold = await saved(client, h, bill(other, [w]))
    await added(client, h, body(cid, amount="250", payments=[{"mode": "Cash", "amount": "250"}]))
    after = await get(client, h, "profit-loss")

    bills = (good, bad, first, back, resold)
    net = sum(D(b["taxable_value"]) for b in bills)
    assert dd(after, before, "bills", "net_sales") == (5, net)
    assert dd(after, before, "gst")[0] == sum(D(b[k]) for b in bills for k in ("cgst", "sgst", "igst"))
    # Known-cost bills: good, first (the piece's first sale) and back (exch_piece).
    known_bills = (good, first, back)
    cost = D("600") + D("1135.32") + D("1500")
    assert dd(after, before, "known_bills", "known_net_sales", "known_cost") == (
        3, sum(D(b["taxable_value"]) for b in known_bills), cost)
    assert dd(after, before, "gross_profit")[0] == sum(D(b["taxable_value"]) for b in known_bills) - cost
    assert dd(after, before, "expenses")[0] == D("250")
    assert dd(after, before, "net_profit")[0] == dd(after, before, "gross_profit")[0] - D("250")
    # The unknown and the reacquired bills are listed with their items, never costed at 0.
    listed = {b["sale_id"]: b for b in after["incomplete"]}
    assert bad["id"] in listed and resold["id"] in listed and good["id"] not in listed
    reasons = {i["sale_id"]: i["reason"] for i in after["incomplete_items"]}
    assert reasons[bad["id"]] == "Cost unknown" and "ERP-DEV-077" in reasons[resold["id"]]
    assert dd(after, before, "incomplete_bills", "incomplete_net_sales") == (
        2, D(bad["taxable_value"]) + D(resold["taxable_value"]))
    assert after["is_complete"] is False and "Incomplete profit" in after["warning"]
    # The take-back is disclosed, not income or a loss; the exchange does not reduce net sales.
    assert dd(after, before, "own_product_takebacks", "own_product_takeback_value") == (1, D(back["exchange_value"]))
    assert any("not a statutory" in n for n in after["notes"])
    # A cancellation takes the bill out of the period.
    r = await cancel(client, h, good["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    later = await get(client, h, "profit-loss")
    assert dd(later, after, "bills", "known_cost") == (-1, D("-600"))


async def test_report_permissions(client, admin_token):
    h = _h(admin_token)
    none = await _user(client, h, [])
    seller = await _user(client, h, ["sale:read", "sale:view_cost", "purchase:read", "dealer:read", "expense:read"])
    for name in ("sales", "purchases", "dealer-ledger", "expenses", "profit-loss"):
        r = await client.get(f"/api/reports/{name}", headers=none, params=P)
        assert r.status_code == 403, name
    for name in ("sales", "purchases", "dealer-ledger", "expenses"):
        await get(client, seller, name)
    r = await client.get("/api/reports/profit-loss", headers=seller, params=P)
    assert r.status_code == 403                                                     # P&L is its own permission
    pl = await _user(client, h, ["report:profit_loss"])
    await get(client, pl, "profit-loss")
    assert (await client.get("/api/reports/sales", headers=pl, params=P)).status_code == 403
