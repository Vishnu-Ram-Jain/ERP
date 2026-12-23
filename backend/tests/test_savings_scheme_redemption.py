"""Savings Scheme, Batch C (owner approval 2026-12-23; R2 §1, §6, §7): using a disbursement on a sales bill (waiver
before GST, Chit payment after GST) and as a Product Order advance, and returning it exactly.

The figures are the approved design's (R2 §1.3-§1.5): Ring 10.000 g, purity 92.5, Sale Wastage 8 %, MC ₹20/gm, at
R = ₹150.50, GST 1.5 % + 1.5 %: Sale Value 1,712.50, bill 1,763.88.
"""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.modules.schemes import rules
from tests.test_product_orders import cash, day_book, deliver, get, item, ok, order, post, ready, tag_body
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_repair_orders import repair
from tests.test_sales import _db, _key, _purity_id, bill, cancel, customer, save, weight_pieces
from tests.test_savings_scheme import TODAY, chit, k, stype

pytestmark = pytest.mark.asyncio
D = Decimal
R = "150.50"


async def ring(client, h, c, **kw):
    values = dict(net_wt=D("10"), gross_wt=D("10"), sale_wastage=D("8"), sale_wastage_type="%", sale_mc=D("20"),
                  sale_mc_type="/gm", wastage=D("0"), wastage_type="%", purchase_value=D("1200"))
    values.update(kw)
    return (await weight_pieces(client, h, c, **values))[0]


async def closed(client, h, cust, *, kind="weight", adjustment="NO_WT_WA_MC", basis="WEIGHT", principal="9.967",
                 bonus="0", offer="0", cost="1500", closure="maturity", table=None, waive_pw=False):
    """A closed chit's disbursement with the given balance (inserted as the closure would leave it)."""
    t = await stype(client, h, kind=kind, adjustment_type=adjustment, adjustments=table or [],
                    **({"waive_purchase_wastage": True} if waive_pw else {}))
    c = await chit(client, h, t, cust=cust)

    async def ins(s):
        from app.modules.schemes.models import SchemeChit, SchemeDisbursement
        ch = await s.get(SchemeChit, c["id"])
        ch.status = "closed"
        d = SchemeDisbursement(
            disb_no=f"T{uuid.uuid4().hex[:10]}", chit_id=ch.id, branch_id=ch.branch_id, disb_date=TODAY,
            closure_type=closure, basis=basis, disbursement_type="sale", principal_cost=D(cost),
            principal_grams=D(principal) if basis == "WEIGHT" else None, principal_open=D(principal),
            bonus_eligible=D(bonus) > 0, bonus_open=D(bonus), bonus_value=D("0"), offer_amount=D(offer),
            offer_left=D(offer), bonus_left=D(bonus), principal_left=D(principal), cost_left=D(cost), status="active",
            created_by=1, updated_by=1)
        s.add(d)
        await s.flush()
        return d.id
    return await _db(ins)


async def disb(client, h, did):
    from app.modules.schemes.models import SchemeDisbursement
    return await _db(lambda s: s.get(SchemeDisbursement, did))


async def quote(client, h, body):
    return await client.post("/api/schemes/quote", headers=h, json=body)


def scheme_bill(cust, pids, did, **kw):
    return bill(cust, pids, silver_rate=R, scheme={"disbursement_id": did, **kw.pop("scheme", {})}, **kw)


async def test_no_wt_wa_mc_worked_example_saved_and_cancelled_exactly(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Scheme Buyer")
    pid = await ring(client, h, c)
    did = await closed(client, h, cust)
    q = (await quote(client, h, scheme_bill(cust, [pid], did))).json()
    assert (q["waiver"], q["covered_grams"], q["bill_total"], q["amount"], q["grams"], q["rounding"], q["left_after"],
            q["customer_pays"], q["waives"]) == (
        "320.40", "9.250", "1433.86", "1433.86", "9.527", "0.05", "0.440", "0.00", True)
    r = await save(client, h, scheme_bill(cust, [pid], did, scheme={"expected_amount": "1433.86",
                                                                    "expected_waiver": "320.40"}))
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["subtotal"], s["line_discount"], s["taxable_value"], s["bill_total"], s["scheme_paid"], s["amount_paid"],
            s["amount_due"], s["payment_status"], s["discount_mode"]) == (
        "1712.50", "320.40", "1392.10", "1433.86", "1433.86", "0.00", "0.00", "paid", "line")
    assert (s["items"][0]["discount_type"], s["items"][0]["discount_amount"]) == ("scheme", "320.40")
    sc = s["scheme"]
    assert (sc["amount"], sc["waiver"], sc["covered_grams"], sc["grams"], sc["rounding"], sc["reversed"]) == (
        "1433.86", "320.40", "9.250", "9.527", "0.05", False)
    d = await disb(client, h, did)
    assert (d.principal_left, d.cost_left) == (D("0.440"), D("1500") - rules.cost_share(D("9.527"), D("9.967"), D("1500")))
    # Not money: no Day Book row, nothing on the customer's ledger.
    assert (await day_book(client, h, s["bill_no"]))["rows"] == []
    assert D((await client.get(f"/api/sales/customer-balance/{cust}", headers=h)).json()["balance"]) == 0
    # Cancel: the grams come back exactly; nothing to refund.
    pv = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert (pv["money_paid"], pv["scheme_returned"], pv["needs_settlement"]) == ("0.00", "1433.86", False)
    x = await cancel(client, h, s["id"], items_returned=True)
    assert x.status_code == 200, x.text
    d = await disb(client, h, did)
    assert (d.principal_left, d.cost_left) == (D("9.967"), D("1500.00"))
    assert x.json()["scheme"]["reversed"] is True
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert inv["scheme_paid"] == "1433.86" and inv["scheme_ref"].startswith("T")


async def test_purity_table_charges_and_the_purchase_wastage_option(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    p925 = await _purity_id("92.5")
    pid = await ring(client, h, c)
    table = [{"purity_id": p925, "wastage_charge": "2", "wastage_charge_type": "%", "mc_charge": "5",
              "mc_charge_type": "flat"}]
    q = (await quote(client, h, scheme_bill(cust, [pid], await closed(client, h, cust, table=table)))).json()
    assert (q["waiver"], q["bill_total"]) == ("242.56", "1514.04")             # 320.40 - 27.84 - 50.00
    # Purchase wastage 2 %: (a) still charged, (b) waived too (R2 §1.5).
    pw = await ring(client, h, c, wastage=D("2"), wastage_type="%")
    a = (await quote(client, h, scheme_bill(cust, [pw], await closed(client, h, cust)))).json()
    b = (await quote(client, h, scheme_bill(cust, [pw], await closed(client, h, cust, waive_pw=True)))).json()
    assert (a["waiver"], a["bill_total"], a["amount"], a["grams"], a["left_after"]) == (
        "320.40", "1464.86", "1464.86", "9.733", "0.234")
    assert (b["waiver"], b["bill_total"], b["amount"], b["grams"], b["left_after"]) == (
        "350.50", "1433.86", "1433.86", "9.527", "0.440")
    # Unticking the line: no waiver, the scheme pays as a plain payment.
    n = (await quote(client, h, scheme_bill(cust, [pid], await closed(client, h, cust), scheme={"cover_lines": []}))).json()
    assert (n["waiver"], n["bill_total"], n["amount"]) == ("0.00", "1763.88", "1500.03")


async def test_inr_weight_and_rupee_waiver_types(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    p1, p2, p3 = await ring(client, h, c), await ring(client, h, c), await ring(client, h, c)
    inr = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="1500")
    q = (await quote(client, h, scheme_bill(cust, [p1], inr))).json()
    assert (q["waiver"], q["bill_total"], q["amount"], q["customer_pays"], q["left_after"]) == (
        "0.00", "1763.88", "1500.00", "263.88", "0.00")
    # A plain payment may be partial; the rest is paid in money.
    body = scheme_bill(cust, [p1], inr, scheme={"amount": "1000"}, payments=[{"mode": "Cash", "amount": "763.88"}])
    s = (await save(client, h, body)).json()
    assert (s["scheme_paid"], s["amount_paid"], s["amount_due"]) == ("1000.00", "763.88", "0.00")
    assert (await disb(client, h, inr)).principal_left == D("500.00")
    too_much = await save(client, h, scheme_bill(cust, [p2], inr, scheme={"amount": "600"}))
    assert too_much.status_code == 422 and "500.00" in too_much.text
    wt = await closed(client, h, cust, adjustment="WEIGHT")
    q = (await quote(client, h, scheme_bill(cust, [p2], wt))).json()
    assert (q["waiver"], q["amount"], q["grams"], q["rounding"], q["customer_pays"]) == (
        "0.00", "1500.03", "9.967", "0.00", "263.85")
    rupee = await closed(client, h, cust, kind="money", adjustment="NO_WA_MC", basis="INR", principal="1500")
    q = (await quote(client, h, scheme_bill(cust, [p3], rupee))).json()
    assert (q["waiver"], q["covered_grams"], q["bill_total"], q["amount"], q["left_after"]) == (
        "320.40", "9.250", "1433.86", "1433.86", "66.14")
    # An early closure redeems as plain INR: no waiver (P4).
    early = await closed(client, h, cust, adjustment="NO_WT_WA_MC", basis="INR", principal="1500", closure="early")
    q = (await quote(client, h, scheme_bill(cust, [p3], early))).json()
    assert (q["adjustment_type"], q["waiver"], q["amount"]) == ("INR", "0.00", "1500.00")


async def test_bill_safeguards(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust, other = await customer(client, h), await customer(client, h, name="Somebody Else")
    pid, plain = await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust)
    wrong = await save(client, h, scheme_bill(other, [pid], did))
    assert wrong.status_code == 422 and "used only for that customer" in wrong.text
    pct = await save(client, h, scheme_bill(cust, [pid], did, discount_mode="percent", discount_pct="5"))
    assert pct.status_code == 422 and "Final Amount" in pct.text
    own = scheme_bill(cust, [pid], did, discount_mode="line")
    own["lines"][0].update(discount_type="amount", discount_value="10")
    assert (await save(client, h, own)).status_code == 422
    stale = await save(client, h, scheme_bill(cust, [pid], did, scheme={"expected_amount": "1400.00"}))
    assert stale.status_code == 422 and "1,433.86" in stale.text
    fixed = await save(client, h, scheme_bill(cust, [pid], did, scheme={"amount": "1000"}))
    assert fixed.status_code == 422 and "pays all it can" in fixed.text
    # Coupon rule 7: a waiver is a discount, so never with a coupon (refused before the coupon is even looked up).
    cp = await client.post("/api/coupons/bills", headers={**h, "Idempotency-Key": _key()},
                           json={"code": "ANY-CODE", "bill": scheme_bill(cust, [pid], did)})
    assert cp.status_code == 422 and "coupon" in cp.text.lower()
    # Line discounts stay possible on the lines the scheme does not cover (P8).
    mix = scheme_bill(cust, [pid, plain], did, scheme={"cover_lines": [0]})
    mix["lines"][1].update(discount_type="amount", discount_value="12")
    s = (await save(client, h, mix)).json()
    assert [(i["discount_type"], i["discount_amount"]) for i in s["items"]] == [("scheme", "320.40"), ("amount", "12.00")]
    # A details-only edit leaves the scheme use as it is (Sale Edit of the goods: test_savings_scheme_sale_edit).
    edit = {"discount_mode": "line", "reason": "Customer asked for gift wrap"}
    yes = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": _key()},
                            json={**edit, "remark": "Gift wrap", "due_date": s["due_date"]})
    assert yes.status_code == 200, yes.text
    assert (yes.json()["remark"], yes.json()["scheme_paid"], yes.json()["amount_due"]) == (
        "Gift wrap", s["scheme_paid"], s["amount_due"])
    from app.modules.schemes.models import SchemeDisbursementEntry
    assert await _db(lambda x: x.scalar(select(func.count()).select_from(SchemeDisbursementEntry).where(
        SchemeDisbursementEntry.disbursement_id == did))) == 1


async def test_order_transfer_return_cancel_and_delivery(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Order Saver")
    did = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="5000")
    o = await order(client, h, c, cust=cust, advance="2000")

    async def transfer(amount, oid=o["id"], d=did):
        return await client.post(f"/api/schemes/disbursements/{d}/transfer", headers=k(h),
                                 json={"order_id": oid, "amount": amount})
    r = await transfer("3000")
    assert r.status_code == 200, r.text
    got = await get(client, h, o["id"])
    assert (got["advance_held"], got["scheme_held"]) == ("5000.00", "3000.00")
    assert [m["mode"] for m in got["advance_by_mode"]] == ["Cash"]                       # money only
    assert [(p["mode"], p["returnable"]) for p in got["payments"]] == [("Cash", False), ("Chit", True)]
    assert (await disb(client, h, did)).principal_left == D("2000.00")
    rows = (await day_book(client, h, o["order_no"]))["rows"]
    assert [(x["mode"], x["money_in"]) for x in rows] == [("Cash", "2000.00")]          # the transfer is not money
    # Only for this customer's New orders (P9: never a Repair order).
    stranger = await order(client, h, c, advance="100")
    assert (await transfer("100", stranger["id"])).status_code == 422
    rep = await repair(client, h, c, cust=cust)
    no = await transfer("100", rep["id"])
    assert no.status_code == 409 and "Repair" in no.text
    # Return the transfer while the order is open.
    from app.modules.schemes.models import SchemeDisbursementEntry
    entry = await _db(lambda s: s.scalar(select(SchemeDisbursementEntry.id).where(
        SchemeDisbursementEntry.disbursement_id == did, SchemeDisbursementEntry.source_id == o["id"])))
    back = await client.post(f"/api/schemes/transfers/{entry}/return", headers=k(h), json={"reason": "Wrong amount"})
    assert back.status_code == 200, back.text
    assert (await get(client, h, o["id"]))["advance_held"] == "2000.00"
    assert (await disb(client, h, did)).principal_left == D("5000.00")
    again = await client.post(f"/api/schemes/transfers/{entry}/return", headers=k(h), json={"reason": "Twice now"})
    assert again.status_code == 409
    # Cancel: the scheme part goes back; only the money is refunded.
    assert (await transfer("1500")).status_code == 200
    bad = await post(client, h, f"/{o['id']}/cancel", {"reason": "Customer cancelled", "settlement": "refund",
                                                       "refunds": cash("3500")})
    assert bad.status_code == 422 and "2,000.00" in bad.text
    ok_ = await post(client, h, f"/{o['id']}/cancel", {"reason": "Customer cancelled", "settlement": "refund",
                                                       "refunds": cash("2000")})
    assert ok_.status_code == 200, ok_.text
    assert (await disb(client, h, did)).principal_left == D("5000.00")
    assert [(x["mode"], x["money_out"]) for x in (await day_book(client, h, o["order_no"]))["rows"]
            if x["money_out"] != "0.00"] == [("Cash", "2000.00")]


async def test_delivery_bill_with_a_transfer_and_its_cancellation(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Delivery Saver")
    did = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="5000")
    o = await order(client, h, c, cust=cust, items=[await item(c, qty=1)], advance="1000")
    assert (await client.post(f"/api/schemes/disbursements/{did}/transfer", headers=k(h),
                              json={"order_id": o["id"], "amount": "4000"})).status_code == 200
    await ok(client, h, "/tag", await tag_body(c, o, 1))
    # The transfer is more than the bill: return it first.
    too_small = await deliver(client, h, o, ["3000"])
    assert too_small.status_code == 422 and "Return the transfer" in too_small.text
    r = await deliver(client, h, o, ["6000"], payments=cash("1000"))
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["order_advance"], s["amount_paid"], s["amount_due"]) == ("5000.00", "1000.00", "0.00")
    pv = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert (pv["money_paid"], pv["scheme_returned"]) == ("2000.00", "4000.00")      # cash 1000 + advance cash 1000
    x = await cancel(client, h, s["id"], settlement="refund", refunds=cash("2000"), items_returned=True)
    assert x.status_code == 200, x.text
    assert (await disb(client, h, did)).principal_left == D("5000.00")
    # Using the scheme on an order's bill directly is refused: it goes to the order as a transfer.
    o2 = await ready(client, h, c, cust=cust)
    ctx = (await client.get(f"/api/orders/{o2['id']}/delivery", headers=h)).json()
    body = bill(cust, [], order_id=o2["id"], scheme={"disbursement_id": did},
                lines=[{"product_id": ln["product_id"], "order_price": "6000"} for ln in ctx["lines"]])
    body.pop("silver_rate")
    no = await save(client, h, body)
    assert no.status_code == 422 and "transfer the scheme to the order" in no.text


async def test_open_disbursements_picker(client, admin_token):
    h = _h(admin_token)
    cust = await customer(client, h)
    a = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="1500")
    b = await closed(client, h, cust)
    rows = (await client.get("/api/schemes/disbursements/open", headers=h, params={"customer_id": cust})).json()
    assert [(x["id"], x["basis"], x["waives"], x["available_inr"], x["available_grams"]) for x in rows] == [
        (a, "INR", False, "1500.00", None), (b, "WEIGHT", True, None, "9.967")]
