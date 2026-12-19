"""Credit a dealer sale bill leaves the dealer (owner approval 2026-12-19).

Money paid on a dealer bill that is then cancelled and kept as credit, or an exchange worth
more than the bill kept as credit, is in the dealer ledger as a Credit (+, the shop owes the
dealer). It is an open item of Dealer Transactions (target ``sale_credit``) that only a Pay
settles, with money or metal, never beyond the credit. While a Pay settles it, the bill
cannot be cancelled and its amounts cannot be edited. Open items always add up to the
ledger balance.

A one-piece dealer bill is 1,203.16; with 203.16 paid, cancelling it with the money kept as
credit leaves the dealer 203.16 Cr.
"""
from decimal import Decimal

import pytest

from tests.test_dealer_ledger import _balance, _dealer
from tests.test_dealer_sale_settlement import amend, cancel_txn, dealer_bill, receive
from tests.test_dealer_transactions import URL, _key, _outstanding, _reconciles, cash, metal
from tests.test_purchase_transaction_type import _h
from tests.test_sales import cancel, exchange_row
from tests.test_sales_edit import edit

pytestmark = pytest.mark.asyncio
D = Decimal


def credit(sale_id, **amounts):
    return {"target": "sale_credit", "sale_id": sale_id, **{k: str(v) for k, v in amounts.items()}}


async def pay(client, h, dealer, allocations, payments=(), metals=(), *, rate=None):
    body = {"dealer_id": dealer, "direction": "pay", "allocations": allocations, "payments": list(payments),
            "metals": list(metals)}
    if rate is not None:
        body["conversion_rate"] = str(rate)
    return await client.post(URL, headers={**h, "Idempotency-Key": _key()}, json=body)


def credit_rows(o):
    return [(r["target"], r["ref"], r["original_value"], r["settled_value"], r["remaining_value"])
            for r in o["rows"] if r["target"] == "sale_credit"]


async def cancelled_with_credit(client, h, dealer):
    s = await dealer_bill(client, h, dealer)                       # 1,203.16; 203.16 paid
    r = await cancel(client, h, s["id"], settlement="credit", items_returned=True)
    assert r.status_code == 200, r.text
    return s


async def unexplained(client, h, dealer):
    r = await client.get("/api/reports/dealer-outstanding", headers=h, params={"dealer_id": dealer})
    assert r.status_code == 200, r.text
    row = r.json()["rows"][0]
    return row["unexplained_value"], row["unexplained_metal"]


async def test_cancelled_bill_credit_is_an_open_item_paid_out_with_money_and_metal(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await cancelled_with_credit(client, h, dealer)
    ref = f"Credit from bill {s['bill_no']}"
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [("sale_credit", ref, "203.16", "0.00", "203.16")]
    assert o["balance_value"] == "203.16" and _reconciles(o)
    assert await unexplained(client, h, dealer) == ("0.00", "0.000")

    # Refusals: a Receive, more than the credit, another dealer's bill, a bill without credit.
    r = await receive(client, h, dealer, [credit(s["id"], value_by_money=100)], [cash(100)])
    assert r.status_code == 422 and "settle it with a Pay" in r.text
    r = await pay(client, h, dealer, [credit(s["id"], value_by_money=300)], [cash(300)])
    assert r.status_code == 422 and "more than the" in r.text
    other = await _dealer(client, h)
    r = await pay(client, h, other, [credit(s["id"], value_by_money=10)], [cash(10)])
    assert r.status_code == 422 and "not a sale to" in r.text
    plain = await dealer_bill(client, h, dealer)
    r = await pay(client, h, dealer, [credit(plain["id"], value_by_money=10)], [cash(10)])
    assert r.status_code == 422 and "no credit to settle" in r.text
    assert await _balance(client, h, dealer) == ("-796.84", "0.000")      # 203.16 Cr - 1,000.00 due

    # Part in money, the rest in metal (100.00 at 100 a gram = 1.000 g pure).
    r = await pay(client, h, dealer, [credit(s["id"], value_by_money="103.16")], [cash("103.16")])
    assert r.status_code == 201, r.text
    first = r.json()
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [("sale_credit", ref, "203.16", "-103.16", "100.00")] and _reconciles(o)
    r = await pay(client, h, dealer, [credit(s["id"], value_by_metal=100)], metals=[metal("1.001")], rate=100)
    assert r.status_code == 201, r.text
    second = r.json()
    assert second["current"]["allocations"][0]["ref"] == ref
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [] and _reconciles(o)
    assert await _balance(client, h, dealer) == ("-1000.00", "0.000")    # only the bill still due is left
    assert await unexplained(client, h, dealer) == ("0.00", "0.000")

    # Amending and cancelling a payment brings the credit back.
    r = await amend(client, h, first, [credit(s["id"], value_by_money=50)], [cash(50)])
    assert r.status_code == 200, r.text
    first = r.json()
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [("sale_credit", ref, "203.16", "-150.00", "53.16")] and _reconciles(o)
    r = await cancel_txn(client, h, second)
    assert r.status_code == 200, r.text
    r = await cancel_txn(client, h, first)
    assert r.status_code == 200, r.text
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [("sale_credit", ref, "203.16", "0.00", "203.16")] and _reconciles(o)
    assert await _balance(client, h, dealer) == ("-796.84", "0.000")


async def test_exchange_excess_credit_is_settleable_and_guards_the_bill(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    s = await dealer_bill(client, h, dealer, paid=None, exchange=[exchange_row(gross_wt="20")],
                          excess_settlement="credit")
    excess = D(s["exchange_excess"])
    assert excess > 0 and s["amount_due"] == "0.00"
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [("sale_credit", f"Credit from bill {s['bill_no']}", f"{excess:.2f}", "0.00",
                               f"{excess:.2f}")] and _reconciles(o)
    r = await pay(client, h, dealer, [credit(s["id"], value_by_money=100)], [cash(100)])
    assert r.status_code == 201, r.text
    t = r.json()

    # While the credit is being paid out, the bill cannot be cancelled or have its amounts edited.
    cp = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert not cp["can_cancel"] and any(t["txn_no"] in m for m in cp["blocked"])
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True)
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"], r.text
    r = await edit(client, h, s, discount_mode="percent", discount_pct="2")
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"], r.text

    r = await cancel_txn(client, h, t)
    assert r.status_code == 200, r.text
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True)
    assert r.status_code == 200, r.text
    o = await _outstanding(client, h, dealer)
    assert credit_rows(o) == [] and _reconciles(o) and o["balance_value"] == "0.00"
