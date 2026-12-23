"""Savings Scheme: Sale Edit of a scheme-funded bill (owner-approved 2026-12-23, A1 and B1).

The existing Sale Edit returns the bill's scheme use exactly (stored offer / bonus / principal / cost / rounding) and
reapplies it to the edited bill in the same transaction:

* A1: grams are converted at the original bill's rate (the use's stored rate);
* B1: the amount is the original one, limited to what is left to pay and to the balance; never more (a higher bill
  is paid in money or left due); what is no longer used goes back to the disbursement, never as cash or credit;
* the waiver is worked out again under the chit's own terms on the revised lines: kept lines from their stored
  figures (saved prices), added lines from their own pricing.

Figures: Ring 10.000 g, purity 92.5, Sale Wastage 8 %, MC ₹20/gm, at R = ₹150.50, GST 1.5 % + 1.5 %: Sale Value
1,712.50, bill 1,763.88; waived (NO_ types) 320.40, bill 1,433.86 (test_savings_scheme_redemption).
"""
import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.modules.schemes import rules
from tests.test_product_orders import cash, day_book, deliver, item, ok, order, tag_body
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import DUE, _db, balance, cancel, customer, save, saved
from tests.test_sales_edit import edit, preview
from tests.test_savings_scheme import k
from tests.test_savings_scheme_redemption import closed, disb, ring, scheme_bill

pytestmark = pytest.mark.asyncio
D = Decimal


def add(pid, discount="0"):
    return {"product_id": pid, "delivered": True, "discount_type": "amount", "discount_value": discount}


async def _entries(s, did):
    from app.modules.schemes.models import SchemeDisbursementEntry as E
    return list((await s.execute(select(E).where(E.disbursement_id == did).order_by(E.id))).scalars())


async def open_uses(did):
    rows = await _db(lambda s: _entries(s, did))
    back = {e.reverses_id for e in rows if e.reverses_id}
    return [e for e in rows if e.kind == "use" and e.id not in back]


async def status(pid):
    from app.modules.inventory.models import Product
    return await _db(lambda s: s.scalar(select(Product.status).where(Product.id == pid)))


async def reconciles(did, principal_open, cost):
    """Balance left + every open use = what the disbursement opened with (grams / ₹ and cost)."""
    d = await disb(None, None, did)
    uses = await open_uses(did)
    assert d.principal_left + sum((u.principal for u in uses), D(0)) == D(principal_open)
    assert d.cost_left + sum((u.cost for u in uses), D(0)) == D(cost)
    assert d.principal_left >= 0 and d.bonus_left >= 0 and d.offer_left >= 0


async def snapshot(sale_id, did):
    from app.modules.customers.ledger import CustomerLedgerEntry
    from app.modules.inventory.models import Product
    from app.modules.sales.models import Sale, SaleEvent, SaleItem, SalePayment
    from app.modules.schemes.models import SchemeDisbursement, SchemeDisbursementEntry

    async def read(s):
        sale = await s.get(Sale, sale_id)
        d = await s.get(SchemeDisbursement, did)
        counts = {m.__tablename__: await s.scalar(select(func.count()).select_from(m)) for m in (
            SaleItem, SalePayment, SaleEvent, CustomerLedgerEntry, SchemeDisbursementEntry)}
        items = [(i.product_id, i.is_active, i.discount_amount, i.line_value) for i in (await s.execute(
            select(SaleItem).where(SaleItem.sale_id == sale_id).order_by(SaleItem.id))).scalars()]
        stock = sorted((await s.execute(select(Product.id).where(Product.status == "in_stock"))).scalars())
        return (sale.bill_total, sale.scheme_paid, sale.amount_paid, sale.amount_due, sale.line_discount,
                d.offer_left, d.bonus_left, d.principal_left, d.cost_left, counts, items, stock)
    return await _db(read)


# ================================================================== NO_WT_WA_MC (Weight, waiver)
async def test_removing_a_piece_returns_the_use_exactly_and_reapplies_it(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Edit Saver")
    a, b = await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust, principal="19.934", cost="3000")
    s = await saved(client, h, scheme_bill(cust, [a, b], did))
    assert (s["line_discount"], s["bill_total"], s["scheme_paid"], s["scheme"]["grams"], s["scheme"]["rounding"]) == (
        "640.80", "2867.72", "2867.72", "19.055", "-0.06")
    pv = await preview(client, h, s, remove_product_ids=[b])
    assert (pv["scheme_before"], pv["scheme_paid"], pv["scheme_returned"], pv["scheme_waiver_before"],
            pv["scheme_waiver"], pv["scheme_grams_before"], pv["scheme_grams"], pv["scheme_rate"], pv["money_excess"],
            D(pv["amount_due"]), pv["can_edit"]) == (
        "2867.72", "1433.86", "1433.86", "640.80", "320.40", "19.055", "9.527", "150.50", "0.00", 0, True)
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True)
    assert r.status_code == 200, r.text
    e = r.json()
    # The same bill, as if it had been saved with one ring.
    assert (e["bill_no"], e["bill_total"], e["line_discount"], e["scheme_paid"], e["amount_paid"], e["amount_due"]) == (
        s["bill_no"], "1433.86", "320.40", "1433.86", "0.00", "0.00")
    assert [(i["product_id"], i["discount_type"], i["discount_amount"]) for i in e["items"] if i["is_active"]] == [
        (a, "scheme", "320.40")]
    assert (e["scheme"]["amount"], e["scheme"]["grams"], e["scheme"]["rounding"], e["scheme"]["waiver"],
            e["scheme"]["reversed"]) == ("1433.86", "9.527", "0.05", "320.40", False)
    d = await disb(client, h, did)
    assert (d.principal_left, d.cost_left) == (D("10.407"), D("3000") - rules.cost_share(D("9.527"), D("19.934"), D("3000")))
    assert await status(b) == "in_stock" and await status(a) == "sold"
    kinds = [(x.kind, x.amount, x.principal, x.rounding, x.reverses_id is not None) for x in await _db(lambda s: _entries(s, did))]
    assert kinds == [("use", D("2867.72"), D("19.055"), D("-0.06"), False),
                     ("reversal", D("2867.72"), D("19.055"), D("-0.06"), True),
                     ("use", D("1433.86"), D("9.527"), D("0.05"), False)]
    await reconciles(did, "19.934", "3000")
    # The edit history keeps both figures.
    ev = [x for x in (await client.get(f"/api/sales/{s['id']}", headers=h)).json()["events"] if x["kind"] == "edit"][-1]
    assert (ev["details"]["scheme"]["amount_before"], ev["details"]["scheme"]["amount"],
            ev["details"]["previous"]["scheme_paid"], ev["details"]["new"]["scheme_paid"]) == (
        "2867.72", "1433.86", "2867.72", "1433.86")
    # Edit then cancel: everything comes back exactly.
    x = await cancel(client, h, s["id"], items_returned=True)
    assert x.status_code == 200, x.text
    d = await disb(client, h, did)
    assert (d.principal_left, d.cost_left) == (D("19.934"), D("3000.00"))
    assert await open_uses(did) == []


async def test_adding_and_replacing_pieces_never_raises_the_scheme_amount(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, x, y = await ring(client, h, c), await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust)                                  # 9.967 g, ₹1,500.03 at 150.50
    s = await saved(client, h, scheme_bill(cust, [a], did))
    assert (s["scheme_paid"], s["scheme"]["grams"]) == ("1433.86", "9.527")
    # Add a ring priced at the edit's rate (160.00); the scheme still pays 1,433.86 (9.527 g at the original
    # 150.50, A1), so its waiver covers only the 0.277 g those grams pay beyond the kept ring.
    r = await edit(client, h, s, add_lines=[add(x)], silver_rate="160.00", due_date=DUE)
    assert r.status_code == 200, r.text
    e = r.json()
    lines = {i["product_id"]: i for i in e["items"] if i["is_active"]}
    assert (lines[a]["sale_value"], lines[a]["silver_rate"], lines[a]["discount_amount"]) == ("1712.50", "150.50", "320.40")
    assert (lines[x]["sale_value"], lines[x]["silver_rate"], lines[x]["discount_type"], lines[x]["discount_amount"]) == (
        "1808.00", "160.00", "scheme", "9.82")                         # 0.277 / 9.250 x (128.00 + 200.00)
    assert (e["line_discount"], e["taxable_value"], e["scheme_paid"], e["amount_paid"]) == (
        "330.22", "3190.28", "1433.86", "0.00")
    assert D(e["amount_due"]) == D(e["bill_total"]) - D("1433.86") > 0
    assert (e["scheme"]["grams"], e["scheme"]["rate"], e["scheme"]["rounding"]) == ("9.527", "150.50", "0.05")
    assert (await disb(client, h, did)).principal_left == D("0.440")
    # Replace both with another ring: the scheme pays its original amount again, all of the new ring is covered.
    r = await edit(client, h, e, remove_product_ids=[a, x], add_lines=[add(y)], silver_rate="160.00", due_date=DUE,
                   items_returned=True)
    assert r.status_code == 200, r.text
    e2 = r.json()
    assert [(i["product_id"], i["discount_amount"], i["line_value"]) for i in e2["items"] if i["is_active"]] == [
        (y, "328.00", "1480.00")]
    assert (e2["bill_total"], e2["scheme_paid"], e2["amount_due"], e2["scheme"]["grams"]) == (
        "1524.40", "1433.86", "90.54", "9.527")
    assert await status(a) == "in_stock" and await status(x) == "in_stock"
    await reconciles(did, "9.967", "1500")


# ================================================================== INR and WEIGHT (no waiver), mixed payments
async def test_inr_decrease_returns_the_scheme_before_refunding_money(client, admin_token):
    """The owner's Lakshmi reconciliation (2026-12-23): money already paid stays first; the scheme pays only the
    rest, so a lower bill returns the scheme to its disbursement before any money is refunded."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b, p, q = [await ring(client, h, c) for _ in range(4)]
    inr = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="3000", cost="3000")
    # Bill 3,527.76 = scheme 1,623.62 + cash 1,904.14; one ring off: the bill is 1,763.88.
    s = await saved(client, h, scheme_bill(cust, [a, b], inr, scheme={"amount": "1623.62"},
                                           payments=[{"mode": "Cash", "amount": "1904.14"}]))
    pv = await preview(client, h, s, remove_product_ids=[b])
    assert (pv["bill_total"], pv["scheme_before"], pv["scheme_paid"], pv["scheme_returned"], pv["amount_paid"],
            pv["money_excess"]) == ("1763.88", "1623.62", "0.00", "1623.62", "1763.88", "140.26")
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True, settlement="refund",
                   refunds=[{"mode": "Cash", "amount": "140.26"}])
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["bill_total"], e["scheme_paid"], e["amount_paid"], e["amount_due"], e["scheme"]) == (
        "1763.88", "0.00", "1763.88", "0.00", None)
    assert (await disb(client, h, inr)).principal_left == D("3000.00")          # all 1,623.62 back
    assert await open_uses(inr) == []
    rows = (await day_book(client, h, s["bill_no"]))["rows"]
    assert sorted((x["mode"], x["money_in"], x["money_out"]) for x in rows) == [
        ("Cash", "0.00", "140.26"), ("Cash", "1904.14", "0.00")]               # never a Chit row
    assert await balance(client, h, cust) == 0
    # Money below the new bill: all of it stays, the scheme pays the rest and returns the remainder; no refund.
    s2 = await saved(client, h, scheme_bill(cust, [p, q], inr, scheme={"amount": "3000"},
                                            payments=[{"mode": "Cash", "amount": "527.76"}]))
    pv = await preview(client, h, s2, remove_product_ids=[q])
    assert (pv["scheme_paid"], pv["scheme_returned"], pv["amount_paid"], pv["money_excess"]) == (
        "1236.12", "1763.88", "527.76", "0.00")
    r = await edit(client, h, s2, remove_product_ids=[q], items_returned=True)
    assert r.status_code == 200, r.text
    assert (r.json()["scheme_paid"], r.json()["amount_paid"]) == ("1236.12", "527.76")
    assert (await disb(client, h, inr)).principal_left == D("1763.88")
    assert await balance(client, h, cust) == 0
    await reconciles(inr, "3000", "3000")


async def test_weight_decrease_returns_grams_before_refunding_money(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b, p, q = [await ring(client, h, c) for _ in range(4)]
    wt = await closed(client, h, cust, adjustment="WEIGHT")             # 9.967 g
    s = await saved(client, h, scheme_bill(cust, [a, b], wt, scheme={"amount": "1000"},
                                           payments=[{"mode": "UPI", "amount": "2527.76"}]))
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True, settlement="refund",
                   refunds=[{"mode": "UPI", "amount": "763.88"}])
    assert r.status_code == 200, r.text
    assert (r.json()["scheme_paid"], r.json()["amount_paid"], r.json()["amount_due"]) == ("0.00", "1763.88", "0.00")
    assert (await disb(client, h, wt)).principal_left == D("9.967")                 # all 6.645 g back
    # Part of the scheme stays: grams at the original rate, the rounding worked out again.
    big = await closed(client, h, cust, adjustment="WEIGHT", principal="19.934", cost="3000")
    s2 = await saved(client, h, scheme_bill(cust, [p, q], big, scheme={"amount": "3000"},
                                            payments=[{"mode": "Cash", "amount": "527.76"}]))
    r = await edit(client, h, s2, remove_product_ids=[q], items_returned=True)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["scheme_paid"], e["amount_paid"], e["scheme"]["grams"], e["scheme"]["rate"], e["scheme"]["rounding"]) == (
        "1236.12", "527.76", "8.213", "150.50", "0.06")                       # 8.213 x 150.50 = 1,236.06
    assert (await disb(client, h, big)).principal_left == D("11.721")
    await reconciles(big, "19.934", "3000")


async def test_waiver_follows_the_settlement_priority(client, admin_token):
    """A waiver bill paid partly in money: the money stays, so the scheme pays only what money does not cover and
    the waiver covers no more grams than that amount pays for (the largest such cover)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b = await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust)                                  # 9.967 g: ring a whole, ring b in part
    q = (await client.post("/api/schemes/quote", headers=h, json=scheme_bill(cust, [a, b], did))).json()
    s = await saved(client, h, scheme_bill(cust, [a, b], did, payments=[{"mode": "Cash", "amount": q["customer_pays"]}]))
    assert (s["scheme_paid"], s["amount_due"]) == ("1500.03", "0.00")
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["amount_paid"], e["amount_due"]) == (s["amount_paid"], "0.00")          # no money refunded
    assert D(e["scheme_paid"]) == D(e["bill_total"]) - D(s["amount_paid"]) > 0
    sc = e["scheme"]
    assert 0 < D(sc["waiver"]) < D("320.40") and D(sc["covered_grams"]) <= D(sc["grams"])
    assert e["items"][0]["discount_type"] == "scheme" or any(
        i["discount_type"] == "scheme" for i in e["items"] if i["is_active"])
    await reconciles(did, "9.967", "1500")


async def test_weight_partial_redemption_keeps_the_original_rate_and_rounding(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b, x = await ring(client, h, c), await ring(client, h, c), await ring(client, h, c)
    wt = await closed(client, h, cust, adjustment="WEIGHT")             # 9.967 g
    s = await saved(client, h, scheme_bill(cust, [a, b], wt, scheme={"amount": "1000"},
                                           payments=[{"mode": "UPI", "amount": "2527.76"}]))
    assert (s["scheme"]["grams"], s["scheme"]["rounding"]) == ("6.645", "-0.07")      # 6.645 x 150.50 = 1,000.07
    r = await edit(client, h, s, remove_product_ids=[b], add_lines=[{"product_id": x, "delivered": True}],
                   silver_rate="170.00", items_returned=True, due_date=DUE)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["scheme_paid"], e["scheme"]["grams"], e["scheme"]["rate"], e["scheme"]["rounding"]) == (
        "1000.00", "6.645", "150.50", "-0.07")
    assert (await disb(client, h, wt)).principal_left == D("3.322")
    await reconciles(wt, "9.967", "1500")


# ================================================================== NO_WA_MC (rupees, waiver), purchase wastage
@pytest.mark.parametrize("waive_pw,waiver,total", [(False, "320.40", "1464.86"), (True, "350.50", "1433.86")])
async def test_both_purchase_wastage_configurations(client, admin_token, waive_pw, waiver, total):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    p1, p2 = [await ring(client, h, c, wastage=D("2"), wastage_type="%") for _ in range(2)]
    p3 = await ring(client, h, c)
    rupee = await closed(client, h, cust, kind="money", adjustment="NO_WA_MC", basis="INR", principal="5000", cost="5000",
                         waive_pw=waive_pw)
    s = await saved(client, h, scheme_bill(cust, [p1, p2], rupee))
    assert (s["line_discount"], s["scheme_paid"], s["amount_due"]) == (str(2 * D(waiver)), s["bill_total"], "0.00")
    r = await edit(client, h, s, remove_product_ids=[p2], items_returned=True)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["line_discount"], e["bill_total"], e["scheme_paid"], e["amount_due"]) == (waiver, total, total, "0.00")
    assert (await disb(client, h, rupee)).principal_left == D("5000") - D(total)
    # Replace the remaining piece with one without purchase wastage: worked out again under the chit's terms.
    r = await edit(client, h, e, remove_product_ids=[p1], add_lines=[add(p3)], silver_rate="150.50", items_returned=True)
    assert r.status_code == 200, r.text
    e2 = r.json()
    assert (e2["line_discount"], e2["bill_total"], e2["scheme_paid"], e2["amount_due"]) == (
        "320.40", "1433.86", "1433.86", "0.00")
    await reconciles(rupee, "5000", "5000")


# ================================================================== balances used by other bills, successive edits
async def test_successive_edits_with_the_balance_used_by_another_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b, other, extra = [await ring(client, h, c) for _ in range(4)]
    did = await closed(client, h, cust, principal="19.934", cost="3000")
    s1 = await saved(client, h, scheme_bill(cust, [a, b], did))              # 19.055 g; 0.879 g left
    s2 = await saved(client, h, scheme_bill(cust, [other], did))             # takes the 0.879 g
    assert (s2["scheme"]["grams"], (await disb(client, h, did)).principal_left) == ("0.879", D("0.000"))
    s2_use = [(u.amount, u.principal, u.waiver) for u in await open_uses(did) if u.source_id == s2["id"]]
    e1 = (await edit(client, h, s1, remove_product_ids=[b], items_returned=True)).json()
    assert (e1["scheme_paid"], (await disb(client, h, did)).principal_left) == ("1433.86", D("9.528"))
    r = await edit(client, h, e1, add_lines=[add(extra)], silver_rate="150.50", due_date=DUE)
    assert r.status_code == 200, r.text
    e2 = r.json()
    assert (e2["scheme_paid"], e2["scheme"]["grams"]) == ("1433.86", "9.527")       # never more than before
    assert [i["discount_amount"] for i in e2["items"] if i["is_active"]] == ["320.40", "9.59"]
    await reconciles(did, "19.934", "3000")
    assert (await cancel(client, h, s1["id"], items_returned=True)).status_code == 200
    assert (await disb(client, h, did)).principal_left == D("19.055")
    # The other bill's use was never touched.
    assert [(u.amount, u.principal, u.waiver) for u in await open_uses(did)] == s2_use


# ================================================================== all or nothing, concurrency
async def broken(*_, **__):
    raise RuntimeError("disk full")


async def test_a_failed_edit_changes_nothing(client, admin_token, monkeypatch):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b = await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="3000", cost="3000")
    s = await saved(client, h, scheme_bill(cust, [a, b], did, scheme={"amount": "3000"},
                                           payments=[{"mode": "Cash", "amount": "527.76"}]))
    before = await snapshot(s["id"], did)
    # Refused by validation (refund rows not adding up).
    r = await edit(client, h, s, remove_product_ids=[b], items_returned=True, settlement="refund",
                   refunds=[{"mode": "Cash", "amount": "100"}])
    assert r.status_code == 422
    assert await snapshot(s["id"], did) == before
    # Failing after the scheme use was returned: everything rolls back.
    from app.modules.schemes import redemption
    monkeypatch.setattr(redemption, "record_bill", broken)
    with pytest.raises(RuntimeError, match="disk full"):
        await edit(client, h, s, remove_product_ids=[b], items_returned=True, settlement="credit")
    monkeypatch.undo()
    assert await snapshot(s["id"], did) == before
    assert await status(b) == "sold"


async def test_an_edit_and_a_new_bill_on_the_same_disbursement_at_once(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b, n = [await ring(client, h, c) for _ in range(3)]
    did = await closed(client, h, cust, principal="19.934", cost="3000")
    s = await saved(client, h, scheme_bill(cust, [a, b], did))               # 0.879 g left
    r1, r2 = await asyncio.gather(edit(client, h, s, remove_product_ids=[b], items_returned=True),
                                  save(client, h, scheme_bill(cust, [n], did)))
    assert (r1.status_code, r2.status_code) == (200, 201), (r1.text, r2.text)
    # Whichever ran first, the balance and the open uses add up and nothing went below zero.
    await reconciles(did, "19.934", "3000")
    assert r1.json()["scheme_paid"] == "1433.86"


# ================================================================== Product Order bills keep their rule
async def test_order_bill_with_a_scheme_transfer_keeps_the_advance_rule(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    did = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="5000")
    o = await order(client, h, c, cust=cust, items=[await item(c, qty=2)], advance="1000")
    assert (await client.post(f"/api/schemes/disbursements/{did}/transfer", headers=k(h),
                              json={"order_id": o["id"], "amount": "4000"})).status_code == 200
    await ok(client, h, "/tag", await tag_body(c, o, 2))
    s = (await deliver(client, h, o, ["3000", "3000"], payments=cash("1000"))).json()
    pieces = [i["product_id"] for i in s["items"]]
    r = await edit(client, h, s, remove_product_ids=[pieces[1]], items_returned=True)
    assert r.status_code == 409 and "never refunded as money" in r.text, r.text
    assert (await disb(client, h, did)).principal_left == D("1000.00")
    # Its details still change.
    assert (await edit(client, h, s, remark="Collected by son")).status_code == 200


# ================================================================== reports
async def test_day_book_profit_and_loss_and_liability_reconcile_after_edits(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b = await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust, principal="19.934", cost="3000")
    from tests.test_savings_scheme import TODAY

    async def pl():
        r = (await client.get("/api/reports/profit-loss", headers=h, params={"date_from": TODAY, "date_to": TODAY})).json()
        return D(r["scheme_rounding"]), D(r["scheme_rate_difference"]), D(r["scheme_benefits"])
    r0, d0, b0 = await pl()
    s = await saved(client, h, scheme_bill(cust, [a, b], did))
    e = (await edit(client, h, s, remove_product_ids=[b], items_returned=True)).json()
    r1, d1, b1 = await pl()
    use, = await open_uses(did)
    # Only the open use counts: the returned one and its reversal cancel out; benefits are not touched.
    assert (r1 - r0, d1 - d0, b1 - b0) == (use.rounding, (use.principal * use.rate).quantize(D("0.01")) - use.cost, 0)
    assert (await day_book(client, h, s["bill_no"]))["rows"] == []           # never money
    picker = (await client.get("/api/schemes/disbursements/open", headers=h, params={"customer_id": cust})).json()
    assert [x["available_grams"] for x in picker if x["id"] == did] == ["10.407"]
    assert e["scheme_paid"] == "1433.86" and await status(b) == "in_stock"
