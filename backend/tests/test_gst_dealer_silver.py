"""Silver given to and received from dealers as two sales (GST Phase 1B, sections 3.9 and 3.9a; worked examples 8, 8a
and 8b). The silver settles and moves the Shop Metal Stock once; the GST is one dealer ledger line; the Metal Invoice
is revised in its month and corrected with a credit or debit note afterwards."""
import asyncio
import datetime as dt
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select, text, update

from app.core.database import engine
from tests.gst_register import OTHER_STATE, SAME_STATE, clock, copy, option, short  # noqa: F401
from tests.test_dealer_ledger import _balance, _dealer
from tests.test_dealer_transactions import URL, _key, _outstanding, _reconciles, _save, cash, metal, opening, purchase
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, gm_line, payload
from tests.test_sales import _db

pytestmark = pytest.mark.asyncio
D = Decimal
REASON = "Weighed again: correction"


@pytest_asyncio.fixture
async def silver(clock):  # noqa: F811
    await option("metal_two_supply", "on", clock.first)
    return clock


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


async def rate(client, h, day, value) -> None:
    r = await client.put("/api/metal-rates/daily", headers=h, json={"rate_date": str(day), "base_rate": str(value)})
    assert r.status_code == 200, r.text


async def dealer_of(client, h, gstin=SAME_STATE, **balance) -> int:
    from app.modules.dealers.models import Dealer
    did = await _dealer(client, h, **balance)
    await set_dealer(did, gstin_number=gstin, gst_reg_type="regular" if gstin else "unregistered",
                     state_code=gstin[:2] if gstin else None, address1="1 Test Street")
    assert Dealer
    return did


async def set_dealer(did, **values) -> None:
    from app.modules.dealers.models import Dealer
    await _db(lambda s: s.execute(update(Dealer).where(Dealer.id == did).values(**values)))


async def stock() -> Decimal:
    async with engine.connect() as c:
        return D(str((await c.execute(text("SELECT balance FROM shop_metal_stock WHERE branch_id = (SELECT min(id) FROM branches)"))).scalar_one()))


async def docs_of(client, h, txn_id) -> list[dict]:
    r = await client.get(f"{URL}/{txn_id}/documents", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def amend(client, h, t, allocations, *, status=200, **kw) -> dict:
    r = await client.put(f"{URL}/{t['id']}", headers=h, json={
        "version": t["version"], "reason": REASON, "allocations": allocations, **kw})
    assert r.status_code == status, r.text
    return r.json()


async def cancel(client, h, t, status=200) -> dict:
    r = await client.post(f"{URL}/{t['id']}/cancel", headers=h, json={"version": t["version"], "reason": REASON})
    assert r.status_code == status, r.text
    return r.json()


async def preview(client, h, body, txn=None) -> dict:
    r = await client.post(f"{URL}/{txn['id']}/gst-preview" if txn else f"{URL}/gst-preview", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def gst_lines(txn_id) -> list[tuple]:
    async with engine.connect() as c:
        return [(o, f"{D(str(v)):.2f}", f"{D(str(m)):.3f}", r is not None) for o, v, m, r in (await c.execute(text(
            "SELECT e.operation, e.value, e.metal, e.reverses_id FROM dealer_ledger_entries e LEFT JOIN dealer_ledger_entries x "
            "ON x.id = e.reverses_id WHERE e.source_type = 'dealer_txn' AND e.source_id = :i AND "
            "(e.operation = 'dt_gst' OR x.operation = 'dt_gst') ORDER BY e.id"), {"i": txn_id})).all()]


def grams(g, **kw):
    return dict(metals=[metal(g, "100")], **kw)


# ------------------------------------------------------------------ silver given: example 8
async def test_dealer_paid_in_silver_the_approved_5150(client, h, silver):
    """Example 8: 500 g at 185 against 7,925.00 and 500.000 g. The silver moves once and leaves 5,150 to pay in money; a
    correction to 400 g leaves 5,705.00 and 100.000 g, in the same month as a revision, later as a Credit Note."""
    await rate(client, h, silver.today, 185)
    did = await dealer_of(client, h, credit_value="7925", credit_metal="500")
    before = await stock()
    row = [opening(metal_by_metal=500)]
    p = await preview(client, h, {"dealer_id": did, "direction": "pay", "allocations": row, **grams(500)})
    assert (p["gst"]["taxable"], p["gst"]["gst"], p["gst"]["open_value"]) == ("92500.00", "2775.00", "0.00")
    assert p["rows"] == [{"ref": "Opening Balance", "value": "2775.00"}]
    assert [(d["kind"], d["taxable"], d["tax"], d["total"]) for d in p["documents"]] == [
        ("invoice", "92500.00", "2775.00", "95275.00")]
    t = await _save(client, h, did, row, **grams(500))
    assert await _balance(client, h, did) == ("5150.00", "0.000") and await stock() == before - 500
    assert t["current"]["gst"]["rate_per_gram"] == "185.00" and t["value_settled"] == "2775.00"
    docs = await docs_of(client, h, t["id"])
    assert short(docs) == [("MI", 1, "issued", "92500.00", "2775.00", "95275.00")] and docs[0]["doc_no"].startswith("MI")
    paper = (await copy(client, h, docs[0]["id"]))["paper"]
    assert (paper["lines"][0]["quantity"], paper["lines"][0]["hsn"], paper["rate_per_gram"], paper["settles"]) == (
        "500.000", "7106", "185.00", ["Opening Balance"])
    assert await gst_lines(t["id"]) == [("dt_gst", "-2775.00", "0.000", False)]
    o = await _outstanding(client, h, did)
    assert _reconciles(o) and [r["remaining_value"] for r in o["rows"]] == ["5150.00"]

    # The same month: revision 2 under the same number; the day's rate is kept although the master changed since.
    await rate(client, h, silver.today, 250)
    t = await amend(client, h, t, [opening(metal_by_metal=400)], **grams(400))
    assert await _balance(client, h, did) == ("5705.00", "100.000") and await stock() == before - 400
    docs2 = await docs_of(client, h, t["id"])
    assert short(docs2) == [("MI", 1, "superseded", "92500.00", "2775.00", "95275.00"),
                            ("MI", 2, "issued", "74000.00", "2220.00", "76220.00")]
    assert {d["doc_no"] for d in docs2} == {docs[0]["doc_no"]}
    assert (await copy(client, h, docs[0]["id"]))["paper"] == paper                       # revision 1 stays as printed
    # A remark is not a tax change.
    t = await amend(client, h, t, [opening(metal_by_metal=400)], remark="Given at the counter", **grams(400))
    assert len(await docs_of(client, h, t["id"])) == 2 and await _balance(client, h, did) == ("5705.00", "100.000")
    await cancel(client, h, t)
    assert await _balance(client, h, did) == ("7925.00", "500.000") and await stock() == before
    assert [d["status"] for d in await docs_of(client, h, t["id"])] == ["superseded", "cancelled"]


async def test_only_who_may_change_dealer_entries_marks_a_metal_invoice_sent(client, h, silver):
    from tests.test_gst_sale_controls import _user
    await rate(client, h, silver.today, 185)
    did = await dealer_of(client, h, credit_metal="10")
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    (doc,) = await docs_of(client, h, t["id"])
    url = f"/api/gst/documents/{doc['id']}/sent"
    assert (await client.post(url, headers=await _user(client, h, ["sale:edit"]))).status_code == 403
    r = await client.post(url, headers=await _user(client, h, ["dealer_transaction:update"]))
    assert r.status_code == 200 and r.json()["to_send"] is False, r.text


async def test_the_same_correction_after_the_month_is_a_credit_note(client, h, silver):
    await rate(client, h, silver.today, 185)
    did = await dealer_of(client, h, credit_value="7925", credit_metal="500")
    before = await stock()
    t = await _save(client, h, did, [opening(metal_by_metal=500)], **grams(500))
    silver.go(1)
    body = {"version": t["version"], "reason": REASON, "allocations": [opening(metal_by_metal=400)], **grams(400)}
    p = await preview(client, h, body, t)
    assert [(d["kind"], d["taxable"], d["tax"]) for d in p["documents"]] == [("credit_note", "18500.00", "555.00")]
    t = await amend(client, h, t, [opening(metal_by_metal=400)], **grams(400))
    assert await _balance(client, h, did) == ("5705.00", "100.000") and await stock() == before - 400
    docs = await docs_of(client, h, t["id"])
    assert short(docs) == [("MI", 1, "issued", "92500.00", "2775.00", "95275.00"),
                           ("CN", 1, "issued", "18500.00", "555.00", "19055.00")]
    assert (docs[1]["reporting_period"], docs[1]["document_date"]) == (silver.period(1), str(silver.today))
    assert (await copy(client, h, docs[1]["id"]))["paper"]["lines"][0]["quantity"] == "100.000"
    # More silver again: a Debit Note against the same invoice. Then cancelled: the rest is credited.
    t = await amend(client, h, t, [opening(metal_by_metal=450)], **grams(450))
    assert short(await docs_of(client, h, t["id"]))[2] == ("DN", 1, "issued", "9250.00", "277.50", "9527.50")
    await cancel(client, h, t)
    docs = await docs_of(client, h, t["id"])
    assert short(docs)[3] == ("CN", 1, "issued", "83250.00", "2497.50", "85747.50")
    assert (await copy(client, h, docs[3]["id"]))["paper"]["lines"][0]["quantity"] == "450.000"
    assert await _balance(client, h, did) == ("7925.00", "500.000") and await stock() == before


async def test_silver_entered_again_after_a_full_credit_gets_a_new_invoice(client, h, silver):
    await rate(client, h, silver.today, 185)
    did = await dealer_of(client, h, credit_value="1000", credit_metal="50")
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    silver.go(1)
    t = await amend(client, h, t, [opening(value_by_money=100)], payments=[cash(100)])
    assert t["current"]["gst"] is None and await _balance(client, h, did) == ("900.00", "50.000")
    t = await amend(client, h, t, [opening(metal_by_metal=20)], **grams(20))
    docs = await docs_of(client, h, t["id"])
    assert short(docs) == [("MI", 1, "issued", "1850.00", "55.50", "1905.50"), ("CN", 1, "issued", "1850.00", "55.50", "1905.50"),
                           ("MI", 1, "issued", "3700.00", "111.00", "3811.00")]
    assert (docs[2]["document_date"], docs[2]["links"][0]["relation"]) == (str(silver.today), "added_to")
    assert await _balance(client, h, did) == ("889.00", "30.000")


# ------------------------------------------------------------------ example 8a
async def test_gst_above_the_money_owed_stays_open_and_is_received(client, h, silver):
    """Example 8a: an old purchase owes 100.000 g and 515; the silver of 190 a gram carries 570 of GST, so the dealer owes
    55, settled with Receive money. The silver entry cannot take that GST back while it is settled."""
    c = await _ctx(client, h)
    did = await dealer_of(client, h)
    old = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=did)))["id"])
    await rate(client, h, silver.today, 190)
    t = await _save(client, h, did, [purchase(old["id"], metal_by_metal="9.25")], **grams("9.25"))
    # 9.250 g x 190 = 1,757.50; GST 26.36 + 26.36 = 52.72 against the 50.00 still owed in money
    assert await _balance(client, h, did) == ("-2.72", "0.000")
    o = await _outstanding(client, h, did)
    number = (await docs_of(client, h, t["id"]))[0]["doc_no"]
    assert _reconciles(o) and [(r["target"], r["ref"], r["remaining_value"]) for r in o["rows"]] == [
        ("metal_gst", f"GST on {number}", "-2.72")]
    assert (await copy(client, h, (await docs_of(client, h, t["id"]))[0]["id"]))["paper"]["settles"] == [old["receipt_no"]]
    item = {"target": "metal_gst", "gst_txn_id": t["id"]}
    r = await _save(client, h, did, [{**item, "value_by_metal": "2.72"}], direction="receive", rate="190",
                    metals=[metal("0.014", "100")], status=422, supplier_gst={"taxable": "2.72"})
    assert "settled with money" in r["message"]
    paid = await _save(client, h, did, [{**item, "value_by_money": "2.72"}], direction="receive", payments=[cash("2.72")])
    assert paid["current"]["allocations"][0]["ref"] == f"GST on {number}"
    assert await _balance(client, h, did) == ("0.00", "0.000") and (await _outstanding(client, h, did))["rows"] == []
    r = await cancel(client, h, t, status=409)
    assert paid["txn_no"] in r["message"]
    r = await amend(client, h, t, [purchase(old["id"], metal_by_metal="9")], status=409, **grams("9"))
    assert paid["txn_no"] in r["message"]
    await cancel(client, h, paid)
    await cancel(client, h, t)
    assert await _balance(client, h, did) == ("50.00", "9.250")


# ------------------------------------------------------------------ silver received: example 8b
def invoice(taxable, tax, no="", **kw):
    half = D(tax) / 2
    return {"taxable": str(taxable), "cgst": str(half), "sgst": str(half), "invoice_no": no, **kw}


async def test_silver_received_counts_the_full_invoice_value_at_once(client, h, silver):
    """Example 8b: 500 g at 190 against 1,00,000 owed: 95,000 + 2,850, the dealer still owes 2,150; corrected to 480 g it
    owes 6,064. The stock moves once and no document of ours is made."""
    did = await dealer_of(client, h, debit_value="100000")
    before = await stock()
    row = [opening(value_by_metal=95000)]
    base = {"dealer_id": did, "direction": "receive", "allocations": row, "conversion_rate": "190", **grams(500)}
    p = await preview(client, h, base)
    assert (p["gst"]["taxable"], p["gst"]["cgst"], p["gst"]["sgst"], p["charges_gst"], p["documents"]) == (
        "95000.00", "1425.00", "1425.00", True, [])
    r = await _save(client, h, did, row, direction="receive", rate=190, status=422, **grams(500))
    assert "supplier_gst" in r["details"]["field_errors"]                                  # the invoice is confirmed first
    t = await _save(client, h, did, row, direction="receive", rate=190, supplier_gst=invoice(95000, 2850, "AB/12"), **grams(500))
    assert await _balance(client, h, did) == ("-2150.00", "0.000") and await stock() == before + 500
    assert await gst_lines(t["id"]) == [("dt_gst", "2850.00", "0.000", False)] and await docs_of(client, h, t["id"]) == []
    assert t["current"]["gst"]["supplier_invoice_no"] == "AB/12"
    t = await amend(client, h, t, [opening(value_by_metal=91200)], conversion_rate="190",
                    supplier_gst=invoice(91200, 2736, "AB/12"), **grams(480))
    assert await _balance(client, h, did) == ("-6064.00", "0.000") and await stock() == before + 480
    assert _reconciles(await _outstanding(client, h, did))
    await cancel(client, h, t)
    assert await _balance(client, h, did) == ("-100000.00", "0.000") and await stock() == before


@pytest.mark.parametrize(("owed", "row", "money_after"), [
    ({"debit_value": "95000"}, {"value_by_metal": 95000}, "2850.00"),                      # the shop owes the GST
    ({"debit_metal": "500"}, {"metal_by_metal": 500}, "2850.00"),                          # grams settle grams
])
async def test_gst_received_with_no_money_owed_is_paid_to_the_dealer(client, h, silver, owed, row, money_after):
    await rate(client, h, silver.today, 190)
    did = await dealer_of(client, h, **owed)
    t = await _save(client, h, did, [opening(**row)], direction="receive", rate=190, supplier_gst=invoice(95000, 2850), **grams(500))
    assert await _balance(client, h, did) == (money_after, "0.000")
    (open_row,) = (await _outstanding(client, h, did))["rows"]
    assert (open_row["target"], open_row["remaining_value"]) == ("metal_gst", "2850.00") and t["txn_no"] in open_row["ref"]
    await _save(client, h, did, [{"target": "metal_gst", "gst_txn_id": t["id"], "value_by_money": "2850"}], payments=[cash(2850)])
    assert await _balance(client, h, did) == ("0.00", "0.000")


async def test_the_dealers_invoice_is_checked(client, h, silver):
    did = await dealer_of(client, h, debit_value="100000")

    async def refused(field, figures, text_, **kw):
        r = await _save(client, h, did, [opening(value_by_metal=1900)], direction="receive", rate=190, status=422,
                        supplier_gst=figures, **{**grams(10), **kw})
        assert text_ in r["details"]["field_errors"][field], r

    await refused("supplier_gst.taxable", invoice(1901, "57"), "must be 1,900.00")
    await refused("supplier_gst.cgst", invoice(1900, "61"), "should be about 28.50")
    await refused("supplier_gst.cgst", {"taxable": "1900", "igst": "57"}, "by the dealer's State")
    await refused("supplier_gst.invoice_date", invoice(1900, "57", invoice_date=str(silver.today + dt.timedelta(days=1))), "future")
    # Rounding on the dealer's paper is accepted, and the ledger takes exactly the invoice's total.
    t = await _save(client, h, did, [opening(value_by_metal=1900)], direction="receive", rate=190,
                    supplier_gst={**invoice(1900, "57"), "round_off": "0.40"}, **grams(10))
    assert await _balance(client, h, did) == ("-98042.60", "0.000")
    # The number follows later, once; the same invoice twice in a year is refused, on a purchase too.
    url = f"{URL}/{t['id']}/supplier-invoice"
    r = await client.post(url, headers=h, json={"invoice_no": "SI-9", "invoice_date": str(silver.today)})
    assert r.status_code == 200 and r.json()["current"]["gst"]["supplier_invoice_no"] == "SI-9", r.text
    assert (await client.post(url, headers=h, json={"invoice_no": "SI-10", "invoice_date": str(silver.today)})).status_code == 409
    await refused("supplier_gst.invoice_no", invoice(1900, "57", " si-9 "), t["txn_no"])
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], dealer_id=did, invoice_no="SI-9",
                                                                    transaction_date=str(silver.today)))
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"], r.text
    await _create(client, h, payload(c, [gm_line(c)], dealer_id=did, invoice_no="PUR-1", transaction_date=str(silver.today)))
    await refused("supplier_gst.invoice_no", invoice(1900, "57", "PUR-1"), "already entered")


async def test_a_dealer_who_cannot_charge_gst(client, h, silver):
    """No GST line for silver received; silver given is still a sale and is invoiced."""
    did = await dealer_of(client, h, gstin="", debit_value="5000")
    await _save(client, h, did, [opening(value_by_metal=1900)], direction="receive", rate=190, status=422,
                supplier_gst=invoice(1900, "57"), **grams(10))
    t = await _save(client, h, did, [opening(value_by_metal=1900)], direction="receive", rate=190, **grams(10))
    assert await _balance(client, h, did) == ("-3100.00", "0.000") and await gst_lines(t["id"]) == []
    assert (t["current"]["gst"]["taxable"], t["current"]["gst"]["gst"]) == ("1900.00", "0.00")
    await rate(client, h, silver.today, 190)
    other = await dealer_of(client, h, gstin="", credit_metal="10", credit_value="1000")
    t = await _save(client, h, other, [opening(metal_by_metal=10)], **grams(10))
    (d,) = await docs_of(client, h, t["id"])
    assert (d["doc_type"], d["party_gstin"], d["supply"], d["taxable"]) == ("MI", "", "intra", "1900.00")


async def test_a_dealer_of_another_state_pays_igst_and_a_changed_gstin_issues_it_again(client, h, silver):
    await rate(client, h, silver.today, 190)
    did = await dealer_of(client, h, gstin=OTHER_STATE, credit_metal="20", credit_value="1000")
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    (d,) = await docs_of(client, h, t["id"])
    assert (d["supply"], d["igst"], d["place_of_supply"][:2]) == ("inter", "57.00", "27")
    await set_dealer(did, gstin_number=SAME_STATE, state_code="36")
    silver.go(1)
    t = await amend(client, h, t, [opening(metal_by_metal=10)], **grams(10))
    docs = await docs_of(client, h, t["id"])
    assert [(x["doc_type"], x["supply"], x["party_gstin"], x["taxable"]) for x in docs] == [
        ("MI", "inter", OTHER_STATE, "1900.00"), ("CN", "inter", OTHER_STATE, "1900.00"), ("MI", "intra", SAME_STATE, "1900.00")]
    assert await _balance(client, h, did) == ("943.00", "10.000")


# ------------------------------------------------------------------ dates, rate, code and the switch
async def test_dates_rate_and_code_are_checked_before_anything_is_saved(client, h, silver):
    did = await dealer_of(client, h, credit_metal="100", credit_value="100")

    async def refused(text_, **kw):
        r = await _save(client, h, did, [opening(metal_by_metal=10)], status=422, **{**grams(10), **kw})
        assert text_ in r["message"], r

    async with engine.connect() as c:
        lines = (await c.execute(text("SELECT count(*) FROM dealer_ledger_entries"))).scalar_one()
    await refused("no 99.9 silver rate", txn_date=str(silver.today.replace(day=3)))
    await rate(client, h, silver.today, 190)
    await refused("earlier month", txn_date=str(silver.first - dt.timedelta(days=1)))
    await refused("future", txn_date=str(silver.today + dt.timedelta(days=1)))
    async with engine.connect() as c:
        assert (await c.execute(text("SELECT count(*) FROM dealer_ledger_entries"))).scalar_one() == lines
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    silver.go(1)
    r = await amend(client, h, t, [opening(metal_by_metal=10)], txn_date=str(silver.today), status=422, **grams(10))
    assert "has ended" in r["message"]
    # Money entries keep their dates as before.
    await _save(client, h, did, [opening(value_by_money=1)], payments=[cash(1)], txn_date=str(silver.first))


async def test_switched_off_or_before_the_register_nothing_changes(client, h, clock):  # noqa: F811
    did = await dealer_of(client, h, credit_metal="100", credit_value="100")
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))            # register on, two sales off
    assert t["metal_two_supply"] is False and t["current"]["gst"] is None and await docs_of(client, h, t["id"]) == []
    await option("metal_two_supply", "on", clock.first)
    t = await amend(client, h, t, [opening(metal_by_metal=20)], **grams(20))              # saved entries keep their choice
    assert t["current"]["gst"] is None and await _balance(client, h, did) == ("100.00", "80.000")
    await rate(client, h, clock.today, 190)                                               # a new one: two sales, code 7106 filled in
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    (d,) = await docs_of(client, h, t["id"])
    assert t["metal_two_supply"] is True and (await copy(client, h, d["id"]))["paper"]["lines"][0]["hsn"] == "7106"


# ------------------------------------------------------------------ safeguards
async def test_one_key_makes_one_metal_invoice(client, h, silver):
    await rate(client, h, silver.today, 190)
    did = await dealer_of(client, h, credit_metal="100", credit_value="5000")
    key = _key()
    body = {"dealer_id": did, "direction": "pay", "allocations": [opening(metal_by_metal=10)], **grams(10)}
    answers = await asyncio.gather(*(client.post(URL, headers={**h, "Idempotency-Key": key}, json=body) for _ in range(3)))
    assert [a.status_code for a in answers] == [201] * 3 and len({a.json()["id"] for a in answers}) == 1
    assert len(await docs_of(client, h, answers[0].json()["id"])) == 1
    assert await _balance(client, h, did) == ("4943.00", "90.000")


async def test_a_failure_after_the_invoice_saves_nothing(client, h, silver, monkeypatch):
    from app.modules.gst import metal as metal_gst
    from app.modules.gst.document_models import GstDocument
    from app.modules.instance.models import NumberSeries
    await rate(client, h, silver.today, 190)
    did = await dealer_of(client, h, credit_metal="100", credit_value="5000")
    before = await stock()

    async def state():
        return await _db(lambda s: _counts(s))

    async def _counts(s):
        return ((await s.execute(select(GstDocument.id))).all(), (await s.execute(
            select(NumberSeries.kind, NumberSeries.fy, NumberSeries.last_no))).all())
    was = await state()
    real = metal_gst.record

    async def fails(*a, **k):
        await real(*a, **k)
        raise RuntimeError("stop")
    monkeypatch.setattr(metal_gst, "record", fails)
    with pytest.raises(RuntimeError):
        await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    assert await state() == was and await stock() == before and await _balance(client, h, did) == ("5000.00", "100.000")


async def test_the_database_keeps_the_gst_record(client, h, silver):
    await rate(client, h, silver.today, 190)
    did = await dealer_of(client, h, credit_metal="100", credit_value="5000")
    t = await _save(client, h, did, [opening(metal_by_metal=10)], **grams(10))
    for sql in ("UPDATE dealer_transaction_gst SET taxable = 1 WHERE transaction_id = :i",
                "DELETE FROM dealer_transaction_gst WHERE transaction_id = :i"):
        with pytest.raises(Exception, match="(?i)gst"):
            async with engine.begin() as c:
                await c.execute(text(sql), {"i": t["id"]})


# ------------------------------------------------------------------ the code of the silver, chosen on the entry (2026-12-27)
async def hsn_of(client, h, t) -> list[tuple]:
    """Each document of the entry, its status and the code on its printed line."""
    out = []
    for d in await docs_of(client, h, t["id"]):
        paper = (await copy(client, h, d["id"]))["paper"]
        out.append((d["doc_type"], d["status"], paper["lines"][0]["hsn"], str(d["taxable"])))
    return out


async def test_the_screens_get_both_silver_codes_with_their_names(client, h, silver):
    s = (await client.get("/api/gst/state", headers=h)).json()
    assert [(x["code"], x["description"]) for x in s["silver_codes"]] == [
        ("7106", "Silver bars, bullion and refined silver"), ("7112", "Unrefined silver scrap and melting waste")]
    assert s["silver_code"] == "7106"


async def test_the_code_chosen_is_kept_on_the_entry_and_its_metal_invoice(client, h, silver):
    """7112 on this entry only: the setting stays 7106, and a later change of the setting changes no saved document."""
    await rate(client, h, silver.today, 100)
    did = await dealer_of(client, h, credit_value="5000", credit_metal="100")
    row = [opening(metal_by_metal=20)]
    scrap = {"hsn_code": "7112", **grams(20)}
    assert (await preview(client, h, {"dealer_id": did, "direction": "pay", "allocations": row, **scrap}))["gst"]["hsn_code"] == "7112"
    t = await _save(client, h, did, row, **scrap)
    usual = await _save(client, h, did, row, **grams(20))
    assert (t["current"]["gst"]["hsn_code"], usual["current"]["gst"]["hsn_code"]) == ("7112", "7106")
    assert t["current"]["gst"]["tax_rate"] == usual["current"]["gst"]["tax_rate"] == "3.000"
    assert await hsn_of(client, h, t) == [("MI", "issued", "7112", "2000.00")]
    # An edit that does not name the code keeps it.
    t = await amend(client, h, t, [opening(metal_by_metal=10)], **grams(10))
    assert t["current"]["gst"]["hsn_code"] == "7112"
    assert await hsn_of(client, h, t) == [("MI", "superseded", "7112", "2000.00"), ("MI", "issued", "7112", "1000.00")]


async def test_only_the_code_is_corrected_in_the_month_and_after_it(client, h, silver):
    """The amounts, the ledger and the stock stay. In its month the invoice is revised; afterwards it is credited in full
    and issued again, as for every other correction of an invoice."""
    await rate(client, h, silver.today, 100)
    did = await dealer_of(client, h, credit_value="5000", credit_metal="100")
    row = [opening(metal_by_metal=20)]
    t = await _save(client, h, did, row, **grams(20))
    balance, held = await _balance(client, h, did), await stock()
    t = await amend(client, h, t, row, hsn_code="7112", **grams(20))
    assert await hsn_of(client, h, t) == [("MI", "superseded", "7106", "2000.00"), ("MI", "issued", "7112", "2000.00")]
    await amend(client, h, t, row, status=422, hsn_code="7112", **grams(20))        # nothing changed
    silver.go(1)
    day = t["txn_date"]
    p = await preview(client, h, {"allocations": row, "version": t["version"], "reason": REASON, "txn_date": day, "hsn_code": "7106",
                                  **grams(20)}, t)
    assert any("HSN code" in w for w in p["warnings"])
    t = await amend(client, h, t, row, hsn_code="7106", txn_date=day, **grams(20))
    assert sorted((await hsn_of(client, h, t))[2:]) == [("CN", "issued", "7112", "2000.00"), ("MI", "issued", "7106", "2000.00")]
    assert await _balance(client, h, did) == balance and await stock() == held


async def test_the_code_of_silver_received_and_what_is_refused(client, h, silver):
    await rate(client, h, silver.today, 100)
    did = await dealer_of(client, h, debit_metal="100")
    row = [opening(metal_by_metal=20)]
    bill = {"taxable": "2000", "cgst": "30", "sgst": "30", "invoice_no": "S-7112", "invoice_date": str(silver.today)}
    t = await _save(client, h, did, row, direction="receive", hsn_code="7112", supplier_gst=bill, **grams(20))
    assert (t["current"]["gst"]["kind"], t["current"]["gst"]["hsn_code"]) == ("received", "7112")
    r = await client.post(f"{URL}/gst-preview", headers=h, json={
        "dealer_id": did, "direction": "receive", "allocations": row, "hsn_code": "711311", **grams(20)})
    assert r.status_code == 422 and "7106 or 7112" in r.json()["message"]


async def test_no_code_is_taken_while_the_setting_is_off(client, h, clock):  # noqa: F811
    did = await dealer_of(client, h, credit_metal="100")
    r = await client.post(URL, headers={**h, "Idempotency-Key": _key()}, json={
        "dealer_id": did, "direction": "pay", "allocations": [opening(metal_by_metal=20)], "hsn_code": "7112", **grams(20)})
    assert r.status_code == 422 and "hsn_code" in r.json()["details"]["field_errors"]
