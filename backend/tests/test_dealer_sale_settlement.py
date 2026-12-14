"""Dealer sale settlement (Stage 5, ERP-DEV-042; owner approval 2026-12-12).

A Receive Dealer Transaction settles the amount due on the dealer's active sale bills with
money and/or metal (existing conversion rule), partly or fully, never more than is due.
``sales.dealer_settled`` is the maintained total of the bill's ACTIVE allocations; the
amount due and payment status follow it through create, edit and cancel of the
transaction. A bill edit below what is settled and a bill cancellation while settled are
refused. Dashboard "Payments received" counts only the money part, by transaction date.

A one-piece dealer bill is 1,203.16 (Sale Value 1,168.12 + CGST / SGST 17.52 each); with
203.16 paid at the counter, 1,000.00 is due.
"""
import asyncio
import datetime as dt
from app.common.dates import business_today
from decimal import Decimal

import pytest
from sqlalchemy import select, text

from app.core.database import engine
from tests.test_dealer_ledger import _balance, _dealer
from tests.test_dealer_transactions import URL, _key, _outstanding, _reconciles, _txn_entries, cash, metal, opening
from tests.test_purchase_lifecycle import _employee_token
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _db, bill, cancel, customer, saved, weight_pieces
from tests.test_sales_edit import edit, preview
from tests.test_sales_stage4 import collect, detail, summary

pytestmark = pytest.mark.asyncio
D = Decimal
TODAY = business_today()
RATE = "100"          # conversion rate used where metal settles value


def sale(sale_id, **amounts):
    return {"target": "sale", "sale_id": sale_id, **{k: str(v) for k, v in amounts.items()}}


async def dealer_bill(client, h, dealer, n=1, paid="203.16", **kw):
    """A dealer bill of ``n`` design pieces. The pieces are bought from a separate supplier so
    that only the bill touches the buyer's dealer ledger."""
    c = {**await _ctx(client, h), "dealer": await _dealer(client, h)}
    ids = await weight_pieces(client, h, c, n)
    pays = [{"mode": "Cash", "amount": paid}] if paid else []
    return await saved(client, h, bill(dealer, ids, party="dealer", payments=pays, **kw))


async def receive(client, h, dealer, allocations, payments=(), metals=(), *, rate=None, key=None):
    body = {"dealer_id": dealer, "direction": "receive", "allocations": allocations, "payments": list(payments),
            "metals": list(metals)}
    if rate is not None:
        body["conversion_rate"] = str(rate)
    return await client.post(URL, headers={**h, "Idempotency-Key": key or _key()}, json=body)


async def received(client, h, dealer, allocations, payments=(), metals=(), **kw):
    r = await receive(client, h, dealer, allocations, payments, metals, **kw)
    assert r.status_code == 201, r.text
    return r.json()


async def amend(client, h, txn, allocations, payments=(), metals=(), rate=None):
    body = {"version": txn["version"], "reason": "Corrected the receipt", "allocations": allocations,
            "payments": list(payments), "metals": list(metals)}
    if rate is not None:
        body["conversion_rate"] = str(rate)
    return await client.put(f"{URL}/{txn['id']}", headers=h, json=body)


async def cancel_txn(client, h, txn):
    return await client.post(f"{URL}/{txn['id']}/cancel", headers=h,
                             json={"version": txn["version"], "reason": "Cheque bounced"})


def money_of(b) -> tuple:
    return b["amount_due"], b["dealer_settled"], b["payment_status"]


async def reconciled(sale_id) -> bool:
    """sales.dealer_settled = the total of the bill's active allocations, and the amount due
    = Net Payable - money paid - credit - dealer_settled; the bill's open dealer ledger
    effect (its own entries + its settlement entries) is -(amount due)."""
    from app.modules.dealer_transactions.sale_bills import settled_by_allocations
    from app.modules.sales.models import Sale

    async def check(s):
        b = (await s.execute(select(Sale).where(Sale.id == sale_id))).unique().scalar_one()
        settled = (await settled_by_allocations(s, [sale_id]))[sale_id]
        return b, settled
    b, settled = await _db(check)
    async with engine.connect() as conn:
        own = (await conn.execute(text(
            "SELECT COALESCE(SUM(value), 0) FROM dealer_ledger_entries WHERE source_type='sale' AND source_id=:i"),
            {"i": sale_id})).scalar_one()
        dt_part = (await conn.execute(text(
            "SELECT COALESCE(SUM(e.value), 0) FROM dealer_ledger_entries e "
            "JOIN dealer_transaction_allocations a ON a.ledger_entry_id = e.id WHERE a.sale_id=:i"),
            {"i": sale_id})).scalar_one()
        rev = (await conn.execute(text(
            "SELECT COALESCE(SUM(r.value), 0) FROM dealer_ledger_entries r JOIN dealer_ledger_entries e "
            "ON r.reverses_id = e.id JOIN dealer_transaction_allocations a ON a.ledger_entry_id = e.id "
            "WHERE a.sale_id=:i"), {"i": sale_id})).scalar_one()
    due = D(b.net_payable) - D(b.amount_paid) - D(b.credit_used) - D(b.dealer_settled)
    ledger_effect = (D(str(own)) + D(str(dt_part)) + D(str(rev))).quantize(D("0.01"))
    if b.status == "cancelled":
        # A cancelled bill keeps its saved figures and has no active settlement; its settlement
        # entries are all reversed and of its own entries only the money kept as credit stays
        # open (Stage 3 cancel: kept as credit, or refunded and nothing open).
        kept = D(b.amount_paid) if b.cancel_settlement == "credit" else D("0")
        return (D(b.dealer_settled) == settled == 0
                and (D(str(dt_part)) + D(str(rev))).quantize(D("0.01")) == 0
                and D(str(own)).quantize(D("0.01")) == kept)
    return (D(b.dealer_settled) == settled and D(b.amount_due) == due.quantize(D("0.01"))
            and ledger_effect == -D(b.amount_due))


# ------------------------------------------------------------------ selection and settlement
async def test_receive_lists_the_bill_and_settles_it_partly_then_fully(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer)
    o = await _outstanding(client, h, dealer)
    row = next(r for r in o["rows"] if r["target"] == "sale")
    assert (row["sale_id"], row["ref"], row["date"], row["due_date"], row["net_payable"], row["paid"]) == (
        s["id"], s["bill_no"], s["bill_date"], s["due_date"], "1203.16", "203.16")
    assert tuple(D(row[k]) for k in ("original_value", "settled_value", "remaining_value", "remaining_metal")) == (
        D("-1000.00"), 0, D("-1000.00"), 0)
    assert _reconciles(o) and await _balance(client, h, dealer) == ("-1000.00", "0.000")

    t1 = await received(client, h, dealer, [sale(s["id"], value_by_money=400)], [cash(400, "UPI", "UTR1")])
    b = await detail(client, h, s["id"])
    assert money_of(b) == ("600.00", "400.00", "partly_paid") and b["amount_paid"] == "203.16"
    assert [(x["txn_no"], x["value_by_money"]) for x in b["dealer_settlements"]] == [(t1["txn_no"], "400.00")]
    assert t1["current"]["allocations"][0]["ref"] == s["bill_no"]
    assert [e[:3] for e in await _txn_entries(t1["id"])] == [("dt_post", "400.00", "0.000")]
    assert await _balance(client, h, dealer) == ("-600.00", "0.000")
    o = await _outstanding(client, h, dealer)
    row = next(r for r in o["rows"] if r["target"] == "sale")
    assert (D(row["settled_value"]), D(row["remaining_value"])) == (D("400.00"), D("-600.00")) and _reconciles(o)
    assert await reconciled(s["id"])

    await received(client, h, dealer, [sale(s["id"], value_by_money=600)], [cash(600)])
    b = await detail(client, h, s["id"])
    assert money_of(b) == ("0.00", "1000.00", "paid") and b["due_date"] == s["due_date"]
    o = await _outstanding(client, h, dealer)
    assert not [r for r in o["rows"] if r["target"] == "sale"] and _reconciles(o)
    assert await _balance(client, h, dealer) == ("0.00", "0.000") and await reconciled(s["id"])


async def test_metal_and_mixed_settlement_across_several_targets(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, debit_value="80")
    before = (await summary(client, h))["sales"]
    s1 = await dealer_bill(client, h, dealer)                       # 203.16 paid at the counter
    s2 = await dealer_bill(client, h, dealer, paid=None)            # 1,203.16 due
    # One Receive: bill 1 by money 300 + metal for 200 (2.000 g at 100), bill 2 by metal for 100
    # (1.000 g), the opening Debit by money 50. Money 350, pure metal 3.000 g.
    t = await received(client, h, dealer, [sale(s1["id"], value_by_money=300, value_by_metal=200),
                                           sale(s2["id"], value_by_metal=100), opening(value_by_money=50)],
                       [cash(350)], [metal("3.003", "99.9")], rate=RATE)
    assert (t["money_total"], t["metal_total"], t["value_settled"]) == ("350.00", "3.000", "650.00")
    assert money_of(await detail(client, h, s1["id"])) == ("500.00", "500.00", "partly_paid")
    assert money_of(await detail(client, h, s2["id"])) == ("1103.16", "100.00", "partly_paid")
    o = await _outstanding(client, h, dealer)
    assert _reconciles(o) and await reconciled(s1["id"]) and await reconciled(s2["id"])
    assert await _balance(client, h, dealer) == ("-1633.16", "0.000")       # -80 -1000 -1203.16 + 650
    # Dashboard: only the money that settled sale bills (300), not the metal, not the opening.
    after = (await summary(client, h))["sales"]
    assert D(after["dealer_txn_received"]) - D(before["dealer_txn_received"]) == D("300.00")
    # Money received = the counter payment in full, GST included (203.16 of a bill whose
    # taxable value is 1,168.12 + 35.04 GST) + the 300 Dealer Transaction money.
    assert D(after["received"]) - D(before["received"]) == D("503.16")
    assert D(after["net_received"]) - D(before["net_received"]) == D("503.16")


async def test_refusals_and_atomic_rollback(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, debit_value="50")
    other = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer)
    theirs = await dealer_bill(client, h, other)
    pieces = await weight_pieces(client, h, {**await _ctx(client, h), "dealer": await _dealer(client, h)})
    cust_bill = await saved(client, h, bill(await customer(client, h), pieces,
                                            payments=[{"mode": "Cash", "amount": "3.16"}]))

    async def refused(allocs, pays=(), metals=(), direction="receive", **kw):
        body = {"dealer_id": dealer, "direction": direction, "allocations": allocs, "payments": list(pays),
                "metals": list(metals), **kw}
        r = await client.post(URL, headers={**h, "Idempotency-Key": _key()}, json=body)
        assert r.status_code == 422, r.text
        return r.json()["message"]

    assert "not a sale to" in await refused([sale(theirs["id"], value_by_money=10)], [cash(10)])
    assert "not a sale to" in await refused([sale(cust_bill["id"], value_by_money=10)], [cash(10)])
    assert "was not found" in await refused([sale(999999, value_by_money=10)], [cash(10)])
    assert "Choose the sale bill" in await refused([{"target": "sale", "value_by_money": "10"}], [cash(10)])
    assert "settle it with a Receive" in await refused([sale(s["id"], value_by_money=10)], [cash(10)],
                                                       direction="pay")
    assert "no metal outstanding" in await refused([sale(s["id"], metal_by_metal="1")], metals=[metal("1", "100")])
    assert "Advances are not allowed" in await refused([sale(s["id"], value_by_money="1000.01")], [cash("1000.01")])
    assert "must equal" in await refused([sale(s["id"], value_by_money=100)], [cash(90)])
    # Atomic: a valid bill allocation with an invalid opening one saves nothing at all.
    entries_before = await _count_entries(dealer)
    assert "Advances" in await refused([sale(s["id"], value_by_money=100), opening(value_by_money=60)], [cash(160)])
    assert money_of(await detail(client, h, s["id"])) == ("1000.00", "0.00", "partly_paid")
    assert await _count_entries(dealer) == entries_before
    # A cancelled bill has nothing to settle; collection on a dealer bill stays refused.
    r = await cancel(client, h, theirs["id"], settlement="credit", items_returned=True)
    assert r.status_code == 200, r.text
    msg = (await client.post(URL, headers={**h, "Idempotency-Key": _key()}, json={
        "dealer_id": other, "direction": "receive", "allocations": [sale(theirs["id"], value_by_money=10)],
        "payments": [cash(10)]})).json()["message"]
    assert "is cancelled" in msg
    assert await reconciled(theirs["id"]) and await _postings(theirs["id"]) == (0, 0, 0)
    r = await collect(client, h, s["id"], [{"mode": "Cash", "amount": "10"}])
    assert r.status_code == 409 and "Dealer Transactions" in r.json()["message"]


async def _count_entries(dealer):
    async with engine.connect() as conn:
        return (await conn.execute(text("SELECT COUNT(*) FROM dealer_ledger_entries WHERE dealer_id=:d"),
                                   {"d": dealer})).scalar_one()


# ------------------------------------------------------------------ amendment and cancellation
async def test_amend_and_cancel_move_and_restore_the_amounts_due(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    a = await dealer_bill(client, h, dealer)
    b = await dealer_bill(client, h, dealer)
    t = await received(client, h, dealer, [sale(a["id"], value_by_money=400)], [cash(400)])
    # Edit: more on bill A, part to bill B.
    r = await amend(client, h, t, [sale(a["id"], value_by_money=700), sale(b["id"], value_by_money=250)], [cash(950)])
    assert r.status_code == 200, r.text
    t = r.json()
    assert money_of(await detail(client, h, a["id"])) == ("300.00", "700.00", "partly_paid")
    assert money_of(await detail(client, h, b["id"])) == ("750.00", "250.00", "partly_paid")
    assert [e[:3] for e in await _txn_entries(t["id"])] == [
        ("dt_post", "400.00", "0.000"), ("dt_amend_rev", "-400.00", "0.000"),
        ("dt_amend", "700.00", "0.000"), ("dt_amend", "250.00", "0.000")]
    assert t["versions"][0]["allocations"][0]["value_by_money"] == "400.00"       # history kept
    # Edit: all of it moved off bill A.
    r = await amend(client, h, t, [sale(b["id"], value_by_money=1000)], [cash(1000)])
    assert r.status_code == 200, r.text
    t = r.json()
    assert money_of(await detail(client, h, a["id"])) == ("1000.00", "0.00", "partly_paid")
    assert money_of(await detail(client, h, b["id"])) == ("0.00", "1000.00", "paid")
    # Cancel: bill B owes everything again.
    r = await cancel_txn(client, h, t)
    assert r.status_code == 200, r.text
    assert money_of(await detail(client, h, b["id"])) == ("1000.00", "0.00", "partly_paid")
    assert (await detail(client, h, b["id"]))["dealer_settlements"] == []
    assert await _balance(client, h, dealer) == ("-2000.00", "0.000")
    for x in (a, b):
        assert await reconciled(x["id"])
    hist = await _db(lambda s: s.execute(text(
        "SELECT action FROM audit_logs WHERE entity_type='sale' AND entity_id=:i ORDER BY id"), {"i": b["id"]}))
    assert [r[0] for r in hist].count("dealer_settlement") == 3


async def test_bill_edit_and_cancel_are_refused_while_settled(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer, n=2)                    # 2,406.32; 2,203.16 due
    assert s["amount_due"] == "2203.16"
    t = await received(client, h, dealer, [sale(s["id"], value_by_money=1500)], [cash(1500)])
    piece = s["items"][1]["product_id"]
    p = await preview(client, h, s, remove_product_ids=[piece])
    assert not p["can_edit"] and any("settled by Dealer Transaction" in m for m in p["blocked"])
    r = await edit(client, h, s, remove_product_ids=[piece], items_returned=True)
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"]
    cp = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert not cp["can_cancel"] and any(t["txn_no"] in m for m in cp["blocked"])
    r = await cancel(client, h, s["id"], settlement="credit", items_returned=True)
    assert r.status_code == 409 and "settled by Dealer Transaction" in r.json()["message"]
    assert money_of(await detail(client, h, s["id"])) == ("703.16", "1500.00", "partly_paid")

    # Settlement lowered to 1,000: the edit may now take a piece off (Net Payable 1,203.16).
    r = await amend(client, h, t, [sale(s["id"], value_by_money=1000)], [cash(1000)])
    assert r.status_code == 200, r.text
    t = r.json()
    r = await edit(client, h, s, remove_product_ids=[piece], items_returned=True)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["net_payable"], e["amount_paid"], e["dealer_settled"], e["amount_due"], e["payment_status"]) == (
        "1203.16", "203.16", "1000.00", "0.00", "paid")
    assert await reconciled(s["id"])
    # Cancelling the settlement brings 1,000 due back; then the bill can be cancelled even
    # though its item was delivered (with the return confirmed).
    r = await cancel_txn(client, h, t)
    assert r.status_code == 200, r.text
    assert money_of(await detail(client, h, s["id"])) == ("1000.00", "0.00", "partly_paid")
    r = await cancel(client, h, s["id"], settlement="refund", refunds=[{"mode": "Cash", "amount": "203.16"}])
    assert r.status_code == 422 and "physically back" in r.json()["message"]
    r = await cancel(client, h, s["id"], settlement="refund", refunds=[{"mode": "Cash", "amount": "203.16"}],
                     items_returned=True)
    assert r.status_code == 200, r.text
    assert await _balance(client, h, dealer) == ("0.00", "0.000")
    assert await reconciled(s["id"])


# ------------------------------------------------------------------ concurrency, idempotency, permissions
async def _postings(sale_id) -> tuple[int, int, int]:
    """(allocations of active transactions, all allocations ever written, open dt_post entries)
    for a bill: proves no duplicate allocation or ledger posting survives a race."""
    async with engine.connect() as conn:
        active = (await conn.execute(text(
            "SELECT COUNT(*) FROM dealer_transaction_allocations a JOIN dealer_transactions t "
            "ON t.id = a.transaction_id AND a.version = t.version AND t.status = 'active' WHERE a.sale_id=:i"),
            {"i": sale_id})).scalar_one()
        written = (await conn.execute(text(
            "SELECT COUNT(*) FROM dealer_transaction_allocations WHERE sale_id=:i"), {"i": sale_id})).scalar_one()
        posted = (await conn.execute(text(
            "SELECT COUNT(*) FROM dealer_ledger_entries e JOIN dealer_transaction_allocations a "
            "ON a.ledger_entry_id = e.id WHERE a.sale_id=:i AND e.operation='dt_post' "
            "AND NOT EXISTS (SELECT 1 FROM dealer_ledger_entries r WHERE r.reverses_id = e.id)"),
            {"i": sale_id})).scalar_one()
    return int(active), int(written), int(posted)


async def test_concurrent_settlements_and_bill_cancel(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer)
    results = await asyncio.gather(*(receive(client, h, dealer, [sale(s["id"], value_by_money=700)], [cash(700)])
                                     for _ in range(2)))
    assert sorted(r.status_code for r in results) == [201, 422]
    assert money_of(await detail(client, h, s["id"])) == ("300.00", "700.00", "partly_paid")
    assert await _postings(s["id"]) == (1, 1, 1)      # the losing request wrote nothing

    s2 = await dealer_bill(client, h, dealer)
    t_res, c_res = await asyncio.gather(
        receive(client, h, dealer, [sale(s2["id"], value_by_money=100)], [cash(100)]),
        cancel(client, h, s2["id"], settlement="credit", items_returned=True))
    assert sorted((t_res.status_code, c_res.status_code)) in ([200, 422], [201, 409])
    b = await detail(client, h, s2["id"])
    if b["status"] == "cancelled":
        assert t_res.status_code == 422 and b["dealer_settlements"] == []
        assert await _postings(s2["id"]) == (0, 0, 0)
    else:
        assert c_res.status_code == 409 and b["dealer_settled"] == "100.00"
        assert await _postings(s2["id"]) == (1, 1, 1)
    assert await reconciled(s["id"]) and await reconciled(s2["id"])


async def test_idempotent_receive_settles_once(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer)
    key = _key()
    one = await receive(client, h, dealer, [sale(s["id"], value_by_money=250)], [cash(250)], key=key)
    two = await receive(client, h, dealer, [sale(s["id"], value_by_money=250)], [cash(250)], key=key)
    assert (one.status_code, two.status_code) == (201, 201) and one.json()["id"] == two.json()["id"]
    assert two.headers.get("Idempotent-Replayed") == "true"
    assert money_of(await detail(client, h, s["id"])) == ("750.00", "250.00", "partly_paid")
    other = await receive(client, h, dealer, [sale(s["id"], value_by_money=260)], [cash(260)], key=key)
    assert other.status_code == 409
    assert await reconciled(s["id"])


async def test_permissions_for_sale_settlement(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer)
    reader = _h(await _employee_token(client, h, ["dealer_transaction:read"]))
    o = await _outstanding(client, reader, dealer)
    assert any(r["target"] == "sale" for r in o["rows"])
    assert (await receive(client, reader, dealer, [sale(s["id"], value_by_money=1)], [cash(1)])).status_code == 403
    adder = _h(await _employee_token(client, h, ["dealer_transaction:create"]))
    assert (await receive(client, adder, dealer, [sale(s["id"], value_by_money=1)], [cash(1)])).status_code == 201
    none = _h(await _employee_token(client, h, []))
    assert (await client.get(f"/api/sales/{s['id']}", headers=none)).status_code == 403


async def test_dashboard_counts_dealer_money_by_transaction_date_and_drops_cancelled(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer)
    before = (await summary(client, h))["sales"]
    t = await received(client, h, dealer, [sale(s["id"], value_by_money=400)], [cash(400)])
    mid = (await summary(client, h))["sales"]
    assert D(mid["dealer_txn_received"]) - D(before["dealer_txn_received"]) == D("400.00")
    assert D(mid["outstanding"]) - D(before["outstanding"]) == D("-400.00")
    r = await amend(client, h, t, [sale(s["id"], value_by_money=150)], [cash(150)])
    assert r.status_code == 200, r.text
    t = r.json()
    mid = (await summary(client, h))["sales"]
    assert D(mid["dealer_txn_received"]) - D(before["dealer_txn_received"]) == D("150.00")
    assert (await cancel_txn(client, h, t)).status_code == 200
    end = (await summary(client, h))["sales"]
    assert D(end["dealer_txn_received"]) == D(before["dealer_txn_received"])
    assert D(end["outstanding"]) == D(before["outstanding"])
