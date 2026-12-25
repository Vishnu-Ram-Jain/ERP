"""Bill edit (owner decision 2026-12-12): remove items, re-set the discount, Due Date, Remark.

Worked example (docs/SALES_MODULE.md): the design bill (6 g piece 1,168.12 + coin 500.00,
2 % discount, exchange 1,406.00, UPI 200 paid) with the coin taken off:
Subtotal 1,168.12, discount 23.36, taxable 1,144.76, CGST / SGST 17.17 each, Bill Total
1,179.10, Net Payable 0, exchange excess 226.90; the 200 paid is refunded or kept as credit.
"""
import datetime as dt
from app.common.dates import business_today
from decimal import Decimal

import pytest

from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import (
    DUE,
    _key,
    _set,
    _stored,
    balance,
    bill,
    cancel,
    customer,
    example,
    exchange_row,
    saved,
    weight_pieces,
)

pytestmark = pytest.mark.asyncio
D = Decimal
REASON = "Customer returned the coin"


async def edit(client, h, sale, key=None, **kw):
    body = {"reason": REASON, "discount_mode": sale["discount_mode"], "discount_pct": sale["discount_pct"],
            "final_amount": sale["final_amount"], "due_date": sale["due_date"], "remark": sale["remark"], **kw}
    return await client.post(f"/api/sales/{sale['id']}/edit", headers={**h, "Idempotency-Key": key or _key()},
                             json=body)


async def preview(client, h, sale, **kw):
    body = {"discount_mode": sale["discount_mode"], "discount_pct": sale["discount_pct"],
            "final_amount": sale["final_amount"], **kw}
    r = await client.post(f"/api/sales/{sale['id']}/edit-preview", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def design_bill(client, h):
    _, w, pc, cust = await example(client, h)
    s = await saved(client, h, bill(cust, [w, pc], discount_mode="percent", discount_pct="2",
                                    exchange=[exchange_row()], payments=[{"mode": "UPI", "amount": "200"}]))
    assert (s["bill_total"], s["net_payable"], s["amount_due"]) == ("1683.80", "277.80", "77.80")
    return s, w, pc, cust


async def test_worked_example_remove_the_coin_and_refund(client, admin_token):
    h = _h(admin_token)
    s, w, pc, cust = await design_bill(client, h)
    p = await preview(client, h, s, remove_product_ids=[pc])
    assert (p["can_edit"], p["subtotal"], p["bill_discount"], p["taxable_value"], p["cgst"], p["sgst"],
            p["bill_total"], p["net_payable"], p["exchange_excess"], p["money_excess"], p["removed"]) == (
        True, "1168.12", "23.36", "1144.76", "17.17", "17.17", "1179.10", "0.00", "226.90", "200.00",
        [p["pieces"][1]["tag_number"]])
    assert p["removed_delivered"] is True
    # The coin was delivered: it must be confirmed back; the 200 must be settled; the new
    # exchange excess must be settled.
    r = await edit(client, h, s, remove_product_ids=[pc])
    errs = r.json()["details"]["field_errors"]
    assert r.status_code == 422 and {"items_returned", "settlement", "excess_settlement"} <= set(errs), errs
    r = await edit(client, h, s, remove_product_ids=[pc], items_returned=True, settlement="refund",
                   refunds=[{"mode": "Cash", "amount": "200"}], excess_settlement="credit")
    assert r.status_code == 422 and "more than was paid in it" in r.json()["message"]
    key = _key()
    r = await edit(client, h, s, key=key, remove_product_ids=[pc], items_returned=True, settlement="refund",
                   refunds=[{"mode": "UPI", "amount": "200"}], excess_settlement="credit")
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["bill_no"] == s["bill_no"]
    assert (e["subtotal"], e["bill_total"], e["net_payable"], e["exchange_excess"], e["amount_paid"],
            e["amount_due"], e["payment_status"], e["due_date"], e["excess_settlement"]) == (
        "1168.12", "1179.10", "0.00", "226.90", "0.00", "0.00", "paid", None, "credit")
    assert [i["is_active"] for i in e["items"]] == [True, False]
    assert [(x["kind"], x["mode"], x["amount"]) for x in e["payments"]] == [
        ("payment", "UPI", "200.00"), ("refund", "UPI", "200.00")]
    ev = e["events"][-1]
    assert (ev["kind"], ev["reason"]) == ("edit", REASON)
    assert ev["details"]["previous"]["bill_total"] == "1683.80" and ev["details"]["new"]["bill_total"] == "1179.10"
    assert [x["product_id"] for x in ev["details"]["removed"]] == [pc]
    # The coin is back in stock; the piece still on the bill stays sold.
    assert (await _stored(pc)).status == "in_stock" and (await _stored(w)).status == "sold"
    # Ledger: the 77.80 due is reversed; the 226.90 excess is the customer's credit.
    assert await balance(client, h, cust) == D("226.90")
    hist = (await client.get(f"/api/sales/customer-balance/{cust}/history", headers=h)).json()
    assert [x["operation"] for x in hist["entries"]] == ["sale_due", "edit_reversal", "exchange_credit"]
    # Invoice: the remaining item only, marked revised.
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert len(inv["lines"]) == 1 and inv["revised_on"] == business_today().isoformat()
    assert inv["bill_total"] == "1179.10"
    rows = (await client.get(f"/api/sales?customer_id={cust}", headers=h)).json()["items"]
    assert rows[0]["items"] == 1
    # The same key returns the result; nothing is done twice.
    again = await edit(client, h, s, key=key, remove_product_ids=[pc], items_returned=True, settlement="refund",
                       refunds=[{"mode": "UPI", "amount": "200"}], excess_settlement="credit")
    assert again.status_code == 200 and again.headers["Idempotent-Replayed"] == "true"
    assert await balance(client, h, cust) == D("226.90")
    # The coin can be sold again.
    assert (await saved(client, h, bill(cust, [pc], payments=[{"mode": "Customer Balance", "amount": "200"}],
                                        )))["credit_used"] == "200.00"


async def test_money_kept_as_credit_and_a_later_cancel(client, admin_token):
    h = _h(admin_token)
    s, w, pc, cust = await design_bill(client, h)
    r = await edit(client, h, s, remove_product_ids=[pc], items_returned=True, settlement="credit",
                   excess_settlement="credit")
    assert r.status_code == 200, r.text
    assert await balance(client, h, cust) == D("426.90")       # 226.90 exchange credit + 200 kept
    # Cancelling the edited bill undoes everything: the 200 is refunded once.
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True, settlement="refund",
                     refunds=[{"mode": "UPI", "amount": "200"}])
    assert r.status_code == 200, r.text
    assert await balance(client, h, cust) == 0
    assert (await _stored(w)).status == "in_stock" and (await _stored(pc)).status == "in_stock"


_BILL_FIGURES = ("lines", "subtotal", "line_discount", "bill_discount", "taxable_value", "cgst", "sgst", "igst",
                 "bill_total", "exchange", "exchange_value", "net_payable", "exchange_excess", "seller", "buyer")


async def _invoice(client, h, sale_id):
    r = await client.get(f"/api/sales/{sale_id}/invoice", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["invoice"]


async def test_cancelled_invoice_leaves_out_items_an_edit_removed(client, admin_token):
    """The cancelled invoice prints the bill as it stood when it was cancelled: its lines and its totals
    agree. The items an earlier edit took off do not come back."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b, x = await weight_pieces(client, h, c, 3)
    s = await saved(client, h, bill(await customer(client, h), [a, b, x]))
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True)
    assert r.status_code == 200, r.text
    live = await _invoice(client, h, s["id"])
    assert len(live["lines"]) == 2
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    inv = await _invoice(client, h, s["id"])
    assert (inv["status"], inv["cancelled_at"] is not None) == ("cancelled", True)
    assert {k: inv[k] for k in _BILL_FIGURES} == {k: live[k] for k in _BILL_FIGURES}
    assert sum(D(i["sale_value"]) for i in inv["lines"]) == D(inv["subtotal"])
    # The bill itself keeps every line for the history.
    detail = (await client.get(f"/api/sales/{s['id']}", headers=h)).json()
    assert len(detail["items"]) == 3


async def test_cancelled_invoice_prints_a_re_added_item_once(client, admin_token):
    """An item taken off and put back has two lines on the bill; only the one on it at the end prints."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    s = await saved(client, h, bill(await customer(client, h), [a, b]))
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True)
    assert r.status_code == 200, r.text
    r = await edit(client, h, r.json(), add_lines=[{"product_id": b}], silver_rate="200")
    assert r.status_code == 200, r.text
    live = await _invoice(client, h, s["id"])
    assert len(live["lines"]) == 2
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    inv = await _invoice(client, h, s["id"])
    assert {k: inv[k] for k in _BILL_FIGURES} == {k: live[k] for k in _BILL_FIGURES}


async def test_cancelled_invoice_of_an_unedited_bill_prints_every_item(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    s = await saved(client, h, bill(await customer(client, h), await weight_pieces(client, h, c, 2)))
    live = await _invoice(client, h, s["id"])
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    inv = await _invoice(client, h, s["id"])
    assert len(inv["lines"]) == 2 and {k: inv[k] for k in _BILL_FIGURES} == {k: live[k] for k in _BILL_FIGURES}


async def test_new_excess_paid_out(client, admin_token):
    h = _h(admin_token)
    s, w, pc, cust = await design_bill(client, h)
    r = await edit(client, h, s, remove_product_ids=[pc], items_returned=True, settlement="credit",
                   excess_settlement="cash", excess_payout_mode="Debit Card")
    assert r.status_code == 422 and "excess_payout_mode" in r.json()["details"]["field_errors"]
    r = await edit(client, h, s, remove_product_ids=[pc], items_returned=True, settlement="credit",
                   excess_settlement="cash", excess_payout_mode="Cash")
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["excess_settlement"], e["excess_payout_mode"]) == ("cash", "Cash")
    assert ("payout", "Cash", "226.90") in [(x["kind"], x["mode"], x["amount"]) for x in e["payments"]]
    assert await balance(client, h, cust) == D("200.00")


async def test_discount_reset_reposts_the_due(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [a, b], discount_mode="percent", discount_pct="2",
                                    payments=[{"mode": "Cash", "amount": "1000"}]))
    # 2 x 1,168.12 = 2,336.24; 2 % -> 46.72; taxable 2,289.52; GST 34.34 x 2 -> 2,358.20; due 1,358.20.
    assert (s["bill_total"], s["amount_due"]) == ("2358.20", "1358.20")
    r = await edit(client, h, s, discount_pct="5", due_date=None)
    assert r.status_code == 422 and "due_date" in r.json()["details"]["field_errors"]
    r = await edit(client, h, s, discount_pct="5")
    assert r.status_code == 200, r.text
    e = r.json()
    # 5 % -> 116.81; taxable 2,219.43; GST 33.29 x 2 -> 2,286.01; due 1,286.01.
    assert (e["bill_discount"], e["bill_total"], e["amount_due"], e["payment_status"]) == (
        "116.81", "2286.01", "1286.01", "partly_paid")
    assert await balance(client, h, cust) == D("-1286.01")
    # Only the Remark: nothing in the ledger moves.
    before = (await client.get(f"/api/sales/customer-balance/{cust}/history", headers=h)).json()["entries"]
    r = await edit(client, h, e, remark="Call before delivery")
    assert r.status_code == 200 and r.json()["remark"] == "Call before delivery"
    after = (await client.get(f"/api/sales/customer-balance/{cust}/history", headers=h)).json()["entries"]
    assert len(after) == len(before)
    r = await edit(client, h, r.json())
    assert r.status_code == 422 and "No changes" in r.json()["message"]


async def test_final_amount_is_entered_again(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    s = await saved(client, h, bill(cust, [w, pc], discount_mode="final", final_amount="1650"))
    p = await preview(client, h, s, remove_product_ids=[pc])
    assert p["can_edit"] is False and "more than the bill total" in p["error"]
    assert p["max_final_amount"] == "0"
    r = await edit(client, h, s, remove_product_ids=[pc], items_returned=True)
    assert r.status_code == 422 and "more than the bill total" in r.json()["message"]
    r = await edit(client, h, s, remove_product_ids=[pc], items_returned=True, final_amount="1150")
    assert r.status_code == 200, r.text
    assert (r.json()["bill_total"], r.json()["amount_due"]) == ("1150.00", "1150.00")
    assert await balance(client, h, cust) == D("-1150.00")


async def test_refusals(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [a, b], discount_mode="line",
                                    lines=[{"product_id": a, "discount_type": "pct", "discount_value": "5"},
                                           {"product_id": b, "discount_type": "amount", "discount_value": "0"}]))
    r = await edit(client, h, s, remove_product_ids=[a, b], items_returned=True)
    assert r.status_code == 422 and "at least one item" in r.json()["message"]
    r = await edit(client, h, s, discount_mode="percent", discount_pct="2")
    assert r.status_code == 422 and "line discounts" in r.json()["message"]
    r = await edit(client, h, s, reason="no")
    assert r.status_code == 422
    # The line discount stays with its line: taking off b leaves a at 1,168.12 - 58.41.
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True)
    assert r.status_code == 200, r.text
    assert (r.json()["line_discount"], r.json()["taxable_value"]) == ("58.41", "1109.71")
    # A cancelled bill cannot be edited.
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    r = await edit(client, h, s, remark="late")
    assert r.status_code == 409 and "cancelled" in r.json()["message"]
    # Permission: sale:edit.
    clerk = await _user(client, h, ["sale:read", "sale:create", "sale:cancel"])
    r = await edit(client, clerk, s, remark="x")
    assert r.status_code == 403


async def test_excess_paid_out_cannot_shrink_and_spent_credit_blocks(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b, x = await weight_pieces(client, h, c, 3)
    await _set(a, sale_price=D("1000"))
    await _set(b, sale_price=D("1000"))
    cust = await customer(client, h)
    # 10 % discount: taxable 900, GST 13.50 x 2 -> 927.00; exchange 1,406 -> excess 479.00.
    cash = await saved(client, h, bill(cust, [a], discount_mode="percent", discount_pct="10",
                                       exchange=[exchange_row()], excess_settlement="cash", excess_payout_mode="UPI"))
    assert cash["exchange_excess"] == "479.00"
    r = await edit(client, h, cash, discount_mode="none", discount_pct=None)
    assert r.status_code == 422 and "An excess paid out cannot be reduced" in r.json()["message"]
    credit = await saved(client, h, bill(cust, [b], discount_mode="percent", discount_pct="10",
                                         exchange=[exchange_row()]))
    assert await balance(client, h, cust) == D("479.00")
    await saved(client, h, bill(cust, [x], payments=[{"mode": "Customer Balance", "amount": "400"}]))
    r = await edit(client, h, credit, discount_mode="none", discount_pct=None)
    assert r.status_code == 409 and "already been spent" in r.json()["message"], r.text


async def test_dealer_bill_edit(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)

    async def dealer_balance():
        o = (await client.get(f"/api/dealer-transactions/outstanding?dealer_id={c['dealer']}", headers=h)).json()
        return D(o["balance_value"])
    before = await dealer_balance()
    s = await saved(client, h, bill(c["dealer"], [a, b], party="dealer"))
    assert await dealer_balance() == before - D("2406.32")
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True)
    assert r.status_code == 200, r.text
    assert await dealer_balance() == before - D("1203.16")
    assert (await _stored(b)).status == "in_stock"
