"""Sales Stage 4 (owner approval 2026-12-12): Sold Items and delivery (ERP-DEV-040), Pending
Payments and payment collection (ERP-DEV-041), Dashboard Sales and Exchange (ERP-DEV-057/058).

A one-piece bill here is the design piece (Sale Value 1,168.12) + CGST / SGST 1.5 % (17.52
each) = Bill Total 1,203.16.
"""
import asyncio
import datetime as dt
from app.common.dates import business_today
from decimal import Decimal

import pytest
from sqlalchemy import select

from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import (
    _db,
    _key,
    _stored,
    balance,
    bill,
    cancel,
    customer,
    exchange_row,
    saved,
    weight_pieces,
)
from tests.test_sales_edit import edit

pytestmark = pytest.mark.asyncio
D = Decimal
TODAY = business_today()


async def collect(client, h, sale_id, payments, key=None, **kw):
    return await client.post(f"/api/sales/{sale_id}/collect", headers={**h, "Idempotency-Key": key or _key()},
                             json={"payments": payments, **kw})


async def deliver(client, h, line_ids, key=None):
    return await client.post("/api/sales/deliver", headers={**h, "Idempotency-Key": key or _key()},
                             json={"sale_item_ids": line_ids})


async def detail(client, h, sale_id):
    r = await client.get(f"/api/sales/{sale_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def unpaid_bill(client, h, n=1, **kw):
    """A customer bill of ``n`` design pieces, not delivered, nothing paid."""
    c = await _ctx(client, h)
    ids = await weight_pieces(client, h, c, n)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, ids, lines=[{"product_id": i, "delivered": False} for i in ids], **kw))
    return s, ids, cust, c


async def ledger_entries(sale_id):
    from app.modules.customers.ledger import CustomerLedgerEntry
    rows = await _db(lambda s: s.execute(select(CustomerLedgerEntry).where(
        CustomerLedgerEntry.source_type == "sale", CustomerLedgerEntry.source_id == sale_id)
        .order_by(CustomerLedgerEntry.id)))
    return [(e.operation, D(e.amount)) for e in rows.scalars()]


# ------------------------------------------------------------------ collection
async def test_partial_then_full_collection_with_several_modes(client, admin_token):
    h = _h(admin_token)
    s, ids, cust, _ = await unpaid_bill(client, h, payments=[{"mode": "Cash", "amount": "203.16"}])
    assert (s["amount_due"], s["payment_status"], await balance(client, h, cust)) == ("1000.00", "partly_paid",
                                                                                      D("-1000.00"))
    r = await collect(client, h, s["id"], [{"mode": "UPI", "amount": "300", "reference": "UTR123"},
                                           {"mode": "Cheque", "amount": "100", "reference": "CHQ 9"}])
    assert r.status_code == 200, r.text
    b = r.json()
    assert (b["amount_paid"], b["amount_due"], b["payment_status"], b["due_date"]) == (
        "603.16", "600.00", "partly_paid", s["due_date"])
    assert await balance(client, h, cust) == D("-600.00")
    # The original sale payment is untouched; the collection is its own event.
    pays = [(p["event_kind"], p["mode"], p["amount"], p["reference"]) for p in b["payments"]]
    assert pays == [("sale", "Cash", "203.16", ""), ("collection", "UPI", "300.00", "UTR123"),
                    ("collection", "Cheque", "100.00", "CHQ 9")]
    ev = [e for e in b["events"] if e["kind"] == "collection"]
    assert len(ev) == 1 and ev[0]["details"]["collected"] == "400.00" and ev[0]["actor_name"]
    r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "600"}])
    b = r.json()
    assert (b["amount_paid"], b["amount_due"], b["payment_status"], b["due_date"]) == ("1203.16", "0.00", "paid", None)
    assert await balance(client, h, cust) == D("0.00")
    assert await ledger_entries(s["id"]) == [("sale_due", D("-1000.00")), ("collection", D("400.00")),
                                             ("collection", D("600.00"))]
    # Fully paid: no more collection, and the bill leaves Pending Payments.
    r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "1"}])
    assert r.status_code == 409 and "nothing outstanding" in r.json()["message"]
    pending = (await client.get(f"/api/sales?pending=true&customer_id={cust}", headers=h)).json()
    assert pending["total"] == 0


async def test_collection_refusals(client, admin_token):
    h = _h(admin_token)
    s, ids, cust, c = await unpaid_bill(client, h)
    bad = [
        ([{"mode": "Cash", "amount": "1203.17"}], "more than the amount outstanding"),
        ([{"mode": "Cash", "amount": "10"}, {"mode": "Cash", "amount": "5"}], "entered twice"),
        ([{"mode": "Customer Balance", "amount": "10"}], "Choose a payment mode"),
        ([{"mode": "Gold", "amount": "10"}], "Choose a payment mode"),
        ([{"mode": "UPI", "amount": "0"}], "greater than 0"),
    ]
    for payments, message in bad:
        r = await collect(client, h, s["id"], payments)
        assert r.status_code == 422 and message in r.json()["message"], (payments, r.text)
    assert (await detail(client, h, s["id"]))["amount_due"] == "1203.16"
    # Idempotency: the same key + body replays; another body with it is refused.
    key = _key()
    r1 = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "3.16"}], key=key)
    r2 = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "3.16"}], key=key)
    assert (r1.status_code, r2.status_code, r2.headers.get("Idempotent-Replayed")) == (200, 200, "true")
    assert r2.json()["amount_due"] == "1200.00"
    r3 = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "5"}], key=key)
    assert r3.status_code == 409 and r3.json()["code"] == "idempotency_conflict"
    # Dealer bills are settled through Dealer Transactions; cancelled bills take nothing.
    d = (await weight_pieces(client, h, c))[0]
    dealer_bill = await saved(client, h, bill(c["dealer"], [d], party="dealer"))
    r = await collect(client, h, dealer_bill["id"], [{"mode": "Cash", "amount": "1"}])
    assert r.status_code == 409 and "Dealer Transactions" in r.json()["message"]
    r = await cancel(client, h, s["id"], settlement="refund", refunds=[{"mode": "Cash", "amount": "3.16"}])
    assert r.status_code == 200, r.text
    r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "1"}])
    assert r.status_code == 409 and "cancelled" in r.json()["message"]


async def test_collection_with_delivery_is_one_transaction(client, admin_token):
    h = _h(admin_token)
    s, (a, b), cust, _ = await unpaid_bill(client, h, n=2)
    assert s["delivery_status"] == "not_delivered"
    # An invalid item refuses everything: no money, no delivery.
    r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "100"}], deliver_product_ids=[a, 999999])
    assert r.status_code == 422, r.text
    after = await detail(client, h, s["id"])
    assert (after["amount_paid"], after["delivery_status"]) == ("0.00", "not_delivered")
    assert await ledger_entries(s["id"]) == [("sale_due", D("-2406.32"))]
    # Partial payment and partial delivery together (delivery never needs full payment).
    r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "100"}], deliver_product_ids=[a])
    assert r.status_code == 200, r.text
    b2 = r.json()
    assert (b2["payment_status"], b2["delivery_status"]) == ("partly_paid", "partly_delivered")
    assert [i["delivered"] for i in b2["items"]] == [True, False]
    ev = [e for e in b2["events"] if e["kind"] == "collection"][0]
    assert [d["tag"] for d in ev["details"]["delivered"]] == [b2["items"][0]["tag_number"]]


async def test_concurrent_collections_never_over_collect(client, admin_token):
    h = _h(admin_token)
    s, ids, cust, _ = await unpaid_bill(client, h)
    r1, r2 = await asyncio.gather(collect(client, h, s["id"], [{"mode": "Cash", "amount": "1000"}]),
                                  collect(client, h, s["id"], [{"mode": "UPI", "amount": "1000"}]))
    codes = sorted([r1.status_code, r2.status_code])
    assert codes[0] == 200 and codes[1] in (409, 422, 503), (r1.text, r2.text)
    after = await detail(client, h, s["id"])
    assert (after["amount_paid"], after["amount_due"]) == ("1000.00", "203.16")
    assert await ledger_entries(s["id"]) == [("sale_due", D("-1203.16")), ("collection", D("1000.00"))]


async def test_cancel_after_collection_refunds_every_rupee(client, admin_token):
    h = _h(admin_token)
    s, ids, cust, _ = await unpaid_bill(client, h, payments=[{"mode": "Cash", "amount": "200"}])
    await collect(client, h, s["id"], [{"mode": "UPI", "amount": "500"}])
    pre = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert pre["money_paid"] == "700.00"
    assert sorted((m["mode"], m["amount"]) for m in pre["paid_by_mode"]) == [("Cash", "200.00"), ("UPI", "500.00")]
    r = await cancel(client, h, s["id"], settlement="refund",
                     refunds=[{"mode": "Cash", "amount": "200"}, {"mode": "UPI", "amount": "500"}])
    assert r.status_code == 200, r.text
    assert await balance(client, h, cust) == D("0.00")
    assert (await _stored(ids[0])).status == "in_stock"


async def test_bill_edit_after_a_collection_keeps_the_ledger_reconciled(client, admin_token):
    h = _h(admin_token)
    s, (a, b), cust, _ = await unpaid_bill(client, h, n=2, payments=[{"mode": "Cash", "amount": "200"}])
    await collect(client, h, s["id"], [{"mode": "UPI", "amount": "300"}])
    s = await detail(client, h, s["id"])
    assert (s["amount_paid"], s["amount_due"]) == ("500.00", "1906.32")
    # Take one piece off: Bill Total 1,203.16, still 703.16 due.
    r = await edit(client, h, s, remove_product_ids=[b])
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["bill_total"], e["amount_paid"], e["amount_due"]) == ("1203.16", "500.00", "703.16")
    assert await balance(client, h, cust) == D("-703.16")
    # Then a 50 % discount: Bill Total 601.58, the 500 paid stays, 101.58 due ...
    r = await edit(client, h, e, discount_mode="percent", discount_pct="50")
    e = r.json()
    assert (e["bill_total"], e["amount_due"]) == ("601.58", "101.58")
    assert await balance(client, h, cust) == D("-101.58")
    # ... and a Final Amount below what was paid: the extra comes back as credit.
    r = await edit(client, h, e, discount_mode="final", discount_pct=None, final_amount="400", settlement="credit")
    assert r.status_code == 200, r.text
    assert (r.json()["amount_due"], await balance(client, h, cust)) == ("0.00", D("100.00"))


# ------------------------------------------------------------------ delivery and Sold Items
async def test_delivery_individual_and_across_bills(client, admin_token):
    h = _h(admin_token)
    s1, (a, b), cust, c = await unpaid_bill(client, h, n=2)
    s2, (x,), _, _ = await unpaid_bill(client, h)
    lines1 = {i["product_id"]: i["id"] for i in s1["items"]}
    bal = await balance(client, h, cust)
    r = await deliver(client, h, [lines1[a], s2["items"][0]["id"]])
    assert r.status_code == 200, r.text
    assert sorted(r.json()["sale_ids"]) == sorted([s1["id"], s2["id"]])
    d1, d2 = await detail(client, h, s1["id"]), await detail(client, h, s2["id"])
    assert (d1["delivery_status"], d2["delivery_status"]) == ("partly_delivered", "delivered")
    assert d1["payment_status"] == "unpaid" and await balance(client, h, cust) == bal       # nothing financial moved
    ev = [e for e in d1["events"] if e["kind"] == "delivery"][0]
    assert ev["details"]["items"][0]["previous"] == "not_delivered" and ev["actor_name"]
    # Already delivered: refused, nothing changes.
    r = await deliver(client, h, [lines1[a], lines1[b]])
    assert r.status_code == 409 and "already delivered" in r.json()["message"]
    assert (await detail(client, h, s1["id"]))["delivery_status"] == "partly_delivered"
    # An item removed by a bill edit, or on a cancelled bill, cannot be delivered.
    r = await edit(client, h, d1, remove_product_ids=[b])
    assert r.status_code == 200, r.text
    r = await deliver(client, h, [lines1[b]])
    assert r.status_code == 409 and "removed" in r.json()["message"]
    s3, (y,), _, _ = await unpaid_bill(client, h)
    await cancel(client, h, s3["id"])
    r = await deliver(client, h, [s3["items"][0]["id"]])
    assert r.status_code == 409 and "cancelled" in r.json()["message"]


async def test_sold_items_show_active_pieces_only_and_follow_a_resale(client, admin_token):
    h = _h(admin_token)
    s, (a, b), cust, c = await unpaid_bill(client, h, n=2)
    url = f"/api/sales/items?customer_id={cust}"
    body = (await client.get(url, headers=h)).json()
    assert body["total"] == 2 and body["summary"]["count"] == 2
    row = body["items"][0]
    assert (row["bill_no"], row["sale_value"], row["net_wt"], row["payment_status"], row["delivered"]) == (
        s["bill_no"], "1168.12", "6.000", "unpaid", False)
    assert (body["summary"]["sale_value"], body["summary"]["pending_delivery"]) == ("2336.24", 2)
    assert body["cost_visible"] is True and row["purchase_value"] == "1135.32" and row["markup"] == "32.80"
    # A removed piece leaves the list; sold again to someone else it shows once, on the new bill.
    await edit(client, h, s, remove_product_ids=[b])
    assert (await client.get(url, headers=h)).json()["total"] == 1
    other = await customer(client, h)
    s2 = await saved(client, h, bill(other, [b]))
    rows = (await client.get(f"/api/sales/items?tag_number={s2['items'][0]['tag_number']}", headers=h)).json()
    assert [(r["bill_no"], r["customer_id"]) for r in rows["items"]] == [(s2["bill_no"], other)]
    # Filters and paging.
    assert (await client.get(f"{url}&delivery=delivered", headers=h)).json()["total"] == 0
    assert (await client.get(f"{url}&payment_status=paid", headers=h)).json()["total"] == 0
    assert (await client.get(f"{url}&bill_no={s['bill_no']}&page_size=1", headers=h)).json()["total"] == 1
    # A cancelled bill's pieces leave the list.
    await cancel(client, h, s["id"])
    assert (await client.get(url, headers=h)).json()["total"] == 0
    # Cost is only for sale:view_cost.
    clerk = await _user(client, h, ["sale:read"])
    rows = (await client.get(f"/api/sales/items?customer_id={other}", headers=clerk)).json()
    assert rows["cost_visible"] is False and rows["summary"]["markup"] is None
    assert all(r["purchase_value"] is None and r["markup"] is None for r in rows["items"])


async def test_stage4_permissions(client, admin_token):
    h = _h(admin_token)
    s, (a,), cust, _ = await unpaid_bill(client, h)
    reader = await _user(client, h, ["sale:read"])
    assert (await collect(client, reader, s["id"], [{"mode": "Cash", "amount": "1"}])).status_code == 403
    assert (await deliver(client, reader, [s["items"][0]["id"]])).status_code == 403
    assert (await client.get("/api/sales/items", headers=reader)).status_code == 200
    collector = await _user(client, h, ["sale:read", "sale:collect"])
    assert (await collect(client, collector, s["id"], [{"mode": "Cash", "amount": "1"}])).status_code == 200
    assert (await deliver(client, collector, [s["items"][0]["id"]])).status_code == 200
    nobody = await _user(client, h, ["customer:read"])
    assert (await client.get("/api/sales/items", headers=nobody)).status_code == 403


# ------------------------------------------------------------------ Pending Payments
async def test_pending_payments_list(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Pending Person")
    a, b, d, e = await weight_pieces(client, h, c, 4)
    due_bill = await saved(client, h, bill(cust, [a]))
    paid_bill = await saved(client, h, bill(cust, [b], payments=[{"mode": "UPI", "amount": "1203.16"}]))
    cancelled = await saved(client, h, bill(cust, [d]))
    assert (await cancel(client, h, cancelled["id"], items_returned=True)).status_code == 200
    await saved(client, h, bill(c["dealer"], [e], party="dealer"))
    body = (await client.get(f"/api/sales?pending=true&party_name=Pending Person", headers=h)).json()
    assert [r["bill_no"] for r in body["items"]] == [due_bill["bill_no"]]
    assert paid_bill["payment_status"] == "paid"
    assert (body["summary"]["count"], body["summary"]["amount_due"], body["summary"]["overdue_count"]) == (
        1, "1203.16", 0)
    # Overdue: a Due Date before today.
    from app.modules.sales.models import Sale
    from sqlalchemy import update
    await _db(lambda s: s.execute(update(Sale).where(Sale.id == due_bill["id"])
                                  .values(due_date=TODAY - dt.timedelta(days=1))))
    body = (await client.get(f"/api/sales?pending=true&overdue=true&customer_id={cust}", headers=h)).json()
    assert body["total"] == 1 and body["summary"]["overdue_amount"] == "1203.16"
    r = await client.get(f"/api/sales?pending=true&due_from={TODAY}&due_to={TODAY - dt.timedelta(days=2)}", headers=h)
    assert r.status_code == 422


# ------------------------------------------------------------------ Dashboard
async def summary(client, h, date_from=TODAY, date_to=TODAY):
    r = await client.get(f"/api/dashboard/summary?date_from={date_from}&date_to={date_to}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def delta(after: dict, before: dict, *keys):
    return tuple(D(str(after[k])) - D(str(before[k])) for k in keys)


async def test_dashboard_sales_and_exchange(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = await summary(client, h)
    s0, x0 = before["sales"], before["exchange"]
    a, b, d, e = await weight_pieces(client, h, c, 4)
    cust = await customer(client, h)
    # Bill 1: two pieces, exchange 1,406.00, Cash 500 paid, one piece delivered.
    one = await saved(client, h, bill(cust, [a, b], exchange=[exchange_row()],
                                      lines=[{"product_id": a, "delivered": True}, {"product_id": b, "delivered": False}],
                                      payments=[{"mode": "Cash", "amount": "500"}]))
    assert (one["bill_total"], one["net_payable"], one["amount_due"]) == ("2406.32", "1000.32", "500.32")
    # Bill 2: exchange worth more than the bill, excess kept as credit.
    two = await saved(client, h, bill(cust, [d], exchange=[exchange_row(gross_wt="20")]))
    # Bill 3: cancelled with a refund: out of the bill figures; its money in and out both count.
    three = await saved(client, h, bill(cust, [e], payments=[{"mode": "UPI", "amount": "100"}]))
    r = await cancel(client, h, three["id"], settlement="refund", refunds=[{"mode": "UPI", "amount": "100"}],
                     items_returned=True)
    assert r.status_code == 200, r.text
    await collect(client, h, one["id"], [{"mode": "UPI", "amount": "200"}])
    after = await summary(client, h)
    s1, x1 = after["sales"], after["exchange"]
    ex2 = D(two["exchange_value"])
    assert delta(s1, s0, "bills", "items", "pending_delivery") == (2, 3, 1)
    assert delta(s1, s0, "bill_total") == (D("2406.32") + D(two["bill_total"]),)
    assert delta(s1, s0, "exchange_applied") == (D("1406.00") + D(two["bill_total"]),)
    assert delta(s1, s0, "net_payable", "outstanding") == (D("1000.32"), D("300.32"))
    assert delta(s1, s0, "received", "refunded", "net_received") == (D("800.00"), D("100.00"), D("700.00"))
    assert delta(x1, x0, "bills", "entries") == (2, 2)
    assert delta(x1, x0, "gross_wt", "less_wt", "net_wt", "pure_wt") == (D("30"), D("1"), D("29"), D("23.200"))
    assert delta(x1, x0, "value") == (D("1406.00") + ex2,)
    assert delta(x1, x0, "applied", "excess_credited", "excess_paid_out") == (
        D("1406.00") + D(two["bill_total"]), ex2 - D(two["bill_total"]), D("0"))
    # Payments by mode (owner 2026-12-17, item 3): by money date, refunds included; they add up
    # to the Sales received / refunded figures (with the Dealer Transaction part apart).
    def mode(body, name):
        return next(r for r in body["payments_by_mode"]["sales"] if r["mode"] == name)
    for name, got, paid in (("Cash", "500", "0"), ("UPI", "300", "100"), ("Credit Card", "0", "0")):
        assert delta(mode(after, name), mode(before, name), "received", "paid", "net") == (
            D(got), D(paid), D(got) - D(paid)), name
    for body in (before, after):
        total, sales = body["payments_by_mode"]["sales_total"], body["sales"]
        assert D(total["received"]) + D(sales["dealer_txn_received"]) == D(sales["received"])
        assert (total["paid"], total["mode"]) == (sales["refunded"], "Total")
        assert [r["mode"] for r in body["payments_by_mode"]["sales"]][:6] == [
            "Cash", "UPI", "Debit Card", "Credit Card", "Bank Transfer", "Cheque"]


async def test_dashboard_counts_a_collection_on_its_own_date_and_needs_sale_read(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a = (await weight_pieces(client, h, c))[0]
    cust = await customer(client, h)
    old_day = TODAY - dt.timedelta(days=40)
    old = await saved(client, h, bill(cust, [a], bill_date=old_day.isoformat(), silver_rate="185",
                                      due_date=TODAY.isoformat()))
    before = await summary(client, h)
    await collect(client, h, old["id"], [{"mode": "Cash", "amount": "203.16"}])
    after = await summary(client, h)
    # Received today, though the bill is not a bill of today.
    assert delta(after["sales"], before["sales"], "received", "bills", "outstanding") == (D("203.16"), 0, 0)
    past = await summary(client, h, old_day, old_day)
    assert past["sales"]["bills"] >= 1 and D(past["sales"]["outstanding"]) >= D("1000.00")
    # A period with no sales shows zeros.
    empty_day = dt.date(2020, 1, 1)
    z = await summary(client, h, empty_day, empty_day)
    assert (z["sales"]["bills"], z["sales"]["bill_total"], z["exchange"]["entries"], z["sales"]["by_product"]) == (
        0, "0.00", 0, [])
    clerk = await _user(client, h, ["inventory:read"])
    body = await summary(client, clerk)
    assert body["sales"] is None and body["exchange"] is None
    assert body["payments_by_mode"] is None
