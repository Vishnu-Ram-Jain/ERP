"""Repair orders (owner 2026-12-22, item 7): a Product Order of type Repair.

Ordered -> In Progress (Start Processing) -> Delivered by its bill. Nothing is tagged, reserved or
added to stock: the customer's own item is repaired. The bill has no lines, only the Amount Charged
(the taxable value) with 18 % GST from the Tax Master's "Repair" rows. Advances on a repair are
taken exactly as on a New order (owner's final review 2026-12-22); GST is charged once, on the
full repair charge in the bill, and the advance never reduces it.
"""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.core.database import AsyncSessionLocal
from app.modules.inventory.models import Product
from app.modules.sales.models import SaleItem
from tests.test_product_orders import TODAY, cash, day_book, get, item, key, ok, order, post
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import balance, bill, cancel, customer, save

pytestmark = pytest.mark.asyncio
D = Decimal


async def products() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(func.count(Product.id)))).scalar_one()


async def repair(client, h, c, advance="300", **kw):
    return await order(client, h, c, items=[await item(c, description="Anklet clasp", qty=1, estimate="1000")],
                       advance=advance, order_type="repair", **kw)


async def bill_repair(client, h, o, charge="1000", k=None, **kw):
    body = bill(o["customer_id"], [], order_id=o["id"], **{"repair_charge": charge, **kw})
    body.pop("silver_rate")
    return await save(client, h, body, k)


async def pl(client, h):
    return (await client.get("/api/reports/profit-loss", headers=h,
                             params={"date_from": TODAY, "date_to": TODAY})).json()


async def test_the_owners_example(client, admin_token):
    """1,000 + 18 % GST = 1,180; the advance of 300 leaves 880 to pay."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    stock, before = await products(), await pl(client, h)
    o = await repair(client, h, c)
    assert (o["order_type"], o["status"]) == ("repair", "in_progress")
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()
    assert (ctx["blocked"], ctx["order_type"], ctx["lines"], ctx["summary"]) == ("", "repair", [], "Anklet clasp")
    sale_ctx = (await client.get("/api/sales/context", headers=h)).json()
    assert (sale_ctx["repair_intra"]["cgst"], sale_ctx["repair_intra"]["sgst"]) == ("9.000", "9.000")
    r = await bill_repair(client, h, o, payments=cash("880", "UPI"))
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["repair_charge"], s["taxable_value"], s["cgst"], s["sgst"], s["bill_total"]) == (
        "1000.00", "1000.00", "90.00", "90.00", "1180.00")
    assert (s["order_advance"], s["amount_paid"], s["amount_due"], s["payment_status"]) == (
        "300.00", "880.00", "0.00", "paid")
    assert (s["items"], s["delivery_status"], s["repair_summary"]) == ([], "delivered", "Anklet clasp")
    assert [t["label"] for t in s["taxes"]] == ["CGST - 9 (Repair)", "SGST - 9 (Repair)"]
    o = await get(client, h, o["id"])
    assert (o["status"], o["advance_held"], o["bill"]["bill_no"]) == ("delivered", "0.00", s["bill_no"])
    # No stock: no piece created, sold or moved.
    assert await products() == stock
    async with AsyncSessionLocal() as db:
        assert (await db.execute(select(func.count(SaleItem.id)).where(SaleItem.sale_id == s["id"]))).scalar_one() == 0
    # Revenue without GST, no cost of goods; the money is in the Day Book once each.
    after = await pl(client, h)
    assert D(after["net_sales"]) - D(before["net_sales"]) == 1000
    assert D(after["known_cost"]) == D(before["known_cost"]) and after["incomplete_bills"] == before["incomplete_bills"]
    assert D(after["gross_profit"]) - D(before["gross_profit"]) == 1000
    assert (await day_book(client, h, o["order_no"], "order"))["money_in"] == "300.00"
    book = (await client.get("/api/reports/day-book", headers=h, params={
        "date_from": TODAY, "date_to": TODAY, "search": s["bill_no"]})).json()
    assert book["money_in"] == "880.00"
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert (inv["repair_charge"], inv["repair_summary"], inv["lines"]) == ("1000.00", "Anklet clasp", [])
    for q in ("/api/dashboard/summary", "/api/reports/sales", "/api/reports/customer-outstanding"):
        r = await client.get(q, headers=h, params={"date_from": TODAY, "date_to": TODAY})
        assert r.status_code == 200, r.text
    rows = (await client.get("/api/reports/sales/bills", headers=h, params={
        "date_from": TODAY, "date_to": TODAY, "sort_by": "rep", "sort_dir": "desc"})).json()
    assert rows["items"][0]["id"] == s["id"] and rows["items"][0]["repair_charge"] == "1000.00"
    # Every repair bill of the day (other tests may have made one) comes before the product bills, which have no charge.
    charges = [b["repair_charge"] for b in rows["items"]]
    assert all(x is None for x in charges[sum(x is not None for x in charges):])
    assert D(rows["totals"]["repair_charge"]) >= 1000


async def test_repair_advances_work_like_new_orders(client, admin_token):
    """Initial advance required, more advances, split modes and references, receipts, Day Book once each,
    no customer ledger entry or revenue until the bill, and an advance above the bill kept as credit."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    body = {"customer_id": cust, "delivery_date": TODAY, "order_type": "repair",
            "items": [await item(c, description="Chain solder", estimate="250")]}
    r = await post(client, h, "", {**body, "payments": []})
    assert r.status_code == 422 and "advance greater than 0" in r.text      # as for a New order
    before_pl, before_bal = await pl(client, h), await balance(client, h, cust)
    o = await ok(client, h, "", {**body, "payments": [{"mode": "Cash", "amount": "200"},
                                                      {"mode": "UPI", "amount": "100", "reference": "UTR-1"}]})
    for pays in (cash("150", "Debit Card"), cash("50")):
        o = await ok(client, h, f"/{o['id']}/advances", {"payments": pays})
    assert (o["order_type"], o["advance_received"], o["advance_held"]) == ("repair", "500.00", "500.00")
    assert [e["kind"] for e in o["events"]] == ["created", "advance", "advance"]   # the initial advance is in "created"
    receipts = [(await client.get(f"/api/orders/{o['id']}/receipt", headers=h, params={"event_no": e["event_no"]})).json()
                for e in o["events"]]
    assert [(x["order_type"], x["amount"], x["advance_total"]) for x in receipts] == [
        ("repair", "300.00", "300.00"), ("repair", "150.00", "450.00"), ("repair", "50.00", "500.00")]
    assert {p["mode"] for p in receipts[0]["payments"]} == {"Cash", "UPI"}
    book = await day_book(client, h, o["order_no"], "order")
    assert (book["money_in"], book["money_out"]) == ("500.00", "0.00")
    assert sorted(x["txn_type"] for x in book["rows"]) == ["Repair advance"] * 4      # four payment rows, once each
    # An advance is not revenue and not a customer ledger entry.
    assert (await pl(client, h))["net_sales"] == before_pl["net_sales"]
    assert await balance(client, h, cust) == before_bal
    # Bill 300 + 54 GST = 354; the 500 advance covers it and 146 is left.
    await ok(client, h, f"/{o['id']}/start", {})
    r = await bill_repair(client, h, o, charge="300")
    assert r.status_code == 422 and "advance_excess" in r.text                 # refund or credit must be chosen
    s = (await bill_repair(client, h, o, charge="300", advance_excess="credit")).json()
    assert (s["taxable_value"], s["cgst"], s["sgst"], s["bill_total"]) == ("300.00", "27.00", "27.00", "354.00")
    assert (s["order_advance"], s["amount_paid"], s["amount_due"]) == ("354.00", "0.00", "0.00")
    assert await balance(client, h, cust) == before_bal + D("146.00")           # the rest kept as credit
    # Applying the advance adds no money receipt; revenue is the charge without GST.
    assert (await day_book(client, h, s["bill_no"]))["money_in"] == "0.00"
    assert D((await pl(client, h))["net_sales"]) - D(before_pl["net_sales"]) == 300
    o = await get(client, h, o["id"])
    assert (o["status"], o["advance_applied"], o["advance_credited"], o["advance_held"]) == (
        "delivered", "354.00", "146.00", "0.00")


@pytest.mark.parametrize("advance,how,paid_out", [("1180", None, "0.00"), ("1500", "refund", "320.00")])
async def test_advance_equal_to_or_above_the_repair_bill(client, admin_token, advance, how, paid_out):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await repair(client, h, c, advance=advance)
    extra = {"advance_excess": how, "advance_refunds": cash("320")} if how else {}
    r = await bill_repair(client, h, o, **extra)
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["bill_total"], s["order_advance"], s["amount_due"], s["payment_status"]) == (
        "1180.00", "1180.00", "0.00", "paid")
    book = await day_book(client, h, o["order_no"], "order")
    assert (book["money_in"], book["money_out"]) == (f"{D(advance):.2f}", paid_out)
    if how:
        assert "Repair advance refund" in {x["txn_type"] for x in book["rows"]}


async def test_a_repair_is_never_tagged_and_its_bill_has_only_the_charge(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await repair(client, h, c, start=False)
    r = await bill_repair(client, h, o)
    assert r.status_code == 409 and "Start Processing" in r.text
    assert "not started" in (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()["blocked"]
    o = await ok(client, h, f"/{o['id']}/start", {})
    r = await post(client, h, f"/{o['id']}/link", {"order_item_id": o["items"][0]["id"], "tag_number": "X1"})
    assert r.status_code == 409 and "Repair order" in r.text
    for kw, field in (({"repair_charge": None}, "repair_charge"), ({"repair_charge": "0"}, "repair_charge"),
                      ({"discount_mode": "percent", "discount_pct": "5"}, "discount_mode"),
                      ({"lines": [{"product_id": 1}]}, "lines"),
                      ({"exchange": [{"gross_wt": "5", "purity_pct": "80"}]}, "exchange")):
        r = await bill_repair(client, h, o, **kw)
        assert r.status_code == 422 and field in r.text, (kw, r.text)
    r = await bill_repair(client, h, o, customer_id=await customer(client, h))
    assert r.status_code == 422 and "its customer is" in r.text
    # An Amount Charged only on a repair bill; a normal bill still needs an item.
    other = bill(o["customer_id"], [], repair_charge="100")
    r = await save(client, h, other)
    assert r.status_code == 422 and "repair_charge" in r.text and "lines" in r.text
    assert (await get(client, h, o["id"]))["status"] == "in_progress"
    # Saved once per key; a second bill for the order is refused.
    k = key()
    a = await bill_repair(client, h, o, k=k, payments=cash("880"))
    b = await bill_repair(client, h, o, k=k, payments=cash("880"))
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert (await bill_repair(client, h, o, payments=cash("880"))).status_code == 409


async def test_edit_and_cancel_the_repair_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await repair(client, h, c)
    s = (await bill_repair(client, h, o, payments=cash("500"), due_date=TODAY)).json()
    assert s["amount_due"] == "380.00"
    r = await client.post(f"/api/sales/{s['id']}/collect", headers={**h, "Idempotency-Key": key()},
                          json={"payments": cash("380", "UPI")})
    assert r.status_code == 200 and r.json()["amount_due"] == "0.00", r.text
    r = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": key()}, json={
        "reason": "Remark corrected", "discount_mode": "none", "remark": "Clasp replaced"})
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["bill_total"], e["repair_charge"], e["amount_due"], e["order_advance"], e["remark"]) == (
        "1180.00", "1000.00", "0.00", "300.00", "Clasp replaced")
    r = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": key()}, json={
        "reason": "discount", "discount_mode": "final", "final_amount": "1000"})
    assert r.status_code == 422
    before = await pl(client, h)
    r = await cancel(client, h, s["id"], settlement="credit")
    assert r.status_code == 200, r.text
    assert await balance(client, h, o["customer_id"]) == D("1180.00")      # advance + money paid, kept as credit
    o = await get(client, h, o["id"])
    assert (o["status"], o["bill"]["status"]) == ("delivered", "cancelled")
    assert D(before["net_sales"]) - D((await pl(client, h))["net_sales"]) == 1000


async def test_cancel_a_repair_before_billing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await repair(client, h, c)
    o = await ok(client, h, f"/{o['id']}/cancel", {"reason": "Customer took it back", "settlement": "refund",
                                                  "refunds": cash("300")})
    assert (o["status"], o["advance_held"]) == ("cancelled", "0.00")
    db = await day_book(client, h, o["order_no"], "order")
    assert (db["money_in"], db["money_out"]) == ("300.00", "300.00")


async def test_dashboard_and_lists_tell_repairs_apart(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = (await client.get("/api/orders/dashboard", headers=h)).json()
    cust = await customer(client, h)
    rep = await repair(client, h, c, cust=cust)
    new = await order(client, h, c, cust)
    dash = (await client.get("/api/orders/dashboard", headers=h)).json()
    assert dash["repairs"] == before["repairs"] + 1 and dash["repairs_in_progress"] == before["repairs_in_progress"] + 1
    assert dash["in_progress"] == before["in_progress"] + 1 and dash["new_open"] == before["new_open"] + 1
    assert dash["total_open"] == before["total_open"] + 2                  # each order counted once
    for kind, oid in (("repair", rep["id"]), ("new", new["id"])):
        rows = (await client.get("/api/orders", headers=h, params={"customer_id": cust, "order_type": kind})).json()
        assert [(x["id"], x["order_type"]) for x in rows["items"]] == [(oid, kind)]
    assert (await client.get("/api/orders", headers=h, params={"order_type": "x"})).status_code == 422


async def _figures(client, h, cust):
    q = {"date_from": TODAY, "date_to": TODAY}
    sr = (await client.get("/api/reports/sales", headers=h, params=q)).json()
    emp = (await client.get("/api/reports/employee-sales", headers=h, params=q)).json()
    p = await pl(client, h)
    groups = {k: sum(D(r["value"]) for r in sr[k]) for k in ("by_subcategory", "by_product_type", "by_section",
                                                               "by_party_type")}
    rep = {k: next((D(r["value"]) for r in sr[k] if r["label"] == "Repair Services"), D(0))
           for k in ("by_subcategory", "by_product_type", "by_section")}
    return {"taxable": D(sr["revenue"]["taxable"]), "category": sum(D(r["value"]) for r in sr["by_category"]),
            "repair_cat": next((D(r["value"]) for r in sr["by_category"] if r["category"] == "Repair Services"), D(0)),
            **groups, **{f"rep_{k}": v for k, v in rep.items()},
            "employees": D(emp["totals"]["net_sales"]), "pl_sales": D(p["net_sales"]), "pl_cost": D(p["known_cost"]),
            "pl_cat": sum(D(r["value"]) for r in p["by_category"]), "balance": await balance(client, h, cust)}


async def test_reports_reconcile_with_the_repair_services_group(client, admin_token):
    """Sales, every category-type breakdown, Employee Sales, P&L and the Day Book move by the same 1,000;
    the advance is received once and applying it adds no receipt; nothing in stock moves."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    stock = await products()
    o = await repair(client, h, c, cust=cust)
    a = await _figures(client, h, cust)
    s = (await bill_repair(client, h, o, payments=cash("880", "UPI"))).json()
    b = await _figures(client, h, cust)
    delta = {k: b[k] - a[k] for k in a}
    assert delta == {"taxable": 1000, "category": 1000, "repair_cat": 1000, "by_subcategory": 1000,
                     "by_product_type": 1000, "by_section": 1000, "by_party_type": 1000, "rep_by_subcategory": 1000,
                     "rep_by_product_type": 1000, "rep_by_section": 1000, "employees": 1000, "pl_sales": 1000,
                     "pl_cost": 0, "pl_cat": 1000, "balance": 0}
    assert (await day_book(client, h, o["order_no"], "order"))["money_in"] == "300.00"     # the advance, once
    assert (await day_book(client, h, s["bill_no"]))["money_in"] == "880.00"               # only the money paid now
    assert await products() == stock
