"""Product Orders (owner-approved 2026-12-21): the 17 acceptance criteria and the money rules.

Order -> Start Processing -> tag by Order ID (or from a purchase, or link a piece in stock) ->
Ready to Deliver by itself -> delivered on a sale bill whose prices include GST, with the advance
applied once. Every figure is checked to the paisa.
"""
import asyncio
import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.common.dates import business_today
from app.modules.sales import pricing
from tests import _employee
from tests.test_inventory_edit import _edit, _user
from tests.test_purchase_transaction_type import _ctx, _h, gm_line
from tests.test_sales import _purity_id, _set, balance, bill, cancel, customer, exchange_row, save, saved, weight_pieces
from tests.test_tagging_phase3 import _body, _posted, _stored, _tag

pytestmark = pytest.mark.asyncio
D = Decimal
TODAY = business_today().isoformat()
SOON = (business_today() + dt.timedelta(days=2)).isoformat()


def key() -> str:
    return f"ord-{uuid.uuid4().hex}"


async def post(client, h, path, body, k=None):
    return await client.post(f"/api/orders{path}", headers={**h, "Idempotency-Key": k or key()}, json=body)


async def ok(client, h, path, body, k=None):
    r = await post(client, h, path, body, k)
    assert r.status_code in (200, 201), r.text
    return r.json()


def cash(amount, mode="Cash"):
    return [{"mode": mode, "amount": str(amount)}]


async def item(c, **kw):
    return {"description": "Ring", "category_id": c["cat"], "subcategory_id": c["sub"],
            "purity_id": await _purity_id("92.5"), "size": "14", "qty": 1, "approx_wt": "6", "estimate": "5000",
            "instructions": "Matt finish", **kw}


async def order(client, h, c, cust=None, items=None, advance="2000", start=True, **kw):
    cust = cust or await customer(client, h, name="Order Customer")
    o = await ok(client, h, "", {"customer_id": cust, "delivery_date": SOON, "employee_id": _employee.ID,
                                 "items": items or [await item(c)], "payments": cash(advance), **kw})
    if start:
        o = await ok(client, h, f"/{o['id']}/start", {"maker_name": "Ravi", "progress_note": "By Friday"})
    return o


async def tag_body(c, o, n=1, cost="3800", idx=0, **kw):
    total = D(cost) * n
    return {"order_no": o["order_no"], "order_item_id": o["items"][idx]["id"], "purity_id": await _purity_id("92.5"),
            "items": [{"gross_wt": "6", "sale_mc": "15", "section_id": c["section"], "cost": cost} for _ in range(n)],
            "paid_to": "Ravi Goldsmith", "payments": cash(total, "UPI"), **kw}


async def get(client, h, oid):
    r = await client.get(f"/api/orders/{oid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def deliver(client, h, o, prices, k=None, **kw):
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()
    body = bill(o["customer_id"], [], order_id=o["id"],
                lines=[{"product_id": ln["product_id"], "order_price": p} for ln, p in zip(ctx["lines"], prices)], **kw)
    body.pop("silver_rate")
    return await save(client, h, body, k)


async def ready(client, h, c, n=1, **kw):
    o = await order(client, h, c, items=[await item(c, qty=n)], **kw)
    await ok(client, h, "/tag", await tag_body(c, o, n))
    o = await get(client, h, o["id"])
    assert o["status"] == "ready"
    return o


async def day_book(client, h, order_no, source=None):
    r = await client.get("/api/reports/day-book", headers=h, params={
        "date_from": TODAY, "date_to": TODAY, "search": order_no, **({"source": source} if source else {})})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ the approved figures
async def test_gst_is_worked_back_once_on_the_total():
    rates = pricing.TaxRates(D("1.5"), D("1.5"), D("0"))
    lines, t = pricing.order_totals([D("5200"), D("3100")], rates=rates)
    assert (t.cgst, t.sgst, t.taxable, t.bill_total) == (D("120.87"), D("120.87"), D("8058.26"), D("8300.00"))
    assert lines == [D("5048.55"), D("3009.71")]
    for total in range(1, 40000, 173):                     # always ends exactly on the total
        f = D(total) / 100
        ls, t = pricing.order_totals([f, f * 3], rates=rates)
        assert t.taxable + t.cgst + t.sgst == f * 4 and sum(ls) == t.taxable


# ------------------------------------------------------------------ order, advance, receipt
async def test_create_needs_an_advance_a_date_and_a_valid_item(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    base = {"customer_id": cust, "delivery_date": SOON, "items": [await item(c)]}
    r = await post(client, h, "", base)
    assert r.status_code == 422 and "advance greater than 0" in r.text
    r = await post(client, h, "", {**base, "payments": cash("0")})
    assert r.status_code == 422
    r = await post(client, h, "", {**base, "payments": cash("5", "Customer Balance")})
    assert r.status_code == 422
    yesterday = (business_today() - dt.timedelta(days=1)).isoformat()
    r = await post(client, h, "", {**base, "payments": cash("5"), "delivery_date": yesterday})
    assert r.status_code == 422 and "delivery_date" in r.text
    r = await post(client, h, "", {**base, "payments": cash("5"), "items": [{**await item(c), "subcategory_id": 999999}]})
    assert r.status_code == 422 and "items.0.subcategory_id" in r.text


async def test_create_once_per_key_and_numbers_run(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    body = {"customer_id": cust, "delivery_date": SOON, "items": [await item(c)], "payments": cash("500")}
    k = key()
    a, b = await asyncio.gather(post(client, h, "", body, k), post(client, h, "", body, k))
    assert {a.status_code, b.status_code} <= {200, 201} and a.json()["id"] == b.json()["id"]
    o = a.json()
    assert o["order_no"][0] == "O" and o["status"] == "ordered" and o["advance_held"] == "500.00"
    assert o["balance"] == "4500.00" and o["days_left"] == 2
    r = await post(client, h, "", {**body, "remark": "other"}, k)
    assert r.status_code == 409 and r.json()["code"] == "idempotency_conflict"
    two = await ok(client, h, "", body)
    assert int(two["order_no"][-5:]) == int(o["order_no"][-5:]) + 1
    # An advance is money held: no revenue, nothing in the customer's ledger.
    assert await balance(client, h, cust) == 0


async def test_more_advances_and_their_receipts(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c, start=False)
    o = await ok(client, h, f"/{o['id']}/advances", {"payments": [*cash("300"), *cash("200", "UPI")]})
    assert o["advance_received"] == "2500.00"
    ev1 = next(p["event_no"] for p in o["payments"] if p["receipt_no"].endswith("/1"))
    first = (await client.get(f"/api/orders/{o['id']}/receipt?event_no={ev1}", headers=h)).json()
    assert (first["receipt_no"], first["amount"], first["advance_total"], first["balance"]) == (
        f"{o['order_no']}/1", "2000.00", "2000.00", "3000.00")
    # Print Receipt with no entry chosen prints the latest advance, with the running total.
    second = (await client.get(f"/api/orders/{o['id']}/receipt", headers=h)).json()
    assert (second["receipt_no"], second["amount"], second["advance_total"], second["balance"]) == (
        f"{o['order_no']}/2", "500.00", "2500.00", "2500.00")
    assert not any("cost" in k or "gst" == k or "tax" in k for k in second)
    db = await day_book(client, h, o["order_no"], "order")
    assert (db["money_in"], db["money_out"], db["count"]) == ("2500.00", "0.00", 3)


# ------------------------------------------------------------------ tagging by Order ID (criteria 1-7)
async def test_tagging_reserves_and_only_the_last_piece_makes_it_ready(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c, items=[await item(c, qty=3)], start=False)
    r = await post(client, h, "/tag", await tag_body(c, o))
    assert r.status_code == 409 and "Start Processing" in r.text            # not started yet
    o = await ok(client, h, f"/{o['id']}/start", {})
    sug = (await client.get("/api/orders/suggestions", headers=h, params={"q": o["order_no"][-7:]})).json()
    assert [(s["order_no"], s["pending_qty"]) for s in sug] == [(o["order_no"], 3)]
    t = await ok(client, h, "/tag", await tag_body(c, o, 2))
    assert (t["order_status"], t["reserved_qty"], t["qty"]) == ("in_progress", 2, 3)
    assert len(t["created"][0]["tag_number"]) == 8
    r = await post(client, h, "/tag", await tag_body(c, o, 2))
    assert r.status_code == 409 and "only 1 more" in r.text                 # never over-tagged
    t = await ok(client, h, "/tag", await tag_body(c, o, 1))
    assert t["order_status"] == "ready"
    o = await get(client, h, o["id"])
    assert (o["status"], o["tagged"]) == ("ready", 3)
    piece = o["items"][0]["pieces"][0]
    assert piece["purchase_value"] == "3800.00" and piece["source"] == "order"
    # Inventory: normal stock, the order is its source and holds it; no dealer, no purchase.
    p = (await client.get(f"/api/inventory/{piece['product_id']}", headers=h)).json()
    assert p["receipt_number"] == o["order_no"] and p["status"] == "in_stock" and p["dealer"] is None
    assert p["source_order"]["id"] == o["id"] and p["linked_order"]["reserved"] is True
    assert (await _stored(piece["product_id"])).purchase_item_id is None


async def test_what_was_paid_is_in_the_day_book_once_and_nowhere_else(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c, items=[await item(c, qty=2)])
    exp = (await client.get(f"/api/reports/expenses?date_from={TODAY}&date_to={TODAY}", headers=h)).json()
    body = await tag_body(c, o, 2, payments=[*cash("5000", "UPI"), *cash("2600")])
    k = key()
    first = await ok(client, h, "/tag", body, k)
    again = await post(client, h, "/tag", body, k)                         # a lost answer, retried
    assert again.json() == first and again.headers["Idempotent-Replayed"] == "true"
    status = (await client.get(f"/api/orders/tag-requests/{k}", headers=h)).json()
    assert status["result"] == first
    db = await day_book(client, h, o["order_no"], "order_cost")
    assert (db["money_in"], db["money_out"], db["count"]) == ("0.00", "7600.00", 2)
    assert db["rows"][0]["party"] == "Ravi Goldsmith"
    assert (await client.get(f"/api/reports/expenses?date_from={TODAY}&date_to={TODAY}", headers=h)).json() == exp
    # It is cost: hidden from a user without sale:view_cost.
    low = await _user(client, h, ["order:read", "inventory:read"])
    d = await get(client, low, o["id"])
    assert d["cost_visible"] is False and d["acquisitions"][0]["total_cost"] is None and not d["acquisitions"][0]["payments"]
    assert all(p["purchase_value"] is None for p in d["items"][0]["pieces"])
    assert "7600" not in str(d) and "3800" not in str(d)
    assert "order_cost" not in [s["key"] for s in (await day_book(client, low, o["order_no"]))["sources"]]


@pytest.mark.parametrize("change,text", [
    ({"payments": cash("3799")}, "add up exactly"),
    ({"paid_to": ""}, "who was paid"),
    ({"payments": []}, "payments"),
    ({"purity_id": None}, "purity"),
    ({"cost": "0"}, "cost"),
    ({"sale_mc": "0"}, "Sale MC"),
    ({"section_id": None}, "Section is required"),
    ({"gross_wt": "0"}, "gross_wt"),
])
async def test_a_refused_tagging_changes_nothing(client, admin_token, change, text):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c)
    body = await tag_body(c, o)
    for k, v in change.items():
        (body["items"][0] if k in body["items"][0] else body)[k] = v
    r = await post(client, h, "/tag", body)
    assert r.status_code == 422 and text in r.text, r.text
    after = await get(client, h, o["id"])
    assert after["status"] == "in_progress" and after["tagged"] == 0 and after["acquisitions"] == []
    assert (await day_book(client, h, o["order_no"], "order_cost"))["count"] == 0


async def test_pieces_sold_by_the_piece(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c, items=[await item(c, qty=2, transaction_type="piece", purity_id=None, approx_wt=None)])
    body = {"order_no": o["order_no"], "order_item_id": o["items"][0]["id"], "transaction_type": "piece", "quantity": 2,
            "section_id": c["section"], "sale_price": "900", "unit_cost": "600", "paid_to": "Shop A",
            "payments": cash("1200")}
    r = await post(client, h, "/tag", {**body, "sale_price": "0"})
    assert r.status_code == 422 and "Sale Piece Price" in r.text
    r = await post(client, h, "/tag", {**body, "payments": cash("600")})   # unit cost is not the total
    assert r.status_code == 422 and "1,200.00" in r.text
    t = await ok(client, h, "/tag", body)
    assert t["order_status"] == "ready"
    p = await _stored(t["created"][0]["id"])
    assert (p.purchase_value, p.sale_price, p.pcs_rate) == (D("600"), D("900"), D("0"))
    r = await _edit(client, h, p.id, sale_price="950")
    assert r.status_code == 200, r.text


async def test_tagging_from_a_purchase_keeps_the_purchase_and_pays_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c, items=[await item(c, qty=2)])
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="18")])
    row = {"gross_wt": "6", "sale_mc": "15"}
    body = _body(p, [row] * 3, order_item_id=o["items"][0]["id"])
    r = await _tag(client, h, body)
    assert r.status_code == 409 and "only 2 more" in r.text
    k = key()
    body = _body(p, [row] * 2, order_item_id=o["items"][0]["id"])
    r = await _tag(client, h, body, k)
    assert r.status_code == 201 and r.json()["order"]["order_status"] == "ready", r.text
    assert (await _tag(client, h, body, k)).json() == r.json()
    piece = await _stored(r.json()["created"][0]["id"])
    assert piece.purchase_item_id == p["items"][0]["id"] and piece.order_item_id is None
    assert piece.receipt_number == p["receipt_no"] and piece.purchase_value > 0
    assert (await day_book(client, h, o["order_no"], "order_cost"))["count"] == 0
    assert (await _tag(client, h, _body(p, [row]))).status_code == 201       # the extra piece, normally
    # The purchase cannot be cancelled while it holds a reserved piece.
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "wrong purchase"})
    assert r.status_code == 409 and o["order_no"] in r.text
    low = await _user(client, h, ["inventory:read", "inventory:create"])
    r = await _tag(client, low, body)
    assert r.status_code == 403


async def test_linking_a_piece_in_stock(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    (a,) = await weight_pieces(client, h, c)
    tag_no = (await _stored(a)).tag_number
    o, other = await order(client, h, c), await order(client, h, c)
    link = {"order_item_id": o["items"][0]["id"], "tag_number": tag_no}
    o = await ok(client, h, f"/{o['id']}/link", link)
    assert o["status"] == "ready" and o["items"][0]["pieces"][0]["source"] == "stock"
    r = await post(client, h, f"/{other['id']}/link", {"order_item_id": other["items"][0]["id"], "tag_number": tag_no})
    assert r.status_code == 409 and o["order_no"] in r.text                 # held by one order only
    assert (await _stored(a)).purchase_value == D("1135.32")


# ------------------------------------------------------------------ reservations (criteria 8, 16, 17)
async def test_a_reserved_piece_is_refused_everywhere_else(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    (a,) = await weight_pieces(client, h, c)
    tag_no = (await _stored(a)).tag_number
    o = await order(client, h, c)
    o = await ok(client, h, f"/{o['id']}/link", {"order_item_id": o["items"][0]["id"], "tag_number": tag_no})
    cust = await customer(client, h)
    no = o["order_no"]
    r = await client.get("/api/sales/sellable", headers=h, params={"tag": tag_no})
    assert r.status_code == 409 and no in r.text
    r = await save(client, h, bill(cust, [a]))
    assert r.status_code == 422 and no in r.text
    (b,) = await weight_pieces(client, h, c)
    s = await saved(client, h, bill(cust, [b]))
    r = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": key()}, json={
        "reason": "add a piece", "discount_mode": "none", "due_date": SOON, "add_lines": [{"product_id": a}]})
    assert r.status_code == 422 and no in r.text
    r = await client.delete(f"/api/inventory/{a}?reason=mistake", headers=h)
    assert r.status_code == 409 and no in r.text
    r = await client.get("/api/purchase-returns/piece", headers=h, params={"tag": tag_no})
    assert r.status_code == 422 and no in r.text
    # Released (with a reason), it is normal stock again and the order is short.
    r = await post(client, h, f"/{o['id']}/release", {"product_id": a, "reason": "x"})
    assert r.status_code == 422
    o = await ok(client, h, f"/{o['id']}/release", {"product_id": a, "reason": "Customer wants another"})
    assert (o["status"], o["tagged"]) == ("in_progress", 0)
    assert o["items"][0]["pieces"][0]["status"] == "released"
    assert (await save(client, h, bill(cust, [a]))).status_code == 201


async def test_two_orders_and_a_sale_race_for_one_piece(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    for _ in range(3):
        (a,) = await weight_pieces(client, h, c)
        tag_no = (await _stored(a)).tag_number
        o1, o2 = await order(client, h, c), await order(client, h, c)
        rs = await asyncio.gather(*(post(client, h, f"/{o['id']}/link", {
            "order_item_id": o["items"][0]["id"], "tag_number": tag_no}) for o in (o1, o2)),
            save(client, h, bill(cust, [a])))
        assert sum(r.status_code in (200, 201) for r in rs) == 1, [r.text for r in rs]


async def test_quantity_changes_reassess_readiness(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c, 2)

    async def put(o, status=200, **kw):
        it = o["items"][0]
        body = {"delivery_date": SOON, "remark": "", "items": [{**await item(c), "id": it["id"], **kw}]}
        r = await client.put(f"/api/orders/{o['id']}", headers={**h, "Idempotency-Key": key()}, json=body)
        assert r.status_code == status, r.text
        return r.json()
    r = await put(o, 422, qty=1)
    assert "already reserved" in str(r)
    o = await put(o, qty=3)
    assert o["status"] == "in_progress"
    o = await put(o, qty=2, estimate="9000")
    assert o["status"] == "ready" and o["estimate_total"] == "9000.00"


async def test_undoing_a_mistaken_tagging(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c, 2)
    pid = o["items"][0]["pieces"][0]["product_id"]
    o = await ok(client, h, f"/{o['id']}/release", {"product_id": pid, "reason": "Wrong finish"})
    r = await client.delete(f"/api/inventory/{pid}?reason=mistake", headers=h)
    assert r.status_code == 409 and "undo its tagging" in r.text
    acq = o["acquisitions"][0]
    assert acq["can_cancel"] is True and len(acq["tags"]) == 2
    o = await ok(client, h, f"/{o['id']}/acquisitions/{acq['id']}/undo", {"reason": "Wrong cost entered"})
    assert (o["status"], o["tagged"], o["acquisitions"][0]["status"]) == ("in_progress", 0, "cancelled")
    assert (await _stored(pid)).status == "voided"
    assert (await day_book(client, h, o["order_no"], "order_cost"))["count"] == 0
    r = await post(client, h, f"/{o['id']}/acquisitions/{acq['id']}/undo", {"reason": "Wrong cost entered"})
    assert r.status_code == 409


# ------------------------------------------------------------------ delivery (criteria 9-16)
async def test_deliver_the_worked_example(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()
    assert (ctx["blocked"], ctx["advance_held"], ctx["customer_id"], ctx["employee_id"]) == (
        "", "2000.00", o["customer_id"], _employee.ID)
    assert [ln["tag_number"] for ln in ctx["lines"]] == [o["items"][0]["pieces"][0]["tag_number"]]
    # Refused bills leave the order Ready.
    r = await deliver(client, h, o, ["5200"], payments=cash("3300"))
    assert r.status_code == 422 and "3,200.00" in r.text
    r = await deliver(client, h, o, [None], payments=cash("1"))
    assert r.status_code == 422 and "final price" in r.text
    assert (await get(client, h, o["id"]))["status"] == "ready"
    r = await deliver(client, h, o, ["5200"], payments=cash("3200", "UPI"))
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["taxable_value"], s["cgst"], s["sgst"], s["bill_total"], s["net_payable"]) == (
        "5048.54", "75.73", "75.73", "5200.00", "5200.00")
    assert (s["order_no"], s["order_advance"], s["amount_paid"], s["amount_due"], s["payment_status"]) == (
        o["order_no"], "2000.00", "3200.00", "0.00", "paid")
    assert (s["markup"], s["items"][0]["markup_pct"], s["items"][0]["order_price"]) == ("1248.54", "32.86", "5200.00")
    o = await get(client, h, o["id"])
    assert (o["status"], o["bill_no"], o["advance_applied"], o["advance_held"]) == (
        "delivered", s["bill_no"], "2000.00", "0.00")
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert (inv["order_no"], inv["order_advance"], inv["net_payable"]) == (o["order_no"], "2000.00", "5200.00")
    # The advance is in the Day Book on its own, never again as the bill's payment.
    assert (await day_book(client, h, s["bill_no"]))["money_in"] == "3200.00"
    assert await balance(client, h, o["customer_id"]) == 0
    p = (await client.get(f"/api/inventory/{s['items'][0]['product_id']}", headers=h)).json()
    assert p["status"] == "sold" and p["linked_order"] == {"id": o["id"], "order_no": o["order_no"], "reserved": False}
    for path, body in (("/advances", {"payments": cash("1")}), ("/cancel", {"reason": "too late now"})):
        assert (await post(client, h, f"/{o['id']}{path}", body)).status_code == 409


async def test_two_deliveries_race_and_one_bill_is_saved(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    rs = await asyncio.gather(*(deliver(client, h, o, ["5200"], due_date=SOON) for _ in range(3)))
    assert sorted(r.status_code for r in rs)[0] == 201 and sum(r.status_code == 201 for r in rs) == 1, [r.text for r in rs]
    o = await get(client, h, o["id"])
    assert o["advance_applied"] == "2000.00" and o["bill"]["amount_due"] == "3200.00"


async def test_the_same_delivery_retried_returns_the_same_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()
    body = bill(o["customer_id"], [], order_id=o["id"], payments=cash("3200"),
                lines=[{"product_id": ctx["lines"][0]["product_id"], "order_price": "5200"}])
    k = key()
    a, b = await asyncio.gather(save(client, h, body, k), save(client, h, body, k))     # a double click
    assert a.status_code == 201 and b.status_code == 201 and a.json()["id"] == b.json()["id"]


async def test_the_bill_carries_exactly_the_orders_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c, 2)
    (extra,) = await weight_pieces(client, h, c)
    ids = [p["product_id"] for p in o["items"][0]["pieces"]]

    def body(lines, **kw):
        return bill(kw.pop("cust", o["customer_id"]), [], order_id=o["id"], lines=lines, **kw)
    one = {"product_id": ids[0], "order_price": "100"}
    two = {"product_id": ids[1], "order_price": "100"}
    for lines, kw, text in (
            ([one], {}, "exactly the pieces"),
            ([one, two, {"product_id": extra, "order_price": "5"}], {}, "exactly the pieces"),
            ([one, {**two, "delivered": False}], {}, "together"),
            ([one, two], {"discount_mode": "percent", "discount_pct": "5"}, "discounts are not used"),
            ([one, two], {"cust": await customer(client, h)}, "its customer is")):
        r = await save(client, h, body(lines, **kw))
        assert r.status_code == 422 and text in r.text, r.text
    r = await save(client, h, {**bill(o["customer_id"], [extra]), "lines": [{"product_id": extra, "order_price": "5"}]})
    assert r.status_code == 422                                             # order prices only on an order bill
    assert (await get(client, h, o["id"]))["status"] == "ready"


@pytest.mark.parametrize("how", ["refund", "credit"])
async def test_an_advance_above_the_bill_is_refunded_or_kept(client, admin_token, how):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c, advance="6000")
    r = await deliver(client, h, o, ["5200"])
    assert r.status_code == 422 and "800.00" in r.text
    extra = {"advance_excess": how, **({"advance_refunds": cash("800")} if how == "refund" else {})}
    r = await deliver(client, h, o, ["5200"], **extra)
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["order_advance"], s["amount_paid"], s["amount_due"]) == ("5200.00", "0.00", "0.00")
    assert await balance(client, h, o["customer_id"]) == (D("800") if how == "credit" else 0)
    db = await day_book(client, h, o["order_no"], "order")
    assert (db["money_in"], db["money_out"]) == ("6000.00", "800.00" if how == "refund" else "0.00")
    # Cancelling the bill gives back exactly what it used, by the mode it came in.
    pv = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert pv["money_paid"] == "5200.00" and pv["paid_by_mode"] == [{"mode": "Cash", "amount": "5200.00"}]


async def test_old_silver_and_customer_balance_with_the_advance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()
    body = bill(o["customer_id"], [], order_id=o["id"], exchange=[exchange_row()], due_date=SOON,
                lines=[{"product_id": ctx["lines"][0]["product_id"], "order_price": "5200"}])
    r = await save(client, h, body)                                         # 5,200 - 1,406 - 2,000
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["net_payable"], s["order_advance"], s["amount_due"], s["payment_status"]) == (
        "3794.00", "2000.00", "1794.00", "partly_paid")
    assert s["taxable_value"] == "5048.54"                                  # the advance never lowers it
    assert await balance(client, h, o["customer_id"]) == D("-1794")
    r = await client.post(f"/api/sales/{s['id']}/collect", headers={**h, "Idempotency-Key": key()},
                          json={"payments": cash("1000")})
    assert r.status_code == 200 and (r.json()["amount_due"], r.json()["order_advance"]) == ("794.00", "2000.00"), r.text
    # The order list shows the final bill and what is still due on it, not the estimate.
    row = (await client.get(f"/api/orders?customer_id={o['customer_id']}", headers=h)).json()["items"][0]
    assert (row["status"], row["bill_status"], row["bill_total"], row["balance"]) == (
        "delivered", "active", s["bill_total"], "794.00")


# ------------------------------------------------------------------ after delivery
@pytest.mark.parametrize("how", ["refund", "credit"])
async def test_cancelling_the_delivery_bill(client, admin_token, how):
    """The applied advance is settled like other money paid; the order never reopens."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    s = (await deliver(client, h, o, ["5200"], payments=cash("3200", "UPI"))).json()
    pv = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert pv["money_paid"] == "5200.00" and pv["order_advance"] == "2000.00"
    async def pl():
        q = f"date_from={s['bill_date']}&date_to={s['bill_date']}"
        return (await client.get(f"/api/reports/profit-loss?{q}", headers=h)).json()
    before = await pl()
    kw = {"refunds": [*cash("2000"), *cash("3200", "UPI")]} if how == "refund" else {}
    r = await cancel(client, h, s["id"], settlement=how, items_returned=True, **kw)
    assert r.status_code == 200, r.text
    assert await balance(client, h, o["customer_id"]) == (D("5200") if how == "credit" else 0)
    o = await get(client, h, o["id"])
    assert (o["status"], o["bill"]["status"], o["events"][-1]["kind"]) == ("delivered", "cancelled", "bill_cancelled")
    row = (await client.get(f"/api/orders?customer_id={o['customer_id']}", headers=h)).json()["items"][0]
    assert (row["bill_status"], row["bill_total"], row["balance"]) == ("cancelled", "5200.00", "0.00")
    # A cancelled bill is not a sale: Profit & Loss drops it, its revenue and its cost.
    after = await pl()
    assert (after["bills"], D(after["net_sales"]), D(after["known_cost"])) == (
        before["bills"] - 1, D(before["net_sales"]) - D("5048.54"), D(before["known_cost"]) - D("3800"))
    pid = s["items"][0]["product_id"]
    p = (await client.get(f"/api/inventory/{pid}", headers=h)).json()
    assert p["status"] == "in_stock" and p["linked_order"] is None and p["source_order"]["id"] == o["id"]
    assert (await save(client, h, bill(await customer(client, h), [pid]))).status_code == 201


async def test_editing_the_delivery_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c, items=[await item(c), await item(c, description="Chain", estimate="3000")],
                    advance="4000")
    await ok(client, h, "/tag", await tag_body(c, o))
    await ok(client, h, "/tag", await tag_body(c, o, idx=1, cost="2000"))
    s = (await deliver(client, h, o, ["5200", "3100"], payments=cash("4300", "UPI"))).json()
    assert (s["bill_total"], s["cgst"]) == ("8300.00", "120.87")
    assert [i["line_value"] for i in s["items"]] == ["5048.55", "3009.71"]
    ring, chain = (i["product_id"] for i in s["items"])
    draft = {"remove_product_ids": [ring], "discount_mode": "none"}
    pv = (await client.post(f"/api/sales/{s['id']}/edit-preview", headers=h, json=draft)).json()
    assert (pv["bill_total"], pv["money_excess"], pv["order_advance"], pv["amount_paid"]) == (
        "3100.00", "5200.00", "3100.00", "0.00"), pv
    body = {**draft, "reason": "Ring returned", "items_returned": True, "settlement": "refund",
            "refunds": [*cash("4300", "UPI"), *cash("900")]}
    r = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": key()}, json=body)
    assert r.status_code == 200, r.text
    e = r.json()
    line = next(i for i in e["items"] if i["is_active"])
    assert (e["bill_total"], line["order_price"], e["order_advance"], e["amount_due"]) == ("3100.00", "3100.00", "3100.00", "0.00")
    assert D(line["line_value"]) == D(e["taxable_value"]) == D(e["subtotal"])
    pv = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert pv["paid_by_mode"] == [{"mode": "Cash", "amount": "3100.00"}]
    for bad in ({"discount_mode": "final", "final_amount": "3000"}, {"discount_mode": "none", "add_lines": [{"product_id": ring}]}):
        r = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": key()},
                              json={"reason": "not allowed", **bad})
        assert r.status_code == 422, r.text


# ------------------------------------------------------------------ cancel the order
@pytest.mark.parametrize("how", ["refund", "credit"])
async def test_cancelling_an_order_gives_the_whole_advance_back(client, admin_token, how):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    r = await post(client, h, f"/{o['id']}/cancel", {"reason": "Customer moved"})
    assert r.status_code == 422 and "2,000.00" in r.text
    r = await post(client, h, f"/{o['id']}/cancel", {"reason": "Customer moved", "settlement": "refund",
                                                     "refunds": cash("1500")})
    assert r.status_code == 422                                              # the shop keeps nothing
    body = {"reason": "Customer moved", "settlement": how, **({"refunds": cash("2000")} if how == "refund" else {})}
    k = key()
    o = await ok(client, h, f"/{o['id']}/cancel", body, k)
    assert (await ok(client, h, f"/{o['id']}/cancel", body, k))["id"] == o["id"]
    assert (o["status"], o["advance_held"]) == ("cancelled", "0.00")
    assert await balance(client, h, o["customer_id"]) == (D("2000") if how == "credit" else 0)
    db = await day_book(client, h, o["order_no"], "order")
    assert (db["money_in"], db["money_out"]) == ("2000.00", "2000.00" if how == "refund" else "0.00")
    # The piece stays, with its source and what was paid for it, and is sold normally.
    assert (await day_book(client, h, o["order_no"], "order_cost"))["money_out"] == "3800.00"
    pid = o["items"][0]["pieces"][0]["product_id"]
    p = (await client.get(f"/api/inventory/{pid}", headers=h)).json()
    assert p["linked_order"] is None and p["source_order"]["id"] == o["id"] and p["purchase_value"] == "3800.00"
    # The cancellation receipt: what was given back and how; no cost, not a tax invoice.
    # Print Receipt on a cancelled order prints its cancellation receipt.
    rc = (await client.get(f"/api/orders/{o['id']}/receipt", headers=h)).json()
    assert (rc["kind"], rc["settlement"], rc["amount"], rc["advance_total"], rc["cancel_reason"]) == (
        "cancellation", how, "2000.00", "2000.00", "Customer moved")
    assert [p["amount"] for p in rc["payments"]] == (["2000.00"] if how == "refund" else [])
    assert not any("cost" in k or "purchase" in k or "dealer" in k or "maker" in k for k in rc)
    assert (await save(client, h, bill(await customer(client, h), [pid]))).status_code == 201


async def test_a_customer_with_an_open_order_is_not_deleted(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await order(client, h, c)
    r = await client.delete(f"/api/customers/{o['customer_id']}", headers=h)
    assert r.status_code == 409 and o["order_no"] in r.text


# ------------------------------------------------------------------ permissions, lists, reports
async def test_permissions(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    reader = await _user(client, h, ["order:read"])
    assert (await client.get("/api/orders", headers=reader)).status_code == 200
    for path, body in (("", {}), (f"/{o['id']}/start", {}), ("/tag", {}), (f"/{o['id']}/cancel", {}),
                       (f"/{o['id']}/release", {}), (f"/{o['id']}/link", {})):
        assert (await post(client, reader, path, body)).status_code == 403, path
    assert (await client.get(f"/api/orders/{o['id']}/delivery", headers=reader)).status_code == 403
    assert (await deliver(client, h, o, ["5200"], due_date=SOON)).status_code == 201
    updater = await _user(client, h, ["order:read", "order:update"])
    o = await order(client, h, c)
    r = await post(client, updater, "/tag", await tag_body(c, o))
    assert r.status_code == 403 and "inventory:create" in r.text
    nobody = await _user(client, h, ["inventory:read"])
    assert (await client.get(f"/api/orders/{o['id']}", headers=nobody)).status_code == 403


async def test_list_dashboard_and_stock_report(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = (await client.get("/api/orders/dashboard", headers=h)).json()
    cust = await customer(client, h)
    late = await order(client, h, c, cust, delivery_date=TODAY)
    far = await order(client, h, c, cust, delivery_date=(business_today() + dt.timedelta(days=30)).isoformat())
    dash = (await client.get("/api/orders/dashboard", headers=h)).json()
    assert dash["due_today"] == before["due_today"] + 1 and dash["in_progress"] == before["in_progress"] + 2
    assert D(dash["advances_held"]) == D(before["advances_held"]) + 4000
    rows = (await client.get("/api/orders", headers=h, params={"customer_id": cust})).json()
    assert [r["id"] for r in rows["items"]] == [late["id"], far["id"]]
    assert rows["summary"] == {"count": 2, "estimate_total": "10000.00", "advance_held": "4000.00"}
    for sort in ("order_no", "delivery_date", "customer_name", "status", "qty", "balance", "advance_held", "employee_name"):
        r = await client.get("/api/orders", headers=h, params={"customer_id": cust, "sort_by": sort, "sort_dir": "desc"})
        assert r.status_code == 200, r.text
    r = (await client.get("/api/orders", headers=h, params={"customer_id": cust, "due": "today"})).json()
    assert [x["id"] for x in r["items"]] == [late["id"]]
    await ok(client, h, "/tag", await tag_body(c, late))
    st = (await client.get("/api/reports/stock", headers=h, params={"source": "order", "search": late["order_no"]})).json()
    assert st["summary"]["pieces"] == 1 and st["rows"][0]["source_label"] == "Product Order"
    assert st["rows"][0]["order_id"] == late["id"] and st["summary"]["known_value"] == "3800.00"
    for q in ("/api/dashboard/summary", "/api/reports/sales", "/api/reports/profit-loss"):
        r = await client.get(q, headers=h, params={"date_from": TODAY, "date_to": TODAY})
        assert r.status_code == 200, r.text


async def test_a_weight_piece_acquired_for_an_order_is_edited_like_any_piece(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    o = await ready(client, h, c)
    pid = o["items"][0]["pieces"][0]["product_id"]
    r = await _edit(client, h, pid, gross_wt="7", sale_mc="20")
    assert r.status_code == 200 and r.json()["net_wt"] == "7.000", r.text
    assert (await _stored(pid)).purchase_value == D("3800")
    # The correction keeps the Tag Number, the Order ID it came from and the reservation.
    o = await get(client, h, o["id"])
    piece = o["items"][0]["pieces"][0]
    assert (o["status"], piece["status"], piece["tag_number"]) == ("ready", "reserved", (await _stored(pid)).tag_number)
    assert (await client.get(f"/api/inventory/{pid}", headers=h)).json()["source_order"]["id"] == o["id"]
    r = await _edit(client, h, pid, purchase_value="1")
    assert r.status_code == 422
    await _set(pid, purchase_value=D("3800"))
