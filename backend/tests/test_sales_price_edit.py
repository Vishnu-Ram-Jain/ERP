"""Editable Sale MC and Sale Value (owner 2026-12-24, Batch 3; D2, D3, D4).

For that sale only: a calculated line keeps its metal value; a new Sale MC (its MC type) gives Sale Value = metal + MC;
a new Sale Value (>= metal) gives MC = Sale Value - metal, the Sale MC worked back. A fixed line edits its Sale Value
only. The asset never changes; the original and edited figures are kept with the bill's events and audit.

Design piece (tests.test_sales.weight_pieces): net 6 g, purity 92.5, Sale Wastage 0.3 g, Sale MC 15 /gm, Silver Rate
185: line rate 171.13, metal 1,078.12, MC 90.00, Sale Value 1,168.12.
"""
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.modules.sales import pricing
from tests.test_inventory_edit import _user
from tests.test_product_orders import ready
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import DUE, _db, _key, bill, cancel, customer, piece_piece, save, saved, weight_pieces
from tests.test_sales_edit import edit, preview
from tests.test_savings_scheme_redemption import closed, quote, ring, scheme_bill

pytestmark = pytest.mark.asyncio
D = Decimal


def calc(metal="1078.12", net="6", mc_type="/gm") -> tuple[pricing.LinePrice, dict]:
    lp = pricing.LinePrice(pricing.CALCULATED, D("171.13"), D("0.3"), D(metal), D("90"), D(metal) + D("90"))
    return lp, {"tag": "M1", "mc_type": mc_type, "net_wt": D(net)}


# ------------------------------------------------------------------ the rule (no database)
@pytest.mark.parametrize("mc_type, sale_mc, mc_value", [
    ("/gm", "20", "120.00"), ("/pcs", "75.50", "75.50"), ("%", "10", "107.81"), ("/gm", "0", "0.00")])
async def test_a_new_sale_mc_keeps_the_metal_value(mc_type, sale_mc, mc_value):
    lp, kw = calc(mc_type=mc_type)
    new, mc = pricing.reprice(lp, sale_mc=D(sale_mc), **kw)
    assert (new.metal_value, new.mc_value, new.sale_value, mc) == (
        D("1078.12"), D(mc_value), D("1078.12") + D(mc_value), D(sale_mc))
    assert (new.line_rate, new.wastage_wt, new.pricing) == (lp.line_rate, lp.wastage_wt, pricing.CALCULATED)


@pytest.mark.parametrize("mc_type, sale_value, mc_value, sale_mc", [
    ("/gm", "1200", "121.88", "20.31"),         # 121.88 / 6 = 20.313
    ("/pcs", "1200", "121.88", "121.88"),
    ("%", "1200", "121.88", "11.30"),           # 121.88 x 100 / 1,078.12 = 11.305
    ("/gm", "1078.12", "0.00", "0.00")])        # exactly the metal value: MC 0
async def test_a_new_sale_value_works_the_mc_back(mc_type, sale_value, mc_value, sale_mc):
    lp, kw = calc(mc_type=mc_type)
    new, mc = pricing.reprice(lp, sale_value=D(sale_value), **kw)
    # The Sale Value is exactly what was entered; the MC value is the rest of it.
    assert (new.sale_value, new.mc_value, mc) == (D(sale_value), D(mc_value), D(sale_mc))


async def test_refused_prices():
    lp, kw = calc()
    for bad, words in (({"sale_mc": D("-1")}, "cannot be negative"),
                       ({"sale_value": D("1078.11")}, "below its metal value"),
                       ({"sale_mc": D("1"), "sale_value": D("1200")}, "not both")):
        with pytest.raises(pricing.PricingError, match=words):
            pricing.reprice(lp, **kw, **bad)
    fixed = pricing.LinePrice(pricing.FIXED, None, D(0), D(0), D(0), D("500"))
    with pytest.raises(pricing.PricingError, match="fixed Sale Value"):
        pricing.reprice(fixed, sale_mc=D("5"), **kw)
    with pytest.raises(pricing.PricingError, match="greater than 0"):
        pricing.reprice(fixed, sale_value=D("0"), **kw)
    new, mc = pricing.reprice(fixed, sale_value=D("420"), **kw)
    # No breakdown is invented for a fixed line.
    assert (new.pricing, new.metal_value, new.mc_value, new.sale_value, mc) == (
        pricing.FIXED, D(0), D(0), D("420.00"), None)


# ------------------------------------------------------------------ helpers
async def asset(pid):
    from app.modules.inventory.models import Product
    p = await _db(lambda s: s.get(Product, pid))
    return (p.sale_mc, p.sale_mc_type, p.sale_price, p.purchase_value, p.sale_wastage, p.purity_id, p.wastage, p.status)


async def events(sale_id):
    from app.modules.sales.models import SaleEvent
    return await _db(lambda s: s.execute(select(SaleEvent).where(SaleEvent.sale_id == sale_id)
                                         .order_by(SaleEvent.event_no)))


async def details(sale_id) -> list[dict]:
    return [e.details for e in (await events(sale_id)).scalars()]


async def audit(action, sale_id):
    from app.audit.models import AuditLog
    return (await _db(lambda s: s.execute(select(AuditLog.after).where(
        AuditLog.action == action, AuditLog.entity_type == "sale", AuditLog.entity_id == sale_id)))).scalars().all()


def line(s, n=0):
    return s["items"][n]


# ------------------------------------------------------------------ a new bill
async def test_edited_sale_mc_is_saved_on_the_bill_and_never_on_the_asset(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    w, w2 = await weight_pieces(client, h, c, 2)
    before = await asset(w)
    body = bill(cust, [], lines=[{"product_id": w, "sale_mc": "20"}, {"product_id": w2, "sale_value": "1200"}],
                payments=[{"mode": "Cash", "amount": "2470.06"}])
    s = await saved(client, h, body)
    a, b = line(s, 0), line(s, 1)
    assert (a["metal_value"], a["sale_mc"], a["mc_value"], a["sale_value"]) == ("1078.12", "20.00", "120.00", "1198.12")
    assert (b["metal_value"], b["sale_mc"], b["mc_value"], b["sale_value"]) == ("1078.12", "20.31", "121.88", "1200.00")
    # Subtotal 2,398.12; GST 1.5 % + 1.5 % = 35.97 + 35.97; total 2,470.06.
    assert (s["subtotal"], s["cgst"], s["bill_total"]) == ("2398.12", "35.97", "2470.06")
    # Markup from the edited value: 1,198.12 - 1,135.32.
    assert (a["purchase_value"], a["markup"]) == ("1135.32", "62.80")
    # The asset keeps its own figures (only its status moves to sold).
    assert (await asset(w))[:-1] == before[:-1] and (await asset(w))[-1] == "sold"
    first = (await details(s["id"]))[0]["price_edits"]
    assert first[0] == {"tag": a["tag_number"], "pricing": "calculated", "metal_value": "1078.12",
                        "original": {"sale_mc": "15.00", "mc_value": "90.00", "sale_value": "1168.12"},
                        "edited": {"sale_mc": "20.00", "mc_value": "120.00", "sale_value": "1198.12"}}
    assert (await audit("create", s["id"]))[0]["price_edits"] == first
    # The invoice prints the saved figures.
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert [(i["mc_value"], i["sale_value"]) for i in inv["lines"]] == [("120.00", "1198.12"), ("121.88", "1200.00")]
    # Cancelled: the same piece comes back with its own figures.
    x = await cancel(client, h, s["id"], items_returned=True, settlement="refund",
                     refunds=[{"mode": "Cash", "amount": "2470.06"}])
    assert x.status_code == 200, x.text
    assert await asset(w) == (*before[:-1], "in_stock")


async def test_refusals_on_a_new_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    w = (await weight_pieces(client, h, c))[0]
    pc = await piece_piece(client, h, c)
    for ln, words in (({"product_id": w, "sale_mc": "-1"}, "cannot be negative"),
                      ({"product_id": w, "sale_value": "1000"}, "below its metal value"),
                      ({"product_id": w, "sale_mc": "1", "sale_value": "1200"}, "not both"),
                      ({"product_id": pc, "sale_mc": "5"}, "fixed Sale Value")):
        r = await save(client, h, bill(cust, [], lines=[ln]))
        assert r.status_code == 422 and words in r.text, r.text
        assert (await asset(ln["product_id"]))[-1] == "in_stock"
    # A Product Order bill keeps its final prices.
    o = await ready(client, h, c)
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()
    body = bill(o["customer_id"], [], order_id=o["id"], lines=[
        {"product_id": ctx["lines"][0]["product_id"], "order_price": "6000", "sale_value": "7000"}])
    body.pop("silver_rate")
    r = await save(client, h, body)
    assert r.status_code == 422 and "cannot be edited" in r.text, r.text


async def test_fixed_price_below_cost_is_allowed_and_the_cost_stays_hidden(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    pc = await piece_piece(client, h, c, price="500", purchase_value="350")
    seller = await _user(client, h, ["sale:create", "sale:read"])
    s = await saved(client, seller, bill(cust, [], lines=[{"product_id": pc, "sale_value": "300"}],
                                         payments=[{"mode": "Cash", "amount": "309"}]))
    assert (line(s)["sale_value"], line(s)["mc_value"], line(s)["metal_value"], s["bill_total"]) == (
        "300.00", "0.00", "0.00", "309.00")
    assert line(s).get("purchase_value") is None and line(s).get("markup") is None
    full = (await client.get(f"/api/sales/{s['id']}", headers=h)).json()
    assert (line(full)["purchase_value"], line(full)["markup"]) == ("350.00", "-50.00")     # a loss, recorded
    assert (await asset(pc))[2] == D("500.00")
    # Sale Edit below cost by an employee without sale:view_cost: no cost anywhere in what they get.
    editor = await _user(client, h, ["sale:edit", "sale:read"])
    pv = await preview(client, editor, s, reprice=[{"product_id": pc, "sale_value": "250"}])
    r = await edit(client, editor, s, reprice=[{"product_id": pc, "sale_value": "250"}], settlement="credit")
    assert r.status_code == 200, r.text
    for doc in (pv, r.json(), (await client.get(f"/api/sales/{s['id']}", headers=editor)).json()):
        assert cost_leaks(doc, D("350")) == [], doc
    assert line(r.json())["sale_value"] == "250.00"


def cost_leaks(doc, cost: Decimal, path: str = "") -> list[str]:
    """Where a response shows the cost: a filled ``purchase_value`` / ``markup``, or any value equal to the cost.

    Values are compared as numbers, never as text, so a timestamp or a tag number that happens to contain the
    cost's digits is not a leak."""
    if isinstance(doc, dict):
        return [p for k, v in doc.items()
                for p in ([f"{path}.{k}"] if k in ("purchase_value", "markup") and v is not None
                          else cost_leaks(v, cost, f"{path}.{k}"))]
    if isinstance(doc, list):
        return [p for i, v in enumerate(doc) for p in cost_leaks(v, cost, f"{path}[{i}]")]
    if isinstance(doc, (int, float, str)) and not isinstance(doc, bool):
        try:
            return [path] if Decimal(str(doc)) == cost else []
        except ArithmeticError:
            return []
    return []


async def test_cost_leaks_compares_numbers_not_text():
    """The flaky case (CI 2026-12-27): "350" inside a timestamp's microseconds is not the cost."""
    assert cost_leaks({"at": "2026-12-27T00:05:38.335085Z", "tag": "10003501", "total": "257.50"}, D("350")) == []
    assert cost_leaks({"lines": [{"cost": "350.00"}]}, D("350")) == [".lines[0].cost"]
    assert cost_leaks({"lines": [{"purchase_value": "1.00", "markup": None}]}, D("350")) == [".lines[0].purchase_value"]


async def test_discounts_apply_to_the_edited_value(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    w, w2 = await weight_pieces(client, h, c, 2)
    s = await saved(client, h, bill(cust, [], discount_mode="line", lines=[
        {"product_id": w, "sale_value": "1200", "discount_type": "pct", "discount_value": "10"},
        {"product_id": w2, "sale_mc": "0", "discount_type": "amount", "discount_value": "78.12"}], due_date=None,
        payments=[{"mode": "Cash", "amount": "2142.40"}]))
    assert [(i["sale_value"], i["discount_amount"], i["line_value"]) for i in s["items"]] == [
        ("1200.00", "120.00", "1080.00"), ("1078.12", "78.12", "1000.00")]
    # A ₹ discount cannot exceed the edited Sale Value.
    w3 = (await weight_pieces(client, h, c))[0]
    r = await save(client, h, bill(cust, [], discount_mode="line", lines=[
        {"product_id": w3, "sale_value": "1100", "discount_type": "amount", "discount_value": "1100.01"}]))
    assert r.status_code == 422 and "more than the Sale Value" in r.text


async def test_coupon_shares_follow_the_edited_values(client, admin_token):
    from tests import _coupons as cp
    from tests.test_coupons_redemption import redeem
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a = await piece_piece(client, h, c, price="3000", purchase_value="2000")
    b = await piece_piece(client, h, c, price="2000", purchase_value="1500")
    lot = await cp.lot(client, h, 1)
    await cp.printed(client, h, lot["id"], 1)
    code = (await cp.stored(lot["id"]))[0].code
    body = bill(cust, [], lines=[{"product_id": a, "sale_value": "4000"}, {"product_id": b}],
                payments=[{"mode": "Cash", "amount": "5665"}])
    r = await redeem(client, h, code, body)
    assert r.status_code == 201, r.text
    s = r.json()
    # 500 shared by the edited values 4,000 : 2,000.
    assert [(i["sale_value"], i["discount_amount"]) for i in s["items"]] == [("4000.00", "333.33"), ("2000.00", "166.67")]
    assert (s["subtotal"], s["line_discount"], s["bill_total"]) == ("6000.00", "500.00", "5665.00")


# ------------------------------------------------------------------ savings scheme
async def test_the_scheme_waiver_uses_the_revised_making_charge(client, admin_token):
    """Ring 10 g, 92.5, Sale Wastage 8 %, MC 20 /gm at 150.50: metal 1,512.50, MC 200, waiver 320.40 (120.40 wastage +
    200 MC), bill 1,433.86. With MC 30 /gm the waiver is 420.40 and the bill (and so the scheme amount) is the same:
    nothing is waived twice and no more of the balance is used."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Scheme Buyer")
    pid = await ring(client, h, c)
    did = await closed(client, h, cust)
    body = scheme_bill(cust, [], did, lines=[{"product_id": pid, "sale_mc": "30"}])
    q = (await quote(client, h, body)).json()
    assert (q["waiver"], q["bill_total"], q["amount"]) == ("420.40", "1433.86", "1433.86")
    r = await save(client, h, {**body, "scheme": {**body["scheme"], "expected_waiver": "420.40"}})
    assert r.status_code == 201, r.text
    s = r.json()
    assert (line(s)["mc_value"], line(s)["sale_value"], line(s)["discount_amount"], s["scheme_paid"]) == (
        "300.00", "1812.50", "420.40", "1433.86")


async def test_sale_edit_never_raises_the_scheme_amount(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    pid = await ring(client, h, c)
    inr = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="1500")
    s = await saved(client, h, scheme_bill(cust, [pid], inr, scheme={"amount": "1000"},
                                           payments=[{"mode": "Cash", "amount": "763.88"}]))
    # MC 20 -> 30 /gm: Sale Value 1,812.50, bill 1,866.88; the scheme stays 1,000, the 103.00 more is due.
    pv = await preview(client, h, s, reprice=[{"product_id": pid, "sale_mc": "30"}])
    assert (pv["bill_total"], pv["scheme_paid"], pv["amount_due"]) == ("1866.88", "1000.00", "103.00")
    assert (pv["lines"][0]["mc_value"], pv["lines"][0]["sale_mc"], pv["lines"][0]["repriced"]) == (
        "300.00", "30.00", True)
    r = await edit(client, h, s, reprice=[{"product_id": pid, "sale_mc": "30"}], due_date=DUE)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["bill_total"], e["scheme_paid"], e["amount_paid"], e["amount_due"]) == (
        "1866.88", "1000.00", "763.88", "103.00")


async def test_sale_edit_reworks_the_waiver_of_a_repriced_line(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    pid = await ring(client, h, c)
    did = await closed(client, h, cust)
    s = await saved(client, h, scheme_bill(cust, [pid], did))
    assert (line(s)["discount_amount"], s["bill_total"]) == ("320.40", "1433.86")
    r = await edit(client, h, s, reprice=[{"product_id": pid, "sale_value": "1812.50"}])
    assert r.status_code == 200, r.text
    e = r.json()
    assert (line(e)["mc_value"], line(e)["discount_amount"], e["bill_total"], e["scheme_paid"]) == (
        "300.00", "420.40", "1433.86", "1433.86")


# ------------------------------------------------------------------ Sale Edit
async def test_sale_edit_reprices_a_kept_line(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    w = (await weight_pieces(client, h, c))[0]
    pc = await piece_piece(client, h, c)
    added = (await weight_pieces(client, h, c))[0]
    s = await saved(client, h, bill(cust, [w, pc], discount_mode="percent", discount_pct="2",
                                    payments=[{"mode": "Cash", "amount": "1683.80"}]))
    before = await asset(w)
    change = dict(reprice=[{"product_id": w, "sale_mc": "20"}, {"product_id": pc, "sale_value": "450"}],
                  add_lines=[{"product_id": added, "sale_value": "1100"}], silver_rate="185")
    pv = await preview(client, h, s, **change)
    assert not pv.get("error"), pv["error"]
    # 1,198.12 + 450 + 1,100 = 2,748.12; 2 % = 54.96; taxable 2,693.16; GST 40.40 x 2; total 2,773.96.
    assert (pv["subtotal"], pv["bill_discount"], pv["bill_total"], pv["amount_due"]) == (
        "2748.12", "54.96", "2773.96", "1090.16")
    assert [(ln["sale_value"], ln["mc_value"], ln["repriced"]) for ln in pv["lines"]] == [
        ("1198.12", "120.00", True), ("450.00", "0.00", True), ("1100.00", "21.88", True)]
    k = _key()
    r = await edit(client, h, s, key=k, due_date=DUE, **change)
    assert r.status_code == 200, r.text
    e = r.json()
    # The saved bill is the preview, to the paisa.
    assert (e["subtotal"], e["bill_discount"], e["bill_total"], e["amount_due"]) == (
        pv["subtotal"], pv["bill_discount"], pv["bill_total"], pv["amount_due"])
    assert [(i["sale_value"], i["discount_amount"], i["line_value"]) for i in e["items"] if i["is_active"]] == [
        (ln["sale_value"], ln["discount_amount"], ln["line_value"]) for ln in pv["lines"]]
    again = await edit(client, h, s, key=k, due_date=DUE, **change)                 # a retry: nothing twice
    assert again.status_code == 200 and again.headers.get("Idempotent-Replayed") == "true"
    assert len([d for d in await details(s["id"])]) == 2
    rec = (await details(s["id"]))[1]
    assert [p["edited"]["sale_value"] for p in rec["price_edits"]] == ["1198.12", "450.00"]
    assert rec["added"][0]["price_edit"]["original"]["sale_value"] == "1168.12"
    assert (await asset(w)) == before
    # Nothing new: refused; an unknown or removed line: refused.
    same = await edit(client, h, e, reprice=[{"product_id": w, "sale_mc": "20"}])
    assert same.status_code == 422 and "No changes" in same.text
    gone = await edit(client, h, e, remove_product_ids=[pc], reprice=[{"product_id": pc, "sale_value": "400"}],
                      settlement="credit")
    assert gone.status_code == 422 and "not on this bill" in gone.text
    # Cancelled afterwards: every piece comes back as it was, the money refunded.
    x = await cancel(client, h, s["id"], items_returned=True, settlement="credit")
    assert x.status_code == 200, x.text
    assert await asset(w) == (*before[:-1], "in_stock")


async def test_an_entered_sale_value_stays_exact_when_its_mc_is_rounded(client, admin_token):
    """Owner 2026-12-24 check 1: Sale Value 1,200 on metal 1,078.12, 6 g, /gm keeps MC 121.88 exactly although the Sale
    MC kept is 20.31 /gm (20.31 x 6 = 121.86). Sending the shown figures back, editing something else, the invoice, the
    profit report and cancellation all keep 1,200.00 / 121.88."""
    from tests.test_reports import get as report
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    w = (await weight_pieces(client, h, c))[0]
    pc = await piece_piece(client, h, c)
    before_pl = await report(client, h, "profit-loss")
    s = await saved(client, h, bill(cust, [], lines=[{"product_id": w, "sale_value": "1200"}, {"product_id": pc}],
                                    payments=[{"mode": "Cash", "amount": "1648.50"}]))
    kept = ("20.31", "121.88", "1200.00", "1200.00")
    figures = lambda b: (line(b)["sale_mc"], line(b)["mc_value"], line(b)["sale_value"], line(b)["line_value"])  # noqa: E731
    assert figures(s) == kept and line(s)["markup"] == "64.68"
    # The rounded Sale MC shown, or the Sale Value, sent back: no change.
    for same in ({"sale_mc": "20.31"}, {"sale_value": "1200.00"}):
        pv = await preview(client, h, s, reprice=[{"product_id": w, **same}])
        assert (pv["lines"][0]["mc_value"], pv["lines"][0]["sale_value"], pv["lines"][0]["repriced"]) == (
            "121.88", "1200.00", False)
        r = await edit(client, h, s, reprice=[{"product_id": w, **same}])
        assert r.status_code == 422 and "No changes" in r.text
    # Another line re-priced: this one keeps its figures to the paisa.
    r = await edit(client, h, s, reprice=[{"product_id": w, "sale_mc": "20.31"}, {"product_id": pc, "sale_value": "450"}],
                   due_date=DUE)
    assert r.status_code == 200, r.text
    e = r.json()
    assert figures(e) == kept and [p["tag"] for p in (await details(s["id"]))[1]["price_edits"]] == [line(e, 1)["tag_number"]]
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert (inv["lines"][0]["sale_mc"], inv["lines"][0]["mc_value"], inv["lines"][0]["sale_value"]) == kept[:3]
    after_pl = await report(client, h, "profit-loss")
    assert D(after_pl["net_sales"]) - D(before_pl["net_sales"]) == D(e["taxable_value"]) == D("1650.00")
    x = await cancel(client, h, s["id"], items_returned=True, settlement="refund",
                     refunds=[{"mode": "Cash", "amount": "1648.50"}])
    assert x.status_code == 200, x.text
    assert figures(x.json()) == kept
