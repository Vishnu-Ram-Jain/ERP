"""GST months and returns (Phase 1B, batch 3): the working papers, the filings the Admin records and corrections of a
filed return. Worked examples 13 and 14 of the design. Every test files in a financial year of its own."""
import asyncio
import random
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.exc import DatabaseError

from app.modules.inventory.models import Product
from tests.gst_register import OTHER_STATE, SAME_STATE, bill, copy, documents, filing_clock  # noqa: F401
from tests.test_gst_sale_controls import correct
from tests.test_gst_sale_documents import ADDRESS, edited, pieces, sale_edit
from tests.test_purchase_transaction_type import _h
from tests.test_sales import _db, _key, cancel, customer, exchange_row, save, saved

pytestmark = pytest.mark.asyncio
D = Decimal
SENT = {"delivery_mode": "courier", "delivery_address": "4 Hill Road, Mumbai", "delivery_state_code": "27"}
KEYS = ("taxable", "cgst", "sgst", "igst")


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


@pytest_asyncio.fixture
async def clock(filing_clock):  # noqa: F811
    return filing_clock


# ------------------------------------------------------------------ helpers
async def month(client, h, period) -> dict:
    r = await client.get(f"/api/gst/months/{period}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def paper(client, h, period, form="gstr1") -> dict:
    r = await client.get(f"/api/gst/months/{period}/{form}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def figures(taxable, tax=None, igst=False) -> dict:
    """Portal totals of a value at 3% (or with the given GST)."""
    tax = D(taxable) * 3 / 100 if tax is None else D(tax)
    half = "0.00" if igst else f"{tax / 2:.2f}"
    return {"taxable": f"{D(taxable):.2f}", "cgst": half, "sgst": half, "igst": f"{tax:.2f}" if igst else "0.00"}


def of(x) -> dict:
    return {k: x[k] for k in KEYS}


async def file(client, h, period, form="GSTR1", portal=None, day=None, status=201, **kw):
    """Record a filing; without ``portal`` the portal shows exactly the ERP's figures."""
    from app.common.dates import business_today
    m = await month(client, h, period)
    if portal is None:
        portal = of((await paper(client, h, period))["total"])
    if form == "GSTR3B":                       # the other tables as the ERP shows them; the test says what differs
        r = await client.get(f"/api/gst/months/{period}/gstr3b", headers=h, params={"filed_on": str(day)} if day else {})
        assert r.status_code == 200, r.text
        paid = {"tax_paid_on": str(day or business_today())} if r.json()["missed_sales"] else {}
        kw = {"tables": tables_of(r.json(), portal), "reason": "Filed on the portal by the accountant", **paid, **kw}
    r = await client.post(f"/api/gst/months/{period}/filings", headers=h, json={
        "form": form, "arn": f"AA36{abs(hash((period, form))) % 10**10:010d}", "filed_on": str(day or business_today()),
        "portal": portal, "version": m["version"], **kw})
    assert r.status_code == status, r.text
    return r.json()


def tables_of(b3, sales=None) -> dict:
    """The form of a GSTR-3B filled with the ERP's figures. ``sales``: 3.1(a) as filed, when it is something else."""
    from app.modules.gst import credit_use
    from app.modules.itc.amounts import Tax

    def heads(d) -> dict:
        return {k: d[k] for k in ("cgst", "sgst", "igst")}
    by = {x["table"]: x["calculated"] for x in b3["lines"]}
    use = b3["use"]
    if sales is not None and heads(sales) != heads(by["3.1a"]):
        due = Tax(*(max(D(sales[k]), D(0)) + D(b3["added"][k]) for k in ("cgst", "sgst", "igst")))
        use = credit_use.propose(Tax(*(D(b3["available"][k]) for k in ("cgst", "sgst", "igst"))), due).model_dump(mode="json")
    return {"reverse": of(by["3.1d"]), **{k: heads(by[t]) for k, t in (("a3", "4A3"), ("a5", "4A5"), ("b1", "4B1"), ("b2", "4B2"),
            ("d1", "4D1"), ("d2", "4D2"), ("interest", "5.1i"), ("late_fee", "5.1f"))}, "use": use,
            "seen_net": heads(by["4C"])}


async def review(client, h, period, status=200):
    m = await month(client, h, period)
    r = await client.post(f"/api/gst/months/{period}/review", headers=h, json={"version": m["version"], "note": ""})
    assert r.status_code == status, r.text
    return r.json()


def check(m, no) -> dict:
    return next(c for c in m["checks"] if c["no"] == no)


def all_agree(m, waiting=()) -> None:
    assert {c["no"]: (c["state"], c["problems"]) for c in m["checks"]} == {
        n: ("waiting" if n in waiting else "agrees", []) for n in range(1, 11)}


def codes(m) -> dict[str, dict]:
    return {e["code"]: e for e in m["exceptions"]}


def table(p, name) -> dict:
    return next(t for t in p["tables"] if t["table"] == name)


# ------------------------------------------------------------------ example 14
async def test_three_months_count_every_supply_once(client, h, clock):
    """Example 14: 15,000 + 13,500 + 500 = 29,000 and GST 870, equal to the bills; never 22,000."""
    p0, p1, p2 = (clock.period(n) for n in range(3))
    cust = await customer(client, h, **ADDRESS)
    a1, a2, extra = await pieces(client, h, "8000", "2000", "3000")
    a = await saved(client, h, bill(cust, [a1, a2]))
    b = await saved(client, h, bill(cust, await pieces(client, h, "5500"), discount_mode="final", final_amount="5150"))
    assert (await month(client, h, p0))["status"] == "open"
    first = (await paper(client, h, p0))["total"]
    assert of(first) == figures(15000)

    clock.go(1, 12)
    m = await month(client, h, p0)
    assert (m["status"], m["may_review"], m["late"]) == ("ended", True, "GSTR-1")
    all_agree(m, waiting=[2])
    assert (await review(client, h, p0))["status"] == "reviewed"
    m = await file(client, h, p0)
    assert m["status"] == "gstr1_filed"
    all_agree(m)
    await file(client, h, p0, "GSTR3B")

    c = await saved(client, h, bill(cust, await pieces(client, h, "12000")))
    a = await edited(client, h, a, add_lines=[{"product_id": extra}])
    a = await edited(client, h, a, remove_product_ids=[a2])
    b = await edited(client, h, b, discount_mode="none", final_amount=None)
    p = await paper(client, h, p1)
    assert of(p["total"]) == figures(13500) and [(r["doc_type"], r["taxable"]) for r in p["rows"]] == [
        ("INV", "12000.00"), ("INV", "3000.00"), ("CN", "-2000.00"), ("DN", "500.00")]
    # The filed month is as it was filed.
    assert (await paper(client, h, p0))["total"] == first
    all_agree(await month(client, h, p0))

    clock.go(2, 15)
    await review(client, h, p1)
    await file(client, h, p1)
    await file(client, h, p1, "GSTR3B")
    d = await saved(client, h, bill(cust, await pieces(client, h, "6000")))
    assert (await cancel(client, h, b["id"], items_returned=True)).status_code == 200
    p = await paper(client, h, p2)
    assert of(p["total"]) == figures(500) and [(r["doc_type"], r["taxable"]) for r in p["rows"]] == [
        ("INV", "6000.00"), ("CN", "-5500.00")]
    m = await month(client, h, p2)
    all_agree(m, waiting=[2])
    totals = [of((await paper(client, h, x))["total"]) for x in (p0, p1, p2)]
    assert sum(D(t["taxable"]) for t in totals) == 29000 and sum(D(t["cgst"]) + D(t["sgst"]) for t in totals) == 870
    now = [(await client.get(f"/api/sales/{s['id']}", headers=h)).json() for s in (a, b, c, d)]
    assert [(s["status"], s["taxable_value"]) for s in now] == [
        ("active", "11000.00"), ("cancelled", "5500.00"), ("active", "12000.00"), ("active", "6000.00")]
    # The series page counts each number once.
    assert {(s["doc_type"], s["net"]) for s in p["series"]} == {("INV", 1), ("CN", 1)}


# ------------------------------------------------------------------ example 13
async def test_a_wrong_figure_on_the_portal_is_put_right_with_gstr1a(client, h, clock):
    """Example 13: 40,000 filed as 4,000. The invoice stays; GSTR-1A adds 36,000 and GSTR-3B waits for it."""
    p0 = clock.period(0)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "40000"), b2b=True, buyer_gstin=SAME_STATE))
    (inv,) = await documents(client, h, s["id"])
    clock.go(1, 11)
    await review(client, h, p0)
    m = await file(client, h, p0, portal=figures(4000))
    assert of(m["filings"][0]["difference"]) == figures(-36000) and check(m, 2)["state"] == "differs"
    # Without a correction it stops the review of the next month.
    clock.go(1, 13)
    later = codes(await month(client, h, clock.period(1)))["earlier_month_differs"]
    assert (later["type"], later["amount"], later["ref"]) == ("blocking", "36000.00", p0)

    body = {"document_id": inv["id"], "filed": figures(4000), "reason": "One zero was missed on the portal"}
    r = await client.post("/api/gst/corrections", headers=h, json=body)
    assert r.status_code == 201, r.text
    c = r.json()[0]
    assert (c["route"], c["target_period"], c["status"], of(c["change"])) == ("gstr1a", p0, "open", figures(36000))
    assert (await client.post("/api/gst/corrections", headers=h, json=body)).status_code == 409           # one open correction
    r = await client.post(f"/api/gst/months/{p0}/filings", headers=h, json={
        "form": "GSTR3B", "arn": "AA3600000001", "filed_on": str(clock.today), "portal": figures(40000), "version": 0})
    assert r.status_code == 409 and "GSTR-1A" in r.json()["message"]
    clock.go(1, 14)
    m = await file(client, h, p0, "GSTR1A", portal=figures(36000))
    all_agree(m)
    assert (await client.get("/api/gst/corrections", headers=h, params={"period": p0})).json()[0]["status"] == "reported"
    await file(client, h, p0, "GSTR1A", portal=figures(1), status=409)                                    # once only
    clock.go(1, 19)
    m = await file(client, h, p0, "GSTR3B", portal=figures(40000))
    assert m["status"] == "gstr3b_filed" and [f["form"] for f in m["filings"]] == ["GSTR1", "GSTR1A", "GSTR3B"]
    # The first filing still says what was filed first, and nothing of the bill moved.
    assert of(m["filings"][0]["portal"]) == figures(4000)
    assert await documents(client, h, s["id"]) == [inv]
    assert "earlier_month_differs" not in codes(await month(client, h, clock.period(1)))


async def test_after_gstr3b_the_correction_is_an_amendment_of_a_later_month(client, h, clock):
    """The same mistake found later: Table 9A of the next GSTR-1, counted once and never as this month's sale."""
    p0, p1 = clock.period(0), clock.period(1)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "40000"), b2b=True, buyer_gstin=SAME_STATE))
    (inv,) = await documents(client, h, s["id"])
    clock.go(1, 11)
    await file(client, h, p0, portal=figures(4000), reason="Filed before the review")
    await file(client, h, p0, "GSTR3B", portal=figures(4000))
    await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    r = await client.post("/api/gst/corrections", headers=h, json={
        "document_id": inv["id"], "filed": figures(4000), "reason": "One zero was missed", "accountant_reference": "Letter 4"})
    assert r.status_code == 201, r.text
    c = r.json()[0]
    assert (c["route"], c["target_period"]) == ("later_gstr1", p1)
    p = await paper(client, h, p1)
    assert (of(p["documents"]), of(p["amendments_total"]), of(p["total"])) == (figures(1000), figures(36000), figures(37000))
    assert table(p, "9A")["documents"] == 1 and table(p, "4")["documents"] == 0
    assert (p["amendments"][0]["doc_no"], p["amendments"][0]["period"]) == (inv["doc_no"], p0)
    # HSN and the series are the month's own documents only.
    assert sum(D(x["taxable"]) for x in p["hsn"]) == 1000
    clock.go(2, 5)
    m = await month(client, h, p1)
    assert codes(m)["correction_here"]["type"] == "information"
    await review(client, h, p1)
    m = await file(client, h, p1)
    all_agree(m)
    all_agree(await month(client, h, p0))
    assert (await client.get("/api/gst/corrections", headers=h)).json()[0]["status"] == "reported"
    r = await client.post(f"/api/gst/corrections/{c['id']}/withdraw", headers=h, json={"reason": "Not needed any more"})
    assert r.status_code == 409


async def test_a_wrong_gstin_goes_to_a_later_return_and_can_be_withdrawn(client, h, clock):
    p0, p1 = clock.period(0), clock.period(1)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "1000"), b2b=True, buyer_gstin=SAME_STATE))
    (inv,) = await documents(client, h, s["id"])
    base = {"document_id": inv["id"], "filed": figures(1000), "reason": "The buyer's number was typed wrongly"}
    r = await client.post("/api/gst/corrections", headers=h, json=base)
    assert r.status_code == 409 and "not filed yet" in r.json()["message"]
    clock.go(1, 11)
    await file(client, h, p0, reason="Filed before the review")
    assert (await client.post("/api/gst/corrections", headers=h, json=base)).status_code == 422            # nothing differs
    r = await client.post("/api/gst/corrections", headers=h, json={**base, "filed_gstin": OTHER_STATE})
    c = r.json()[0]
    assert (c["route"], c["target_period"], c["filed_gstin"], of(c["change"])) == ("later_gstr1", p1, OTHER_STATE, figures(0))
    r = await client.post(f"/api/gst/corrections/{c['id']}/withdraw", headers=h, json={"reason": "It was right after all"})
    assert r.status_code == 200 and r.json()[0]["status"] == "withdrawn"
    assert (await paper(client, h, p1))["amendments"] == []


async def test_a_document_left_out_must_be_named_and_is_added_by_gstr1a(client, h, clock):
    p0 = clock.period(0)
    cust = await customer(client, h, **ADDRESS)
    s1, s2 = [await saved(client, h, bill(cust, await pieces(client, h, x))) for x in ("1000", "2000")]
    (d1,), (d2,) = await documents(client, h, s1["id"]), await documents(client, h, s2["id"])
    clock.go(1, 11)
    await review(client, h, p0)
    await file(client, h, p0, left_out=[{"document_id": 10**6, "reason": "Not this month"}], status=422)
    m = await file(client, h, p0, portal=figures(1000), left_out=[{"document_id": d2["id"], "reason": "Forgotten on the portal"}])
    assert check(m, 7)["state"] == "agrees" and check(m, 2)["state"] == "differs"
    r = await client.post("/api/gst/corrections", headers=h, json={
        "document_id": d2["id"], "filed": figures(0), "reason": "Forgotten on the portal"})
    assert r.status_code == 201, r.text
    all_agree(await file(client, h, p0, "GSTR1A", portal=figures(2000)))
    from app.modules.gst.return_models import GstFilingDocument, GstPeriodFiling
    rows = await _db(lambda s: _rows(s, select(GstPeriodFiling.form, GstFilingDocument.document_id, GstFilingDocument.included).join(
        GstFilingDocument, GstFilingDocument.filing_id == GstPeriodFiling.id).where(
        GstFilingDocument.document_id.in_([d1["id"], d2["id"]])).order_by(GstFilingDocument.id)))
    assert rows == [("GSTR1", d1["id"], True), ("GSTR1", d2["id"], False), ("GSTR1A", d2["id"], True)]


async def _rows(s, stmt):
    return [tuple(r) for r in (await s.execute(stmt)).all()]


# ------------------------------------------------------------------ the tables of GSTR-1
async def test_each_document_has_one_table(client, h, clock):
    p0, p1 = clock.period(0), clock.period(1)
    home, away = await customer(client, h, **ADDRESS), await customer(client, h, address="1 Road", city="Pune", state="Maharashtra")
    igst = {"supply": "inter", "delivery_mode": "courier", "delivery_address": "1 Road, Pune", "delivery_state_code": "27"}
    business = await saved(client, h, bill(home, await pieces(client, h, "4000", "1000"), b2b=True, buyer_gstin=SAME_STATE))
    large = await saved(client, h, bill(away, await pieces(client, h, "120000", "5000"), **igst))
    small = await saved(client, h, bill(away, await pieces(client, h, "7000"), **igst))
    shop = await saved(client, h, bill(home, await pieces(client, h, "3000", "600")))
    p = await paper(client, h, p0)
    got = {t["table"]: (t["documents"], t["taxable"], t["igst"]) for t in p["tables"] if t["documents"]}
    assert got == {"4": (1, "5000.00", "0.00"), "5": (1, "125000.00", "3750.00"), "7": (2, "10600.00", "210.00")}
    assert [(r["place_of_supply"], r["supply"], r["taxable"], r["igst"]) for r in p["consumers"]] == [
        ("36-Telangana", "intra", "3600.00", "0.00"), ("27-Maharashtra", "inter", "7000.00", "210.00")]
    b3 = await paper(client, h, p0, "gstr3b")
    assert b3["heading"] == "Provisional: not ready to file"
    assert of(b3["outward"]) == of(p["total"]) and [(r["place_of_supply"], r["taxable"]) for r in b3["other_states"]] == [
        ("27-Maharashtra", "132000.00")]
    assert {(x["business"], x["taxable"]) for x in p["hsn"]} == {(True, "5000.00"), (False, "135600.00")}
    # Notes: to the business and on the Table 5 invoice in 9B; the consumer's own lowers Table 7 and is never in 9B too.
    clock.go(1, 5)
    for s, price in ((business, "1000.00"), (large, "5000.00"), (shop, "600.00")):
        line = next(x for x in s["items"] if x["sale_value"] == price)
        await edited(client, h, s, remove_product_ids=[line["product_id"]])
    p = await paper(client, h, p1)
    assert {t["table"]: (t["documents"], t["taxable"]) for t in p["tables"] if t["documents"]} == {
        "9B": (2, "-6000.00"), "7": (1, "-600.00")}
    assert next(s for s in p["series"] if s["doc_type"] == "CN")["net"] == 3
    m = codes(await month(client, h, p1))
    assert (m["negative_consumer_total"]["amount"], m["negative_consumer_total"]["type"]) == ("-600.00", "to_explain")
    assert "business_credit_note" in m
    assert small["bill_no"]


# ------------------------------------------------------------------ steps
async def test_the_steps_of_a_month_in_their_order(client, h, clock):
    p0, p1 = clock.period(0), clock.period(1)
    cust = await customer(client, h)
    ids = await pieces(client, h, "1000", "500")
    s = await saved(client, h, bill(cust, ids))
    assert (await month(client, h, p0))["review_blockers"] == ["The month is still running."]
    await review(client, h, p0, status=409)
    await file(client, h, p0, status=409)
    assert (await client.get("/api/gst/months/2020-01", headers=h)).status_code == 404
    clock.go(1, 3)
    # No review, so a reason; GSTR-1 before GSTR-3B; the day inside the allowed range.
    r = await file(client, h, p0, status=422)
    assert "reason" in r["details"]["field_errors"]
    await file(client, h, p0, "GSTR3B", status=409)
    await file(client, h, p0, day=clock.month(0), reason="Filed without review", status=422)
    await file(client, h, p0, "GSTR1A", status=409)
    m = await review(client, h, p0)
    r = await client.post(f"/api/gst/months/{p0}/reopen", headers=h, json={"version": m["version"] - 1, "reason": "Second look"})
    assert r.status_code in (409, 422)                                                                    # an old screen
    r = await client.post(f"/api/gst/months/{p0}/reopen", headers=h, json={"version": m["version"], "reason": "Second look"})
    assert r.status_code == 200 and r.json()["status"] == "ended"
    await review(client, h, p0)
    await file(client, h, p0)
    await file(client, h, p0, status=409)
    m = await month(client, h, p0)
    r = await client.post(f"/api/gst/months/{p0}/reopen", headers=h, json={"version": m["version"], "reason": "Second look"})
    assert r.status_code == 409
    # The next month waits for the same return of this one; the running month is not filed.
    clock.go(2, 4)
    await file(client, h, p1, "GSTR1", reason="Filed without review")
    r = await file(client, h, p1, "GSTR3B", status=409)
    assert p0 in r["message"]
    await file(client, h, p0, "GSTR3B")
    await file(client, h, p1, "GSTR3B")
    # A change of the bill still works and goes to the running month.
    s = await edited(client, h, s, remove_product_ids=[ids[1]])
    assert [d["reporting_period"] for d in await documents(client, h, s["id"])] == [p0, clock.period(2)]
    all_agree(await month(client, h, p0))


async def explain(client, h, period, keys, status=201, text="The customer was asked"):
    r = await client.post(f"/api/gst/months/{period}/notes", headers=h, json={"keys": keys, "note": text})
    assert r.status_code == status, r.text
    return r.json()


async def test_open_points_need_the_accountants_position_and_are_carried(client, h, clock):
    """Since 2026-12-28 no position is asked: what the accountant answered is only shown (a note without an address), and a
    real gap needs the shop's reason. Filed without one, it follows into the next month until a reason is written."""
    p0, p1, p2 = (clock.period(n) for n in range(3))
    cust = await customer(client, h)
    ids = await pieces(client, h, "4000", "1000")
    s = await saved(client, h, bill(cust, ids))
    clock.go(1, 5)
    await edited(client, h, s, remove_product_ids=[ids[1]])
    await review(client, h, p0)
    await file(client, h, p0)
    clock.go(2, 5)
    m = await month(client, h, p1)
    found = codes(m)
    assert (found["note_without_address"]["type"], found["negative_consumer_total"]["type"]) == ("information", "to_explain")
    assert not m["may_review"] and m["review_blockers"] == ["1 line(s) need your reason: Consumer total below zero."]
    key = found["negative_consumer_total"]["key"]
    r = await client.post(f"/api/gst/months/{p1}/notes", headers=h, json={"keys": [key], "note": "The customer was asked", "state": "accountant_position"})
    assert r.status_code == 422                                                                       # there is only one kind of note
    await explain(client, h, p1, [key], 422, "   ")
    await explain(client, h, p1, ["2030-01:made_up::"], 409)
    r = await file(client, h, p1, status=422)
    assert "reason" in r["details"]["field_errors"]
    m = await file(client, h, p1, reason="The accountant had filed it already")
    assert m["filings"][0]["open_exceptions"] == 1
    await saved(client, h, bill(cust, await pieces(client, h, "9000")))
    m = await month(client, h, p2)
    assert [(e["code"], e["carried"], e["period"]) for e in m["exceptions"] if e["type"] == "to_explain"] == [("negative_consumer_total", True, p1)]
    m = await explain(client, h, p2, [key])
    assert not [e for e in m["exceptions"] if e["type"] == "to_explain"]
    e = codes(await month(client, h, p1))["negative_consumer_total"]
    assert (e["state"], e["note"], e["amount"]) == ("explained", "The customer was asked", "-1000.00")


async def test_a_reason_is_enough_to_review_the_month(client, h, clock):
    p0 = clock.period(0)
    cust = await customer(client, h)
    ids = await pieces(client, h, "4000", "1000")
    s = await saved(client, h, bill(cust, ids))
    clock.go(1, 5)
    await edited(client, h, s, remove_product_ids=[ids[1]])
    clock.go(2, 5)
    p1 = clock.period(1)
    await review(client, h, p0)
    await review(client, h, p1, status=409)
    m = await explain(client, h, p1, [codes(await month(client, h, p1))["negative_consumer_total"]["key"]])
    assert m["may_review"] and m["review_blockers"] == []
    assert (await file(client, h, p0))["filings"] and (await review(client, h, p1))["status"] == "reviewed"


async def test_a_note_from_before_the_filing_does_not_settle_what_was_filed_open(client, h, clock):
    """What must be put right is not settled by a note. Filed all the same, it stays in sight until somebody looks again."""
    p0, p1 = clock.period(0), clock.period(1)
    await saved(client, h, bill(await customer(client, h), await pieces(client, h, "1000")))
    clock.go(1, 5)
    await review(client, h, p0)
    await file(client, h, p0)
    key = f"{p0}:r3_gstr2b::"
    await explain(client, h, p0, [key], text="The file came late")
    r = (await client.get(f"/api/gst/months/{p0}/gstr3b", headers=h)).json()
    assert next((x["type"], x["state"]) for x in r["points"] if x["key"] == key) == ("blocking", "explained") and r["heading"].startswith("Provisional")
    await file(client, h, p0, "GSTR3B", reason="Filed on the last day")
    e = codes(await month(client, h, p1))["r3_gstr2b"]
    assert (e["carried"], e["type"], e["note"]) == (True, "information", "The file came late") and e["state"] == "open"
    assert "r3_gstr2b" not in codes(await explain(client, h, p1, [key], text="Checked with the file afterwards"))


async def test_a_reason_never_settles_what_must_be_put_right(client, h, clock):
    """Neither in its month nor in the next one: a reason written before the filing is shown, but the line stays open."""
    p0, p1, p2 = (clock.period(n) for n in range(3))
    s = await saved(client, h, bill(await customer(client, h, **ADDRESS), await pieces(client, h, "40000"), b2b=True, buyer_gstin=SAME_STATE))
    clock.go(1, 11)
    await review(client, h, p0)
    await file(client, h, p0, portal=figures(4000))
    clock.go(2, 5)
    e = codes(await month(client, h, p1))["earlier_month_differs"]
    m = await explain(client, h, p1, [e["key"]], text="The portal shows another figure")
    e = codes(m)["earlier_month_differs"]
    assert (e["type"], e["state"], e["note"]) == ("blocking", "explained", "The portal shows another figure")
    assert not m["may_review"] and "1 line(s) must be put right" in " ".join(m["review_blockers"])
    await review(client, h, p1, status=409)
    await file(client, h, p1, reason="The accountant had filed it already")

    async def carried():
        return [(e["type"], e["state"], e["note"]) for e in (await month(client, h, p2))["exceptions"] if e["carried"] and e["key"] == m_key]
    m_key = e["key"]
    assert await carried() == [("to_explain", "open", "The portal shows another figure")]
    await explain(client, h, p2, [m_key], text="Seen again after the filing")
    assert await carried() == []
    found = codes(await month(client, h, p2))
    assert found["earlier_month_differs"]["type"] == "blocking" and (await documents(client, h, s["id"]))      # the cause itself still blocks


async def test_a_settled_point_opens_again_when_its_amount_changes(client, h, clock):
    """Several revised consumer invoices are one point; one more makes it a different amount."""
    p0 = clock.period(0)
    cust = await customer(client, h)
    a, b = await pieces(client, h, "1000", "300"), await pieces(client, h, "2000", "400")
    s1, s2 = await saved(client, h, bill(cust, a)), await saved(client, h, bill(cust, b))
    await edited(client, h, s1, remove_product_ids=[a[1]])
    e = codes(await month(client, h, p0))["revised_consumer_invoices"]
    r = await client.post(f"/api/gst/months/{p0}/notes", headers=h, json={
        "keys": [e["key"]], "note": "The weights were typed wrongly"})
    assert codes(r.json())["revised_consumer_invoices"]["state"] == "explained"
    await edited(client, h, s2, remove_product_ids=[b[1]])
    e = codes(await month(client, h, p0))["revised_consumer_invoices"]
    assert (e["state"], e["amount"], e["type"]) == ("open", "3000.00", "information")


# ------------------------------------------------------------------ missed sale, tax type
async def test_a_missed_sale_is_reported_today_and_marked(client, h, clock):
    from tests.test_inventory_edit import _user
    p0, p1 = clock.period(0), clock.period(1)
    cust = await customer(client, h, **ADDRESS)
    clock.go(1, 6)
    ids = await pieces(client, h, "2500")
    body = {**bill(cust, ids), "supply_date": str(clock.month(0).replace(day=20)), "reason": "Written on paper, not entered"}

    async def post(headers=h, key=None, **kw):
        return await client.post("/api/sales/missed", headers={**headers, "Idempotency-Key": key or _key()}, json={**body, **kw})
    assert (await post(await _user(client, h, ["sale:create", "sale:read"]))).status_code == 403
    for wrong in (dict(supply_date=str(clock.today)), dict(supply_date="2020-01-05"), dict(bill_date=str(clock.month(0)))):
        assert (await post(**wrong)).status_code == 422, wrong
    k = _key()
    r = await post(key=k)
    assert r.status_code == 201, r.text
    s = r.json()
    again = await post(key=k)
    assert again.json()["id"] == s["id"] and again.headers["Idempotent-Replayed"] == "true"
    (d,) = await documents(client, h, s["id"])
    assert (d["document_date"], d["reporting_period"]) == (str(clock.today), p1)
    assert (await copy(client, h, d["id"]))["invoice"]["supply_date"] == body["supply_date"]                # printed on the invoice
    assert (await paper(client, h, p0))["rows"] == []
    c = (await client.get("/api/gst/corrections", headers=h, params={"period": p0})).json()
    assert [(x["kind"], x["period"], x["target_period"], x["status"], x["sale_id"]) for x in c] == [
        ("missed_sale", p0, p1, "open", s["id"])]
    e = codes(await month(client, h, p1))["missed_sale"]
    assert (e["type"], e["amount"]) == ("information", "2500.00")
    # The ordinary way still refuses an earlier month.
    assert (await save(client, h, bill(cust, ids, bill_date=body["supply_date"]))).status_code in (409, 422)
    clock.go(2, 5)
    await file(client, h, p0, reason="Nothing was sold in the register")
    await file(client, h, p1, reason="The accountant accepts it")
    assert (await client.get("/api/gst/corrections", headers=h, params={"period": p0})).json()[0]["status"] == "reported"


@pytest.mark.parametrize("kind", ["new", "repair"])
async def test_a_forgotten_order_delivery_is_entered_as_a_missed_sale(client, h, clock, kind):
    """The order's own bill, dated today with its real date: the advance, the pieces and the order follow it once."""
    from tests import test_product_orders as O
    from tests.test_purchase_transaction_type import _ctx
    from tests.test_repair_orders import repair
    p0, p1 = clock.period(0), clock.period(1)
    c, soon = await _ctx(client, h), str(clock.month(1))
    cust = await customer(client, h, **ADDRESS)
    if kind == "new":
        o = await O.ready(client, h, c, cust=cust, delivery_date=soon)
        sell = {"lines": [{"product_id": x["product_id"], "order_price": "5150"} for x in (
            await client.get(f"/api/orders/{o['id']}/delivery", headers=h)).json()["lines"]]}
    else:
        o = await repair(client, h, c, cust=cust, delivery_date=soon)
        sell = {"repair_charge": "5000"}
    clock.go(1, 6)
    body = {**bill(cust, [], order_id=o["id"], **sell), "reason": "Handed over, the bill was forgotten"}
    body.pop("silver_rate")

    async def post(day, k=None):
        return await client.post("/api/sales/missed", headers={**h, "Idempotency-Key": k or _key()}, json={**body, "supply_date": str(day)})
    first = clock.month(0)
    r = await post(first)                                                                    # taken on the 10th
    assert r.status_code == 422 and "taken" in r.json()["details"]["field_errors"]["supply_date"]
    k = _key()
    r = await post(first.replace(day=20), k)
    assert r.status_code == 201, r.text
    s = r.json()
    assert (await post(first.replace(day=20), k)).json()["id"] == s["id"]
    assert (s["order_id"], s["order_advance"], (await O.get(client, h, o["id"]))["status"]) == (
        o["id"], "2000.00" if kind == "new" else "300.00", "delivered")
    (d,) = await documents(client, h, s["id"])
    assert (d["document_date"], d["reporting_period"], d["taxable"]) == (str(clock.today), p1, "5000.00")
    assert (await paper(client, h, p0))["rows"] == []
    e = codes(await month(client, h, p1))["missed_sale"]
    assert (e["type"], e["amount"]) == ("information", "5000.00")
    assert (await post(first.replace(day=20))).status_code == 409                             # delivered once


async def test_an_open_point_stays_with_its_own_month(client, h, clock):
    """Neither a new month nor a return filed for another one hides it. What is only to know is not carried."""
    from tests import test_gst_dealer_silver as T
    p0, p1, p2 = (clock.period(n) for n in range(3))
    a = await pieces(client, h, "1000", "300")
    s = await saved(client, h, bill(await customer(client, h), a))
    await edited(client, h, s, remove_product_ids=[a[1]])
    await T.rate(client, h, clock.today, 185)
    await T._save(client, h, await T.dealer_of(client, h, credit_metal="500"), [T.opening(metal_by_metal=100)], **T.grams(100))
    gap = "silver_without_invoice"
    first = codes(await month(client, h, p0))
    assert (first[gap]["type"], first["revised_consumer_invoices"]["type"]) == ("to_explain", "information")
    for n in (1, 2):
        clock.go(n, 5)
        await saved(client, h, bill(await customer(client, h), await pieces(client, h, "700")))
        now = codes(await month(client, h, p0))
        assert all(now[k] == first[k] for k in (gap, "revised_consumer_invoices"))
    r = await client.get("/api/gst/months", headers=h)
    assert {m["period"]: m["status"] for m in r.json()}[p0] == "ended", r.text
    await file(client, h, p0, reason="The accountant had filed it already")
    assert codes(await month(client, h, p0))[gap]["state"] == "open"                                  # filing settles nothing
    for p in (p1, p2):
        found = codes(await month(client, h, p))
        assert (found[gap]["period"], found[gap]["carried"], found[gap]["state"], found[gap]["type"]) == (p0, True, "open", "to_explain")
        assert "revised_consumer_invoices" not in found


async def test_a_gift_on_a_cancelled_bill_is_listed_until_it_comes_back(client, h, clock):
    from tests.test_gst_gifts import back, give
    p0 = clock.period(0)
    sold, given, other = await pieces(client, h, "1000", "300", "300")
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [sold]))
    tags = [(await _db(lambda x: x.get(Product, i))).tag_number for i in (given, other)]
    (g,) = await give(client, h, s["id"], tag_number=tags[0], issue_date=str(clock.today))
    kept = next(x for x in await give(client, h, s["id"], tag_number=tags[1], issue_date=str(clock.today)) if x["id"] != g["id"])
    await back(client, h, s["id"], g["id"])                                   # this one came back before
    assert (await cancel(client, h, s["id"], items_returned=True)).status_code == 200

    async def listed():
        return [e["entity_id"] for e in (await month(client, h, p0))["exceptions"] if e["code"] == "gift_on_cancelled_bill"]
    assert await listed() == [kept["id"]]
    await back(client, h, s["id"], kept["id"])
    assert await listed() == []


async def test_a_tax_type_corrected_after_the_month_is_on_record(client, h, clock):
    p0, p1 = clock.period(0), clock.period(1)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    clock.go(1, 6)
    r = await correct(client, h, s, supply="inter", **SENT)
    assert r.status_code == 200, r.text
    c = (await client.get("/api/gst/corrections", headers=h, params={"period": p0})).json()
    assert [(x["kind"], x["period"], x["target_period"], x["route"]) for x in c] == [("tax_type", p0, p1, "credit_note")]
    assert of(c[0]["filed"]) == figures(1000) and of(c[0]["correct"]) == figures(1000, igst=True)
    p = await paper(client, h, p1)
    assert of(p["total"]) == {"taxable": "0.00", "cgst": "-15.00", "sgst": "-15.00", "igst": "30.00"}
    assert "tax_type_corrected" in codes(await month(client, h, p1))


# ------------------------------------------------------------------ safeguards
async def test_two_admins_record_one_filing(client, h, clock):
    p0 = clock.period(0)
    cust = await customer(client, h)
    await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    clock.go(1, 11)
    await review(client, h, p0)
    version = (await month(client, h, p0))["version"]
    body = {"form": "GSTR1", "arn": "AA3600000002", "filed_on": str(clock.today), "portal": figures(1000), "version": version}
    rs = await asyncio.gather(*(client.post(f"/api/gst/months/{p0}/filings", headers=h, json=body) for _ in range(3)))
    assert sorted(r.status_code for r in rs) == [201, 409, 409], [r.text for r in rs]
    assert len((await month(client, h, p0))["filings"]) == 1


async def test_a_review_and_a_changed_bill_at_the_same_time(client, h, clock):
    """Whichever comes first, the month's figures and the bill agree, and nothing is added to the ended month."""
    p0 = clock.period(0)
    cust = await customer(client, h, **ADDRESS)
    ids = await pieces(client, h, "1000", "500")
    s = await saved(client, h, bill(cust, ids))
    clock.go(1, 11)
    version = (await month(client, h, p0))["version"]
    a, b = await asyncio.gather(
        client.post(f"/api/gst/months/{p0}/review", headers=h, json={"version": version, "note": ""}),
        sale_edit(client, h, s, remove_product_ids=[ids[1]]))
    assert (a.status_code, b.status_code) == (200, 200), (a.text, b.text)
    assert of((await paper(client, h, p0))["total"]) == figures(1500)
    assert of((await paper(client, h, clock.period(1)))["total"]) == figures(-500)
    for p in (p0, clock.period(1)):
        all_agree(await month(client, h, p), waiting=[2])


async def test_the_database_keeps_what_was_filed(client, h, clock):
    from app.core.database import engine
    p0 = clock.period(0)
    cust = await customer(client, h)
    await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    clock.go(1, 11)
    await file(client, h, p0, reason="Filed without review")
    for sql in ("UPDATE gst_period_filings SET arn = 'X'", "DELETE FROM gst_period_filings", "DELETE FROM gst_filing_documents",
                "UPDATE gst_filing_documents SET included = NOT included", "DELETE FROM gst_corrections",
                "DELETE FROM gst_exception_notes"):
        table = sql.split()[-1] if sql.startswith("DELETE") else sql.split()[1]
        async with engine.connect() as c:
            if not (await c.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one():
                continue
            with pytest.raises(DatabaseError):
                await c.execute(text(sql))


async def test_random_work_over_three_months_agrees_everywhere(client, h, clock):
    """New bills, edits, cancellations and tax type corrections at random: every check agrees and the three returns add up
    to the bills."""
    rnd = random.Random(20261226)
    who = [await customer(client, h, **ADDRESS) for _ in range(2)]
    live: dict[int, dict] = {}
    for n in range(3):
        clock.go(n, 8)
        for _ in range(9):
            act = rnd.random()
            if act < 0.4 or not live:
                ids = await pieces(client, h, *[f"{rnd.randint(200, 90000)}.{rnd.randint(0, 99):02d}" for _ in range(2)])
                extra = {"b2b": True, "buyer_gstin": SAME_STATE} if rnd.random() < 0.4 else {}
                s = await saved(client, h, bill(rnd.choice(who), ids, discount_mode="percent",
                                                discount_pct=f"{rnd.randint(0, 900) / 100}", **extra))
                live[s["id"]] = s
                continue
            s = live[rnd.choice(sorted(live))]
            if act < 0.55:
                assert (await cancel(client, h, s["id"], items_returned=True)).status_code == 200
                del live[s["id"]]
            elif act < 0.7:
                other = dict(supply="inter", **SENT) if s["supply"] == "intra" else dict(supply="intra")
                r = await correct(client, h, s, **other)
                assert r.status_code == 200, r.text
                live[s["id"]] = r.json()
            elif act < 0.85 and len(on := [i["product_id"] for i in s["items"] if i["is_active"]]) > 1:
                live[s["id"]] = await edited(client, h, s, remove_product_ids=on[:1])
            else:
                live[s["id"]] = await edited(client, h, s, discount_mode="percent", discount_pct=f"{rnd.randint(0, 900) / 100}",
                                             final_amount=None)
    clock.go(2, 20)
    total = dict.fromkeys(KEYS, D(0))
    for n in range(3):
        all_agree(await month(client, h, clock.period(n)), waiting=[2])
        p = (await paper(client, h, clock.period(n)))
        assert {k: sum(D(t[k]) for t in p["tables"]) for k in KEYS} == {k: D(p["total"][k]) for k in KEYS}
        for k in KEYS:
            total[k] += D(p["total"][k])
    now = [(await client.get(f"/api/sales/{i}", headers=h)).json() for i in live]
    assert total == {k: sum((D(s["taxable_value" if k == "taxable" else k]) for s in now), D(0)) for k in KEYS}


# ------------------------------------------------------------------ who may do what; the pack
async def accountant(client, h) -> dict:
    import uuid
    role = next(r for r in (await client.get("/api/rbac/roles", headers=h)).json() if r["name"] == "Accountant")
    name = f"acc{uuid.uuid4().hex[:8]}"
    r = await client.post("/api/rbac/users", headers=h, json={"username": name, "password": "Passw0rd123", "full_name": "The Accountant",
                                                              "role_id": role["id"], "permission_codes": []})
    assert r.status_code == 201, r.text
    return _h((await client.post("/api/auth/login", data={"username": name, "password": "Passw0rd123"})).json()["access_token"])


async def test_the_accountant_reads_and_exports_and_changes_nothing(client, h, clock):
    from app.audit.models import AuditLog
    p0 = clock.period(0)
    cust = await customer(client, h, name="Pack Customer", **ADDRESS)
    mobile = (await client.get(f"/api/customers/{cust}", headers=h)).json()["mobile"]
    s = await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    who = await accountant(client, h)
    me = (await client.get("/api/auth/me", headers=who)).json()
    assert sorted(me["permissions"]) == ["gst:export", "gst:import_2b", "gst:read"]
    for url in ("overview", "months", f"months/{p0}", f"months/{p0}/gstr1", f"months/{p0}/gstr3b", "corrections", "documents",
                f"registers/purchases?period={p0}", f"registers/dealer-credit-notes?period={p0}"):
        assert (await client.get(f"/api/gst/{url}", headers=who)).status_code == 200, url
    (d,) = (await client.get("/api/gst/documents", headers=who, params={"period": p0, "status": "current"})).json()["items"]
    assert (await client.get(f"/api/gst/documents/{d['id']}", headers=who)).status_code == 200
    r = await client.get(f"/api/gst/months/{p0}/pack", headers=who)
    assert r.status_code == 200, r.text
    pack = r.json()
    names = [x["name"] for x in pack["sheets"]]
    assert {"Sales", "Credit Notes", "Purchases", "GSTR-1 tables", "GSTR-3B", "Credit use", "GST payments", "GSTR-3B open points",
            "Input credit register", "GSTR-2B reconciliation", "180 days", "Reversals and reclaims", "Blocked GST", "Reverse charge", "Reconciliation", "Open points"
            } <= set(names) and "For the accountant" not in names and all(len(n) <= 31 for n in names)
    assert all(len(row) == len(x["columns"]) for x in pack["sheets"] for row in x["rows"])
    assert mobile not in r.text and "purchase_value" not in r.text and "markup" not in r.text
    assert "Not a filed return." in pack["heading"][-1] and pack["status"] == "Month still running"
    assert (await _db(lambda s: _rows(s, select(func.count()).select_from(AuditLog).where(
        AuditLog.entity_type == "gst_pack", AuditLog.action == "export"))))[0][0] >= 1
    for url, body in ((f"months/{p0}/review", {"version": 0}), (f"months/{p0}/reopen", {"version": 1, "reason": "Second look"}),
                      (f"months/{p0}/filings", {}), (f"months/{p0}/notes", {}), ("corrections", {}),
                      ("corrections/1/withdraw", {}), ("options", {})):
        assert (await client.post(f"/api/gst/{url}", headers=who, json=body)).status_code == 403, url
    assert (await client.get(f"/api/sales/{s['id']}", headers=who)).status_code == 403
    assert (await client.post("/api/sales/missed", headers=who, json={})).status_code == 403


async def test_reading_does_not_allow_exporting(client, h, clock):
    from tests.test_inventory_edit import _user
    who = await _user(client, h, ["gst:read"])
    assert (await client.get(f"/api/gst/months/{clock.period(0)}", headers=who)).status_code == 200
    assert (await client.get(f"/api/gst/months/{clock.period(0)}/pack", headers=who)).status_code == 403
    assert (await client.get("/api/gst/overview", headers=await _user(client, h, ["sale:read"]))).status_code == 403


async def test_an_answer_of_the_accountant_is_kept_with_its_history(client, h, clock):
    """The program no longer asks for answers (owner 2026-12-28). One that was entered before still settles its point and shows
    who gave it, and a point that is only to know since then is not brought back by an older filing."""
    from app.modules.gst import reconcile
    from app.modules.gst.return_models import POSITION, GstExceptionNote
    from tests import test_gst_dealer_silver as T
    from tests.gst_register import _add
    for path in ("points", "points/1"):
        assert (await client.get(f"/api/gst/{path}", headers=h)).status_code == 404
    p0 = clock.period(0)
    await T.rate(client, h, clock.today, 185)
    await T._save(client, h, await T.dealer_of(client, h, credit_metal="500"), [T.opening(metal_by_metal=100)], **T.grams(100))
    e = codes(await month(client, h, p0))["silver_without_invoice"]
    await _db(lambda s: _add(s, GstExceptionNote(
        period=p0, code=e["code"], entity_type=e["entity_type"], entity_id=e["entity_id"], amount=None, state=POSITION, note="Not needed here",
        given_by="The accountant", given_on=clock.today, reference="Letter 9", created_by=1)))
    e = codes(await month(client, h, p0))["silver_without_invoice"]
    assert (e["state"], e["note"]) == ("explained", f"Not needed here (The accountant, {clock.today:%d-%m-%Y}, Letter 9)")
    older = reconcile.ExceptionRow.model_validate({**e, "code": "repair_advance", "type": "statutory", "point": 4, "given_by": "", "reference": ""})
    assert not older.stops_review and older.code in reconcile.ANSWERED


async def test_before_the_start_there_is_no_month(client, h):
    from tests.gst_register import clean
    await clean()
    r = (await client.get("/api/gst/overview", headers=h)).json()
    assert r["starts_on"] is None and r["months"] == [] and (await client.get("/api/gst/months", headers=h)).json() == []
    r = await client.post("/api/sales/missed", headers={**h, "Idempotency-Key": _key()}, json={
        **bill(1, [1]), "supply_date": "2026-01-01", "reason": "Not entered"})
    assert r.status_code == 409


# ------------------------------------------------------------------ registers and the documents list
async def test_the_documents_list_gives_a_month_and_its_totals(client, h, clock):
    p0 = clock.period(0)
    cust = await customer(client, h)
    ids = await pieces(client, h, "1000", "500")
    s = await saved(client, h, bill(cust, ids))
    s = await edited(client, h, s, remove_product_ids=[ids[1]])
    await saved(client, h, bill(cust, await pieces(client, h, "2000")))
    r = (await client.get("/api/gst/documents", headers=h, params={"period": p0, "doc_type": "INV", "status": "current"})).json()
    assert r["total"] == 2 and r["totals"] == {**figures(3000), "total": "3090.00"}
    assert (await client.get("/api/gst/documents", headers=h, params={"period": p0, "doc_type": "INV"})).json()["total"] == 3


async def test_a_voucher_row_shows_weight_rate_and_how_it_was_paid(client, h, clock):
    s = await saved(client, h, bill(await customer(client, h), await pieces(client, h, "10000"), due_date=None, excess_settlement="cash",
                                    excess_payout_mode="Cash", exchange=[exchange_row(gross_wt="150", less_wt="0", purity_pct="100", rate_per_g="80")]))
    rows = (await client.get("/api/gst/documents", headers=h, params={"period": clock.period(0), "doc_type": "PV"})).json()["items"]
    (r,) = [x for x in rows if x["sale_id"] == s["id"]]
    assert (r["total"], D(r["grams"]), r["payout"]) == ("12000.00", 150, "set off + paid by Cash")


async def test_silver_given_while_two_sales_is_off_is_listed_with_its_grams(client, h, clock):
    from tests import test_gst_dealer_silver as T
    p0 = clock.period(0)
    await T.rate(client, h, clock.today, 185)
    dealer = await T.dealer_of(client, h, credit_metal="500")
    t = await T._save(client, h, dealer, [T.opening(metal_by_metal=500)], **T.grams(500))
    t = await T.amend(client, h, t, [T.opening(metal_by_metal=400)], **T.grams(400))
    (e,) = [x for x in (await month(client, h, p0))["exceptions"] if x["code"] == "silver_without_invoice"]
    assert (e["ref"], e["type"], e["text"]) == (t["txn_no"], "to_explain", f"{t['txn_no']}: 400.000 g.")
