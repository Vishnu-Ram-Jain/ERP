"""Sales core (Stage 3, owner approval 2026-12-11).

Saving a bill prices every line on the server (fixed Sale Rate / Sale Piece Price, or
calculated from the header Silver Rate), applies one discount mode, takes GST from the Tax
Master, deducts the exchange, records payments and posts the unpaid balance (customer ledger
or dealer ledger), and moves each piece in_stock -> sold, all in one transaction. A bill can
be cancelled even after delivery: the same pieces come back unchanged, the ledger entries are
reversed and the money paid is refunded or kept as credit.
"""
import datetime as dt
from app.common.dates import business_today
import re
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.modules.sales import pricing
from tests import _employee
from tests.test_inventory_edit import _edit, _user
from tests.test_purchase_transaction_type import _ctx, _h, gm_line, piece_line
from tests.test_tagging_phase3 import _body, _posted, _stored, _tag

pytestmark = pytest.mark.asyncio

D = Decimal
SILVER_RATE = "185"


# ------------------------------------------------------------------ helpers
def _key() -> str:
    return f"sale-{uuid.uuid4().hex}"


async def _db(fn):
    from app.core.database import AsyncSessionLocal
    async with AsyncSessionLocal() as s:
        out = await fn(s)
        await s.commit()
        return out


async def _set(pid, **values):
    from app.modules.inventory.models import Product
    await _db(lambda s: s.execute(update(Product).where(Product.id == pid).values(**values)))


async def _purity_id(value: str) -> int:
    from app.modules.metal_rates.models import Purity
    from app.modules.product_types.models import ProductType

    async def q(s):
        return (await s.execute(select(Purity.id).join(ProductType, Purity.product_type_id == ProductType.id)
                                .where(ProductType.name == "Silver", Purity.value == D(value)))).scalar_one()
    return await _db(q)


async def silver_hsn() -> str:
    """The HSN the rule picks for Silver (decision 10): other tests may add HSN codes. The test pieces'
    category has no code of its own."""
    from types import SimpleNamespace
    from app.modules.hsn_codes.service import for_pieces
    from app.modules.product_types.models import ProductType

    async def q(s):
        tid = (await s.execute(select(ProductType.id).where(ProductType.name == "Silver"))).scalar_one()
        return (await for_pieces(s, [SimpleNamespace(id=1, product_type_id=tid, category_id=None)]))[1]
    return await _db(q)


async def weight_pieces(client, h, c, n=1, **fields):
    """n tagged weight pieces, set to the design's example unless overridden: net 6.000 g,
    purity 92.5, Sale Wastage 0.3 g (/pcs: the 5 % of the design, as extra weight; a % Sale Wastage
    is purity points since ERP-DEV-068), Sale MC 15 /gm, Sale Rate 0 (priced at sale)."""
    p = await _posted(client, h, c, [gm_line(c, pcs=n, gross=str(6 * n))])
    r = await _tag(client, h, _body(p, [{"gross_wt": "6", "sale_mc": "15"} for _ in range(n)]))
    assert r.status_code == 201, r.text
    ids = [x["id"] for x in r.json()["created"]]
    values = dict(gross_wt=D("6"), less_wt=D("0"), net_wt=D("6"), purity_id=await _purity_id("92.5"),
                  sale_wastage=D("0.3"), sale_wastage_type="/pcs", sale_mc=D("15"), sale_mc_type="/gm", sale_price=D("0"),
                  purchase_value=D("1135.32"))
    values.update(fields)
    for pid in ids:
        await _set(pid, **values)
    return ids


async def piece_piece(client, h, c, price="500", purchase_value="350"):
    p = await _posted(client, h, c, [piece_line(c, pcs=1, rate="350")])
    r = await _tag(client, h, {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"],
                               "quantity": 1, "sale_price": price})
    assert r.status_code == 201, r.text
    pid = r.json()["created"][0]["id"]
    await _set(pid, purchase_value=D(purchase_value))
    return pid


async def customer(client, h, **kw):
    mobile = "9" + str(uuid.uuid4().int)[:9]
    r = await client.post("/api/customers", headers=h, json={
        "name": kw.pop("name", "Sale Customer"), "mobile": mobile, "pincode": "500089", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def exchange_row(**kw):
    return {"gross_wt": "10", "less_wt": "0.5", "purity_pct": "80", **kw}


DUE = (business_today() + dt.timedelta(days=30)).isoformat()


def bill(party_id, product_ids, party="customer", **kw):
    """A bill body; ``due_date`` is today + 30 days unless given (used only when something is due)."""
    body = {"party_type": party, f"{party}_id": party_id, "silver_rate": SILVER_RATE, "employee_id": _employee.ID,
            "lines": [{"product_id": pid} for pid in product_ids], "due_date": DUE}
    body.update(kw)
    return body


async def save(client, h, body, key=None):
    return await client.post("/api/sales", headers={**h, "Idempotency-Key": key or _key()}, json=body)


async def saved(client, h, body):
    r = await save(client, h, body)
    assert r.status_code == 201, r.text
    return r.json()


async def cancel(client, h, sale_id, key=None, **kw):
    body = {"reason": "Customer changed mind", **kw}
    return await client.post(f"/api/sales/{sale_id}/cancel", headers={**h, "Idempotency-Key": key or _key()},
                             json=body)


async def balance(client, h, customer_id):
    r = await client.get(f"/api/sales/customer-balance/{customer_id}", headers=h)
    assert r.status_code == 200, r.text
    return D(r.json()["balance"])


async def example(client, h, **kw):
    c = await _ctx(client, h)
    w = (await weight_pieces(client, h, c))[0]
    pc = await piece_piece(client, h, c)
    cust = await customer(client, h)
    return c, w, pc, cust


# ------------------------------------------------------------------ pricing rules (no database)
async def test_the_design_worked_example_to_the_paisa():
    # The 5 % wastage of the design as weight (/pcs 0.3 g): the figures of the design.
    line = pricing.price_line(pricing.PieceInput("T", None, D("0"), D("92.5"), D("6"), D("0.3"), "/pcs", D("15"),
                                                 "/gm"), D("185"))
    assert (line.line_rate, line.wastage_wt, line.metal_value, line.mc_value, line.sale_value) == (
        D("171.13"), D("0.300"), D("1078.12"), D("90.00"), D("1168.12"))
    rates = pricing.TaxRates(D("1.5"), D("1.5"), D("0"))
    ex = pricing.exchange_row(D("10"), D("0.5"), D("80"), pricing.default_exchange_rate(D("185"), D("80")))
    assert (ex.rate, ex.net_wt, ex.pure_wt, ex.value) == (D("148.00"), D("9.500"), D("7.600"), D("1406.00"))
    t = pricing.totals([D("1168.12"), D("500")], [D("0"), D("0")], mode="percent", rates=rates,
                       discount_pct=D("2"), exchange_value=ex.value)
    assert (t.subtotal, t.bill_discount, t.taxable, t.cgst, t.sgst, t.bill_total, t.net_payable) == (
        D("1668.12"), D("33.36"), D("1634.76"), D("24.52"), D("24.52"), D("1683.80"), D("277.80"))


async def test_fixed_price_is_the_whole_sale_value():
    line = pricing.price_line(pricing.PieceInput("T", None, D("1500"), D("92.5"), D("6"), D("5"), "%", D("15"),
                                                 "/gm"), None)
    assert (line.pricing, line.sale_value, line.mc_value, line.wastage_wt) == ("fixed", D("1500.00"), 0, 0)


@pytest.mark.parametrize("wastage_type,mc_type,wastage_wt,mc_value", [
    ("/gm", "/pcs", D("0.600"), D("15.00")),     # 6 x 0.1 g; flat MC
    ("/pcs", "%", D("0.250"), D("106.96")),      # 0.25 g; 10 % of metal 6.250 x 171.13 = 1,069.56
])
async def test_wastage_and_sale_mc_units(wastage_type, mc_type, wastage_wt, mc_value):
    wastage = {"/gm": D("0.1"), "/pcs": D("0.25")}[wastage_type]
    mc = {"/pcs": D("15"), "%": D("10")}[mc_type]
    line = pricing.price_line(pricing.PieceInput("T", None, D("0"), D("92.5"), D("6"), wastage, wastage_type, mc,
                                                 mc_type), D("185"))
    assert (line.wastage_wt, line.mc_value) == (wastage_wt, mc_value)
    assert line.metal_value == pricing.money((D("6") + wastage_wt) * D("171.13"))


async def test_final_amount_always_ends_exactly_at_the_amount():
    """A sweep of Final Amounts, intra- and inter-state: Taxable + GST = F to the paisa and
    CGST = SGST, with no round off."""
    for rates in (pricing.TaxRates(D("1.5"), D("1.5"), D("0")), pricing.TaxRates(D("0"), D("0"), D("3"))):
        cap = pricing.max_final_amount(D("1668.12"), rates)
        for f in [D(cents) / 100 for cents in range(1, int(cap * 100), 137)] + [cap]:
            t = pricing.totals([D("1668.12")], [D("0")], mode="final", rates=rates, final_amount=f)
            assert t.taxable + t.cgst + t.sgst + t.igst == f == t.bill_total
            assert t.cgst == t.sgst and t.bill_discount >= 0


async def test_final_amount_cannot_add_a_surcharge():
    rates = pricing.TaxRates(D("1.5"), D("1.5"), D("0"))
    cap = pricing.max_final_amount(D("1668.12"), rates)
    assert cap == D("1718.16")
    pricing.totals([D("1668.12")], [D("0")], mode="final", rates=rates, final_amount=cap)
    with pytest.raises(pricing.PricingError):
        pricing.totals([D("1668.12")], [D("0")], mode="final", rates=rates, final_amount=cap + D("0.01"))


async def test_markup_is_not_available_without_a_cost():
    assert pricing.markup(D("1168.12"), D("1135.32")) == (D("32.80"), D("2.89"))
    assert pricing.markup(D("500"), None) == (None, None)
    assert pricing.markup(D("500"), D("0")) == (None, None)


# ------------------------------------------------------------------ saving a bill
@pytest.mark.parametrize("discount,expected", [
    ({"discount_mode": "percent", "discount_pct": "2"},
     dict(bill_discount="33.36", taxable_value="1634.76", cgst="24.52", bill_total="1683.80", net_payable="277.80")),
    ({"discount_mode": "final", "final_amount": "1650"},
     dict(bill_discount="66.18", taxable_value="1601.94", cgst="24.03", bill_total="1650.00", net_payable="244.00")),
    ({"discount_mode": "line"},
     dict(line_discount="58.41", taxable_value="1609.71", cgst="24.15", bill_total="1658.01", net_payable="252.01")),
])
async def test_worked_example_bills(client, admin_token, discount, expected):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    body = bill(cust, [w, pc], exchange=[exchange_row()], payments=[{"mode": "UPI", "amount": "200"}], **discount)
    if discount["discount_mode"] == "line":
        body["lines"][0].update(discount_type="pct", discount_value="5")
        body["lines"][1].update(discount_type="amount", discount_value="0")
    s = await saved(client, h, body)
    assert re.fullmatch(r"S\d{4}-\d{5}", s["bill_no"]), s["bill_no"]
    assert s["subtotal"] == "1668.12" and s["exchange_value"] == "1406.00"
    for k, v in expected.items():
        assert s[k] == v, (k, s[k], v)
    assert s["cgst"] == s["sgst"] and s["igst"] == "0.00"
    due = D(s["net_payable"]) - D("200")
    assert (s["amount_paid"], D(s["amount_due"]), s["payment_status"]) == ("200.00", due, "partly_paid")
    assert [i["sale_value"] for i in s["items"]] == ["1168.12", "500.00"]
    assert [i["pricing"] for i in s["items"]] == ["calculated", "fixed"]
    assert s["items"][0]["hsn_code"] == await silver_hsn()
    assert [t["label"] for t in s["taxes"]] == ["CGST - 1.5 (Sale)", "SGST - 1.5 (Sale)"]
    assert (await _stored(w)).status == "sold" and (await _stored(pc)).status == "sold"
    assert await balance(client, h, cust) == -due
    assert s["exchange"][0]["status"] == "received" and s["exchange"][0]["pure_wt"] == "7.600"


async def test_inter_state_uses_igst(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    s = await saved(client, h, bill(cust, [w, pc], supply="inter"))
    assert (s["igst"], s["cgst"], s["igst_rate"]) == ("50.04", "0.00", "3.000")
    assert s["bill_total"] == "1718.16" and s["payment_status"] == "unpaid"


async def test_bill_numbers_follow_the_financial_year_and_never_repeat(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    s1 = await saved(client, h, bill(cust, [a], bill_date="2026-03-31"))
    s2 = await saved(client, h, bill(cust, [b], bill_date="2026-04-01"))
    assert s1["bill_no"].startswith("S2526-") and s2["bill_no"].startswith("S2627-")
    nos = [int(x["bill_no"].split("-")[1]) for x in (await client.get(
        "/api/sales?page_size=2000&bill_no=S2627-", headers=h)).json()["items"]]
    assert len(nos) == len(set(nos))


async def test_a_piece_cannot_be_sold_twice(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    r = await save(client, h, bill(cust, [a, a]))
    assert r.status_code == 422 and "more than once" in r.json()["message"]
    first = await saved(client, h, bill(cust, [a]))
    r = await save(client, h, bill(cust, [a, b]))
    assert r.status_code == 422 and first["bill_no"] in r.json()["message"], r.text
    assert (await _stored(b)).status == "in_stock"           # nothing of the refused bill was saved
    r = await client.get(f"/api/sales/sellable?tag={(await _stored(a)).tag_number}", headers=h)
    assert r.status_code == 409 and "already sold" in r.json()["message"]


async def test_sellable_lookup_and_voided_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    tag = (await _stored(a)).tag_number
    r = await client.get(f"/api/sales/sellable?tag={tag.lower()}", headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["pricing"], r.json()["hsn_code"], r.json()["purchase_value"]) == ("calculated", await silver_hsn(), "1135.32")
    assert (await client.delete(f"/api/inventory/{b}?reason=Tagged twice", headers=h)).status_code == 204
    r = await client.get(f"/api/sales/sellable?tag={(await _stored(b)).tag_number}", headers=h)
    assert r.status_code == 409 and "voided" in r.json()["message"]
    assert (await client.get("/api/sales/sellable?tag=NO-SUCH-TAG", headers=h)).status_code == 404


async def test_idempotency_key(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    key = _key()
    assert (await save(client, h, {"party_type": "customer", "customer_id": cust, "lines": [{"product_id": a}]},
                       key="short")).status_code == 422
    first = await save(client, h, bill(cust, [a]), key=key)
    again = await save(client, h, bill(cust, [a]), key=key)
    assert first.status_code == 201 and again.status_code == 201
    assert again.json()["id"] == first.json()["id"] and again.headers["Idempotent-Replayed"] == "true"
    other = await save(client, h, bill(cust, [b]), key=key)
    assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"
    assert (await client.post("/api/sales", headers=h, json=bill(cust, [b]))).status_code == 422


async def test_one_discount_mode_per_bill(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    body = bill(cust, [w, pc], discount_mode="percent", discount_pct="2")
    body["lines"][0].update(discount_type="pct", discount_value="5")
    r = await save(client, h, body)
    assert r.status_code == 422 and "cannot be used together" in r.json()["message"]
    body = bill(cust, [w, pc], discount_mode="line")
    body["lines"][0].update(discount_type="pct", discount_value="5")
    r = await save(client, h, body)
    assert r.status_code == 422 and "every line" in r.json()["message"]
    body["lines"][1].update(discount_type="amount", discount_value="600")
    r = await save(client, h, body)
    assert r.status_code == 422 and "more than the Sale Value" in r.json()["message"]
    r = await save(client, h, bill(cust, [w, pc], discount_mode="final", final_amount="1718.17"))
    assert r.status_code == 422 and "can only give a discount" in r.json()["message"]


async def test_silver_rate_is_the_bill_dates_rate_never_an_older_one(client, admin_token):
    from app.modules.metal_rates.models import DailyRate
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    body = bill(cust, [a], bill_date="2026-05-02")
    body.pop("silver_rate")
    r = await save(client, h, body)
    assert r.status_code == 422 and "no 99.9 rate is set for 02-05-2026" in r.json()["message"], r.text
    pid = await _purity_id("99.9")
    await _db(lambda s: s.execute(DailyRate.__table__.insert().values(
        purity_id=pid, rate_date=__import__("datetime").date(2026, 5, 2), rate_per_gram=D("185"), unit="1/gm")))
    s = await saved(client, h, body)
    assert (s["silver_rate"], s["items"][0]["sale_value"]) == ("185.00", "1168.12")
    # A fixed-price bill needs no rate.
    await _set(b, sale_price=D("900"))
    body = bill(cust, [b], bill_date="2026-05-03")
    body.pop("silver_rate")
    assert (await saved(client, h, body))["silver_rate"] is None


async def test_tax_master_rows_are_required_and_copied(client, admin_token):
    from app.modules.taxes.models import Tax
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    await _db(lambda s: s.execute(update(Tax).where(Tax.label == "CGST - 1.5 (Sale)").values(is_active=False)))
    try:
        r = await save(client, h, bill(cust, [w]))
        assert r.status_code == 422 and "Tax Master" in r.json()["message"] and "CGST" in r.json()["message"]
    finally:
        await _db(lambda s: s.execute(update(Tax).where(Tax.label == "CGST - 1.5 (Sale)").values(is_active=True)))
    s = await saved(client, h, bill(cust, [w]))
    await _db(lambda s: s.execute(update(Tax).where(Tax.label == "CGST - 1.5 (Sale)").values(rate=D("2"))))
    try:
        again = (await client.get(f"/api/sales/{s['id']}", headers=h)).json()
        assert (again["cgst_rate"], again["cgst"]) == ("1.500", s["cgst"])   # the bill keeps its copy
    finally:
        await _db(lambda s: s.execute(update(Tax).where(Tax.label == "CGST - 1.5 (Sale)").values(rate=D("1.5"))))


async def test_b2b_needs_a_valid_gstin_and_prefills_the_customers(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    assert (await client.post("/api/customers", headers=h, json={
        "name": "Bad GST", "mobile": "9" + str(uuid.uuid4().int)[:9], "pincode": "500089",
        "gstin": "12345"})).status_code == 422
    plain = await customer(client, h)
    r = await save(client, h, bill(plain, [a], b2b=True))
    assert r.status_code == 422 and "GSTIN" in r.json()["message"]
    assert (await save(client, h, bill(plain, [a], b2b=True, buyer_gstin="36ABCDE1234F1Z"))).status_code == 422
    gst = await customer(client, h, gstin="36abcde1234f1z1")
    s = await saved(client, h, bill(gst, [a], b2b=True))
    assert (s["b2b"], s["buyer_gstin"]) == (True, "36ABCDE1234F1Z1")


# ------------------------------------------------------------------ payments and balances
async def test_payment_rules(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    base = bill(cust, [w, pc], discount_mode="percent", discount_pct="2")     # bill total 1,683.80
    for payments, text in (
        ([{"mode": "Cash", "amount": "10"}, {"mode": "Cash", "amount": "5"}], "entered twice"),
        ([{"mode": "Gold coins", "amount": "10"}], "Choose a payment mode"),
        ([{"mode": "Cash", "amount": "1683.81"}], "more than the Net Payable"),
        ([{"mode": "Customer Balance", "amount": "1"}], "only 0.00 of credit"),
    ):
        r = await save(client, h, {**base, "payments": payments})
        assert r.status_code == 422 and text in r.json()["message"], (text, r.text)
    s = await saved(client, h, {**base, "payments": [{"mode": "Cash", "amount": "1000"},
                                                     {"mode": "Cheque", "amount": "683.80", "reference": "CHQ 1"}]})
    assert (s["payment_status"], s["amount_due"]) == ("paid", "0.00")
    assert await balance(client, h, cust) == 0          # fully paid: nothing posted


async def test_exchange_excess_becomes_credit_and_can_be_spent(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    await _set(a, sale_price=D("1000"))
    cust = await customer(client, h)
    # Bill total 1,030.00; exchange 9.5 g x 148 = 1,406.00 -> 376.00 credit, nothing payable.
    r = await save(client, h, bill(cust, [a], exchange=[exchange_row()], payments=[{"mode": "Cash", "amount": "1"}]))
    assert r.status_code == 422 and "Nothing is payable" in r.json()["message"]
    s = await saved(client, h, bill(cust, [a], exchange=[exchange_row()]))
    assert (s["net_payable"], s["exchange_excess"], s["payment_status"]) == ("0.00", "376.00", "paid")
    assert await balance(client, h, cust) == D("376.00")
    # Spend 300 of it on the next bill (bill total 1,203.16).
    s2 = await saved(client, h, bill(cust, [b], payments=[{"mode": "Customer Balance", "amount": "300"},
                                                          {"mode": "UPI", "amount": "500"}]))
    assert (s2["credit_used"], s2["amount_paid"], s2["amount_due"]) == ("300.00", "500.00", "403.16")
    assert await balance(client, h, cust) == D("376.00") - D("300") - D("403.16")
    hist = (await client.get(f"/api/sales/customer-balance/{cust}/history", headers=h)).json()
    assert [e["operation"] for e in hist["entries"]] == ["exchange_credit", "sale_due", "credit_used"]
    assert hist["entries"][-1]["running_balance"] == hist["balance"]
    # The first bill's credit has been spent: cancelling it is blocked.
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True)
    assert r.status_code == 409 and "already been spent" in r.json()["message"], r.text


async def test_exchange_excess_paid_out_in_cash(client, admin_token):
    """Owner 2026-12-12: the excess may be paid out now instead of credited; it posts no
    ledger entry, and cancelling needs it paid back (recorded)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    (a,) = await weight_pieces(client, h, c)
    await _set(a, sale_price=D("1000"))
    cust = await customer(client, h)
    r = await save(client, h, bill(cust, [a], exchange=[exchange_row()], excess_settlement="cash",
                                   excess_payout_mode="Debit Card"))
    assert r.status_code == 422 and "excess_payout_mode" in r.json()["details"]["field_errors"]
    s = await saved(client, h, bill(cust, [a], exchange=[exchange_row()], excess_settlement="cash",
                                    excess_payout_mode="UPI"))
    assert (s["exchange_excess"], s["excess_settlement"], s["excess_payout_mode"]) == ("376.00", "cash", "UPI")
    assert [(p["kind"], p["mode"], p["amount"]) for p in s["payments"]] == [("payout", "UPI", "376.00")]
    assert await balance(client, h, cust) == 0
    fin = (await client.get(f"/api/customers/{cust}", headers=h)).json()
    assert (fin["txn_value"], fin["credit_value"]) == ("-376.00", "0")
    prev = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert (prev["excess_paid_out"], prev["excess_payout_mode"]) == ("376.00", "UPI")
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True)
    assert r.status_code == 422 and "payout_returned" in r.json()["details"]["field_errors"]
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True, payout_returned=True)
    assert r.status_code == 200, r.text
    kinds = [(p["kind"], p["amount"]) for p in r.json()["payments"]]
    assert kinds == [("payout", "376.00"), ("paid_back", "376.00")]
    assert await balance(client, h, cust) == 0
    assert (await client.get(f"/api/customers/{cust}", headers=h)).json()["txn_value"] == "0.00"


async def test_a_due_amount_needs_a_due_date(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    body = bill(cust, [a], payments=[{"mode": "Cash", "amount": "100"}])
    body.pop("due_date")
    r = await save(client, h, body)
    assert r.status_code == 422 and "due_date" in r.json()["details"]["field_errors"]
    r = await save(client, h, {**body, "due_date": (business_today() - dt.timedelta(days=1)).isoformat()})
    assert r.status_code == 422 and "before the bill date" in r.json()["details"]["field_errors"]["due_date"]
    s = await saved(client, h, {**body, "due_date": DUE})
    assert s["due_date"] == DUE
    assert (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]["due_date"] == DUE
    rows = (await client.get(f"/api/sales?customer_id={cust}", headers=h)).json()["items"]
    assert rows[0]["due_date"] == DUE
    # Nothing due: no due date is kept.
    full = await saved(client, h, bill(cust, [b], payments=[{"mode": "Cash", "amount": "1203.16"}]))
    assert (full["amount_due"], full["due_date"]) == ("0.00", None)


async def test_customer_financials_follow_sales_and_cancellations(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)

    async def fin():
        d = (await client.get(f"/api/customers/{cust}", headers=h)).json()
        return {k: d[k] for k in ("no_of_sales", "sales_value", "last_purchase_date", "txn_value",
                                  "credit_value", "debit_value", "last_visit_date")}
    assert (await fin())["no_of_sales"] == 0
    s1 = await saved(client, h, bill(cust, [a], payments=[{"mode": "Cash", "amount": "1000"}]))
    s2 = await saved(client, h, bill(cust, [b], payments=[{"mode": "UPI", "amount": "1203.16"}]))
    today = business_today().isoformat()
    assert await fin() == {"no_of_sales": 2, "sales_value": "2406.32", "last_purchase_date": today,
                           "txn_value": "2203.16", "credit_value": "0", "debit_value": "203.16",
                           "last_visit_date": None}
    row = next(r for r in (await client.get("/api/customers?page_size=500", headers=h)).json()["items"]
               if r["id"] == cust)
    assert (row["no_of_sales"], row["debit_value"]) == (2, "203.16")
    r = await cancel(client, h, s1["id"], items_returned=True, settlement="refund",
                     refunds=[{"mode": "Cash", "amount": "1000"}])
    assert r.status_code == 200, r.text
    assert await fin() == {"no_of_sales": 1, "sales_value": "1203.16", "last_purchase_date": today,
                           "txn_value": "1203.16", "credit_value": "0", "debit_value": "0",
                           "last_visit_date": None}
    r = await cancel(client, h, s2["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    f = await fin()
    assert (f["no_of_sales"], f["sales_value"], f["txn_value"], f["credit_value"]) == (0, "0", "1203.16", "1203.16")


async def test_dealer_bill_posts_to_the_dealer_ledger(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a = (await weight_pieces(client, h, c))[0]
    before = (await client.get(f"/api/dealer-transactions/outstanding?dealer_id={c['dealer']}", headers=h)).json()
    r = await save(client, h, bill(c["dealer"], [a], party="dealer",
                                   payments=[{"mode": "Customer Balance", "amount": "1"}]))
    assert r.status_code == 422 and "only on customer bills" in r.json()["message"]
    s = await saved(client, h, bill(c["dealer"], [a], party="dealer", payments=[{"mode": "Cash", "amount": "203.16"}]))
    assert (s["party_type"], s["amount_due"]) == ("dealer", "1000.00")
    after = (await client.get(f"/api/dealer-transactions/outstanding?dealer_id={c['dealer']}", headers=h)).json()
    assert D(after["balance_value"]) == D(before["balance_value"]) - D("1000.00")
    assert D(after["balance_metal"]) == D(before["balance_metal"])
    # Stage 5 (ERP-DEV-042) supersedes "the outstanding rows are unchanged": the purchase and
    # opening rows are unchanged, and the bill's amount due is now one more row (a Debit a
    # Receive can settle).
    assert [r for r in after["rows"] if r["target"] != "sale"] == [r for r in before["rows"] if r["target"] != "sale"]
    new = [r for r in after["rows"] if r not in before["rows"]]
    assert len(new) == 1 and new[0]["target"] == "sale" and new[0]["sale_id"] == s["id"]
    assert (new[0]["ref"], new[0]["net_payable"], new[0]["paid"]) == (s["bill_no"], "1203.16", "203.16")
    assert (D(new[0]["original_value"]), D(new[0]["settled_value"]), D(new[0]["remaining_value"]),
            D(new[0]["remaining_metal"])) == (D("-1000.00"), 0, D("-1000.00"), 0)


# ------------------------------------------------------------------ cancellation
async def _snapshot(pid):
    p = await _stored(pid)
    skip = {"status", "updated_at", "updated_by"}
    return {k: getattr(p, k) for k in p.__table__.columns.keys() if k not in skip}


async def test_cancel_after_delivery_restores_the_same_pieces_and_refunds(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    snap = {pid: await _snapshot(pid) for pid in (w, pc)}
    body = bill(cust, [w, pc], discount_mode="percent", discount_pct="2", exchange=[exchange_row()],
                payments=[{"mode": "UPI", "amount": "200"}])
    body["lines"][1]["delivered"] = False
    s = await saved(client, h, body)
    assert s["delivery_status"] == "partly_delivered"
    prev = (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=h)).json()
    assert (prev["can_cancel"], prev["any_delivered"], prev["money_paid"], prev["needs_settlement"]) == (
        True, True, "200.00", True)
    r = await cancel(client, h, s["id"], settlement="refund", refunds=[{"mode": "UPI", "amount": "200"}],
                     old_silver_returned=True)
    assert r.status_code == 422 and "physically back" in r.json()["message"]
    r = await cancel(client, h, s["id"], settlement="refund", refunds=[{"mode": "UPI", "amount": "150"}],
                     items_returned=True, old_silver_returned=True)
    assert r.status_code == 422 and "add up to the money paid, 200.00" in r.json()["message"]
    key = _key()
    r = await cancel(client, h, s["id"], key=key, settlement="refund", refunds=[{"mode": "UPI", "amount": "200"}],
                     items_returned=True, old_silver_returned=True)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["cancel_settlement"], out["delivery_status"]) == ("cancelled", "refund", "partly_delivered")
    assert out["exchange"][0]["status"] == "cancelled"
    assert out["items"][0]["delivered"] is True and out["items"][0]["is_active"] is False   # history kept
    assert [p["kind"] for p in out["payments"]] == ["payment", "refund"]
    for pid in (w, pc):
        assert (await _stored(pid)).status == "in_stock"
        assert await _snapshot(pid) == snap[pid]                       # the same asset, unchanged
    assert await balance(client, h, cust) == 0
    again = await cancel(client, h, s["id"], key=key, settlement="refund", refunds=[{"mode": "UPI", "amount": "200"}],
                         items_returned=True, old_silver_returned=True)
    assert again.status_code == 200 and again.headers["Idempotent-Replayed"] == "true"
    r = await cancel(client, h, s["id"], items_returned=True, old_silver_returned=True, settlement="credit")
    assert r.status_code == 409 and "already cancelled" in r.json()["message"]
    # The restored pieces can be sold again on a new bill.
    s2 = await saved(client, h, bill(cust, [w, pc]))
    assert s2["status"] == "active"
    listed = (await client.get(f"/api/sales?customer_id={cust}", headers=h)).json()
    assert listed["summary"]["count"] == 1 and listed["summary"]["bill_total"] == s2["bill_total"]


async def test_cancel_keeping_the_money_as_credit(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [a], payments=[{"mode": "Cash", "amount": "1000"}]))
    assert await balance(client, h, cust) == D("-203.16")
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 422 and "refund it or keep it as credit" in r.json()["message"]
    r = await cancel(client, h, s["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    assert await balance(client, h, cust) == D("1000.00")
    # A dealer bill keeps it as a dealer-ledger credit.
    before = D((await client.get(f"/api/dealer-transactions/outstanding?dealer_id={c['dealer']}",
                                 headers=h)).json()["balance_value"])
    d = await saved(client, h, bill(c["dealer"], [b], party="dealer", payments=[{"mode": "Cash", "amount": "3.16"}]))
    r = await cancel(client, h, d["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    after = D((await client.get(f"/api/dealer-transactions/outstanding?dealer_id={c['dealer']}",
                                headers=h)).json()["balance_value"])
    assert after == before + D("3.16")


async def test_sold_pieces_are_frozen(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="6")])
    r = await _tag(client, h, _body(p, [{"gross_wt": "6", "sale_mc": "15"}]))
    pid = r.json()["created"][0]["id"]
    await _set(pid, sale_price=D("900"))
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [pid]))
    r = await _edit(client, h, pid, sale_mc="30")
    assert r.status_code == 409 and "is 'sold' and cannot be edited" in r.json()["message"], r.text
    r = await client.delete(f"/api/inventory/{pid}?reason=Tagged twice", headers=h)
    assert r.status_code == 409 and "is 'sold' and cannot be voided" in r.json()["message"], r.text
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Wrong entry"})
    assert r.status_code == 409 and "no longer in stock" in r.json()["message"]
    assert (await _stored(pid)).status == "sold"
    sold = (await client.get("/api/inventory", headers=h, params={"status": "sold", "page_size": 500})).json()["items"]
    assert pid in [x["id"] for x in sold]
    in_stock = (await client.get("/api/inventory", headers=h, params={"page_size": 500})).json()["items"]
    assert pid not in [x["id"] for x in in_stock]


# ------------------------------------------------------------------ cost protection and permissions
def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


async def test_cost_is_only_for_sale_view_cost_and_never_on_the_invoice(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    s = await saved(client, h, bill(cust, [w, pc]))
    assert (s["purchase_value"], s["markup"], s["items"][0]["markup"]) == ("1485.32", "182.80", "32.80")
    clerk = await _user(client, h, ["sale:read", "sale:create", "customer:read"])
    for url in (f"/api/sales/{s['id']}", f"/api/sales?customer_id={cust}"):
        body = (await client.get(url, headers=clerk)).json()
        assert body["cost_visible"] is False
        rows = body.get("items", [])
        assert all(r.get("purchase_value") is None and r.get("markup") is None for r in rows)
    assert (await client.get(f"/api/sales?customer_id={cust}", headers=clerk)).json()["summary"]["markup"] is None
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()
    assert not ({"purchase_value", "markup", "markup_pct", "purchase_rate", "mc", "net_mc"} & _keys(inv))
    assert inv["invoice"]["lines"][0]["amount"] == "1168.12"


async def test_permissions(client, admin_token):
    h = _h(admin_token)
    _, w, pc, cust = await example(client, h)
    reader = await _user(client, h, ["sale:read"])
    r = await save(client, reader, bill(cust, [w]))
    assert r.status_code == 403 and r.json()["code"] == "permission_denied"
    s = await saved(client, h, bill(cust, [w]))
    assert (await client.get(f"/api/sales/{s['id']}", headers=reader)).status_code == 200
    assert (await cancel(client, reader, s["id"], items_returned=True)).status_code == 403
    assert (await client.get(f"/api/sales/{s['id']}/cancel-preview", headers=reader)).status_code == 403
    nobody = await _user(client, h, ["customer:read"])
    assert (await client.get("/api/sales", headers=nobody)).status_code == 403
    assert (await client.get(f"/api/sales/{s['id']}/invoice", headers=nobody)).status_code == 403


# ------------------------------------------------------------------ print settings
async def test_print_settings(client, admin_token):
    h = _h(admin_token)
    cur = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    keys = [c["key"] for c in cur["catalogue"]]
    assert "purchase_value" not in keys and "markup" not in keys and "amount" in keys
    settings = cur["settings"]
    for bad in ({"key": "purchase_value", "heading": "Cost", "visible": True},
                {"key": "amount", "heading": "Amount", "visible": False}):
        r = await client.put("/api/print-settings/sale_invoice", headers=h, json={
            "base_version": cur["version"], "settings": {**settings, "columns": [bad]}})
        assert r.status_code == 422, r.text
    cols = [{**c, "heading": "Item" if c["key"] == "description" else c["heading"]} for c in settings["columns"]]
    cols.reverse()
    new = {**settings, "columns": cols,
           "general": {**settings["general"], "company_name": "Test Silver Shop", "gstin": "36ABCDE1234F1Z1",
                       "paper_size": "A5"}}
    r = await client.put("/api/print-settings/sale_invoice", headers=h, json={"base_version": cur["version"],
                                                                             "settings": new})
    assert r.status_code == 200, r.text
    saved_settings = r.json()
    assert saved_settings["version"] == cur["version"] + 1
    assert saved_settings["settings"]["columns"][0]["key"] == cols[0]["key"]
    stale = await client.put("/api/print-settings/sale_invoice", headers=h, json={"base_version": cur["version"],
                                                                                 "settings": new})
    assert stale.status_code == 409
    clerk = await _user(client, h, ["sale:read"])
    assert (await client.get("/api/print-settings/sale_invoice", headers=clerk)).status_code == 200
    assert (await client.put("/api/print-settings/sale_invoice", headers=clerk, json={
        "base_version": saved_settings["version"], "settings": new})).status_code == 403
    # The seller details are copied onto a new bill.
    _, w, pc, cust = await example(client, h)
    s = await saved(client, h, bill(cust, [w]))
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()
    assert inv["invoice"]["seller"]["name"] == "Test Silver Shop" and inv["settings"]["general"]["paper_size"] == "A4"     # A4 only (owner 2026-12-24)


async def test_two_bills_racing_for_one_piece_sell_it_once(client, admin_token):
    import asyncio
    h = _h(admin_token)
    c = await _ctx(client, h)
    a = (await weight_pieces(client, h, c))[0]
    cust = await customer(client, h)
    r1, r2 = await asyncio.gather(save(client, h, bill(cust, [a])), save(client, h, bill(cust, [a])))
    codes = sorted([r1.status_code, r2.status_code])
    assert codes[0] == 201 and codes[1] in (409, 422, 503), (r1.text, r2.text)
    from app.modules.sales.models import SaleItem
    rows = await _db(lambda s: s.execute(select(SaleItem).where(SaleItem.product_id == a)))
    assert len(rows.scalars().all()) == 1


async def test_sale_context_gives_the_rate_and_the_gst_rates(client, admin_token):
    h = _h(admin_token)
    r = await client.get("/api/sales/context?bill_date=2026-05-09", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["silver_rate"] is None
    assert (body["intra"]["cgst"], body["intra"]["sgst"], body["inter"]["igst"]) == ("1.500", "1.500", "3.000")
    assert body["intra"]["labels"] == ["CGST - 1.5 (Sale)", "SGST - 1.5 (Sale)"] and not body["intra"]["error"]
    reader = await _user(client, h, ["sale:read"])
    assert (await client.get("/api/sales/context", headers=reader)).status_code == 403


# ------------------------------------------------------------------ ERP-DEV-068 purity points (no database)
def _pi(purity, wst, wst_type, mc="15", mc_type="/gm", pw="0", pw_type="%", net="10", price="0", ttype=None):
    return pricing.PieceInput("T", ttype, D(price), D(purity) if purity is not None else None, D(net), D(wst), wst_type,
                              D(mc), mc_type, D(pw), pw_type)


@pytest.mark.parametrize("piece, rate, expected", [
    # The owner's example: Silver Articles 70 + purchase 10 % + Sale 20 % = 100 points.
    (_pi("70", "20", "%", mc="0", pw="10"), "156.50", ("156.50", "0.000", "1565.00", "0.00", "1565.00", "100.000")),
    # No wastage at all: unchanged from before.
    (_pi("92.5", "0", "%", mc="0"), "156.50", ("144.76", "0.000", "1447.60", "0.00", "1447.60", "92.500")),
    # % Sale Wastage only: purity points, never weight too.
    (_pi("92.5", "5", "%"), "185", ("180.38", "0.000", "1803.80", "150.00", "1953.80", "97.500")),
    # /gm Sale Wastage: extra weight at the item's Rate/g (purchase % still adds points).
    (_pi("80", "0.05", "/gm", pw="10"), "150", ("135.00", "0.500", "1417.50", "150.00", "1567.50", "90.000")),
    # /pcs Sale Wastage: weight; a /gm purchase wastage adds nothing.
    (_pi("80", "0.3", "/pcs", pw="0.1", pw_type="/gm"), "150", ("120.00", "0.300", "1236.00", "150.00", "1386.00",
                                                              "80.000")),
    # Sale MC % is a share of the metal value (purity-point metal).
    (_pi("70", "20", "%", mc="10", mc_type="%", pw="10"), "156.50", ("156.50", "0.000", "1565.00", "156.50",
                                                                      "1721.50", "100.000")),
    # Not capped at 100 (no approved rule caps it).
    (_pi("92.5", "10", "%", mc="0", pw="5"), "100", ("107.50", "0.000", "1075.00", "0.00", "1075.00", "107.500")),
])
async def test_purity_point_pricing(piece, rate, expected):
    lp = pricing.price_line(piece, D(rate))
    got = (lp.line_rate, lp.wastage_wt, lp.metal_value, lp.mc_value, lp.sale_value, lp.pricing_purity)
    assert got == tuple(D(x) for x in expected)
    assert lp.pricing == pricing.CALCULATED and lp.silver_rate == D(rate)


async def test_fixed_and_piece_prices_ignore_purity_points():
    fixed = pricing.price_line(_pi("70", "20", "%", pw="10", price="999"), D("156.50"))
    assert (fixed.pricing, fixed.sale_value, fixed.silver_rate, fixed.pricing_purity) == ("fixed", D("999.00"), None, None)
    piece = pricing.price_line(_pi(None, "0", "%", ttype="piece", price="500", net="0"), D("156.50"))
    assert (piece.pricing, piece.sale_value) == ("fixed", D("500.00"))


# ------------------------------------------------------------------ ERP-DEV-074 discount shares (no database)
@pytest.mark.parametrize("total, values, expected", [
    ("133.33", ["1000", "333.33"], ["100.00", "33.33"]),
    ("100.00", ["1000", "500"], ["66.67", "33.33"]),          # Final Amount example
    ("0.02", ["1", "1", "1"], ["0.00", "0.01", "0.01"]),       # remainder on the largest, first of equal ones
    ("0.04", ["1", "1", "1"], ["0.02", "0.01", "0.01"]),
    ("10.00", ["0", "5", "5"], ["0", "5.00", "5.00"]),          # a 0 line gets nothing; never above a line's value
    ("0", ["5", "5"], ["0", "0"]),
])
async def test_bill_discount_shares(total, values, expected):
    shares = pricing.allocate(D(total), [D(v) for v in values])
    assert shares == [D(x) for x in expected]
    assert sum(shares) == D(total)
    assert all(D(0) <= s <= D(v) for s, v in zip(shares, values))
