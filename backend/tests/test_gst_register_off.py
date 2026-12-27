"""The GST register switched off and on again (owner 2026-12-27): Admin only, with a reason; nothing is left out silently;
the missing invoices are shown first and then made once each, dated as their bills and issued when they really are."""
import asyncio
import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.common import dates
from tests.gst_register import bill, clock, documents, filing_clock, option  # noqa: F401
from tests.test_gst_registration import _enter
from tests.test_gst_sale_documents import edited, pieces
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h
from tests.test_sales import _db, balance, cancel, customer, exchange_row, saved

pytestmark = pytest.mark.asyncio
D = Decimal
URL = "/api/gst"


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


async def switch(client, h, value, status=201, reason="Working in Zinger for now"):
    r = await client.post(f"{URL}/options", headers=h, json={"option_key": "register", "value": value, "reason": reason})
    assert r.status_code == status, r.text
    return r.json()


async def state(client, h) -> tuple:
    s = (await client.get(f"{URL}/state", headers=h)).json()
    return s["starts_on"], s["active"], s["register_on"]


async def get(client, h, path, **params):
    r = await client.get(f"{URL}/{path}", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def missed(client, h, ids) -> dict[int, dict]:
    return {x["sale_id"]: x for x in (await get(client, h, "missed-invoices"))["items"] if x["sale_id"] in ids}


async def make(client, h, *ids, status=201):
    r = await client.post(f"{URL}/missed-invoices", headers=h, json={"sale_ids": list(ids)})
    assert r.status_code == status, r.text
    return r.json()


async def excluded(client, h, *ids, kind="sale") -> dict[int, dict]:
    rows = (await get(client, h, "excluded", page_size=200))["items"]
    return {x["entity_id"]: x for x in rows if x["entity_type"] == kind and x["entity_id"] in ids}


async def test_only_the_admin_switches_the_register_and_gives_a_reason(client, h, clock):  # noqa: F811
    staff = await _user(client, h, ["gst:read", "gst:settings"])
    r = await switch(client, staff, "off", 403)
    assert "Only the Admin" in r["message"]
    r = await client.post(f"{URL}/options", headers=staff, json={"option_key": "cash_limit", "value": "9000", "reason": "Allowed for them"})
    assert r.status_code == 201, r.text                                           # the other settings are theirs, as before
    for reason in ("", "   ", "abc"):
        await switch(client, h, "off", 422, reason=reason)
    assert await state(client, h) == (str(clock.first), True, True)
    await switch(client, h, "off")
    assert await state(client, h) == (str(clock.first), True, False)              # the months it has run stay in it
    assert "already" in (await switch(client, h, "off", 409))["message"]
    (last, *_) = [x for x in await get(client, h, "options/history") if x["option_key"] == "register"]
    assert last["value"].startswith("off") and last["reason"] == "Working in Zinger for now" and last["by"] and last["at"]


async def test_bills_saved_while_it_is_off_get_their_invoice_later_once(client, h, clock):  # noqa: F811
    cust = await customer(client, h)
    ids = await pieces(client, h, "1000", "2000", "3000", "4000", "5000", "6000")
    before = await saved(client, h, bill(cust, ids[:1]))                          # invoiced while it was on
    clock.go(0, 12)
    await switch(client, h, "off")
    a, b, c = [await saved(client, h, bill(cust, [i])) for i in ids[1:4]]
    swap = await saved(client, h, bill(cust, ids[4:5], exchange=[exchange_row()]))
    after = await saved(client, h, bill(cust, ids[5:]))
    off = [a["id"], b["id"], c["id"], swap["id"], after["id"]]
    # The bill itself is as always, with its GST; only the locked copy of the register is missing, and that is on record.
    assert (a["taxable_value"], a["cgst"], a["sgst"]) == ("2000.00", "30.00", "30.00") and await documents(client, h, a["id"]) == []
    out = await excluded(client, h, *off)
    assert len(out) == 5 and {(x["state"], x["saved_by"] != "", x["invoiced_at"]) for x in out.values()} == {("missing", True, None)}
    assert (out[a["id"]]["ref"], out[a["id"]]["date"], out[a["id"]]["taxable"], out[a["id"]]["tax"]) == (
        a["bill_no"], str(clock.today), "2000.00", "60.00")
    month = await get(client, h, f"months/{clock.period(0)}")
    assert {a["bill_no"], after["bill_no"]} <= {e["ref"] for e in month["exceptions"] if e["code"] == "bill_without_invoice"}
    view = await get(client, h, "overview")
    assert view["register_on"] is False and view["missed_invoices"] >= 5
    # Off: nothing is made. An invoice issued before follows its normal rules, also while the register is off.
    assert "switched off" in (await make(client, h, a["id"], status=409))["message"]
    first = await documents(client, h, before["id"])
    # The bills change as usual; one is cancelled.
    clock.go(0, 15)
    await edited(client, h, b, discount_mode="final", final_amount="3000.00")
    r = await cancel(client, h, c["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert await documents(client, h, b["id"]) == [] == await documents(client, h, c["id"])

    clock.go(0, 20)
    await switch(client, h, "on", reason="Everything is in the ERP now")
    assert await state(client, h) == (str(clock.first), True, True)
    assert await documents(client, h, a["id"]) == []                              # nothing is made by itself: first the preview
    seen, due = await missed(client, h, off), await balance(client, h, cust)
    assert set(seen) == {a["id"], b["id"], swap["id"], after["id"]} and all(x["can_make"] and not x["why_not"] for x in seen.values())
    assert (seen[a["id"]]["bill_date"], seen[a["id"]]["taxable"], seen[a["id"]]["tax"], seen[a["id"]]["total"]) == (
        str(clock.month(0).replace(day=12)), "2000.00", "60.00", "2060.00")
    assert seen[b["id"]]["total"] == "3000.00"                                    # as the bill is now
    reader = await _user(client, h, ["gst:read"])
    assert set(await missed(client, reader, off)) == set(seen)
    await make(client, reader, a["id"], status=403)

    rest = await make(client, h, a["id"], b["id"], swap["id"])
    assert {x["sale_id"] for x in rest["items"]} & set(off) == {after["id"]}
    day = str(clock.month(0).replace(day=12))
    for s, total in ((a, "2060.00"), (b, "3000.00")):
        (d,) = await documents(client, h, s["id"])
        assert (d["doc_type"], d["doc_no"], d["document_date"], d["revision_no"], d["status"], d["total"]) == (
            "INV", s["bill_no"], day, 1, "issued", total)
    assert sorted(d["doc_type"] for d in await documents(client, h, swap["id"])) == ["INV", "PV"]
    # The date is the bill's; the time it was issued is the real one (the server's clock, not the test's).
    kept = await _db(lambda s: _created(s, a["id"]))
    assert abs(kept - dt.datetime.now(dt.timezone.utc)) < dt.timedelta(minutes=5)
    out = await excluded(client, h, *off)
    assert {i: out[i]["state"] for i in off} == {
        a["id"]: "invoiced", b["id"]: "invoiced", c["id"]: "cancelled", swap["id"]: "invoiced", after["id"]: "missing"}
    assert out[a["id"]]["invoiced_at"] and out[a["id"]]["taxable"] == "2000.00"   # the record itself never changes
    # Once more, and twice at the same time: no second invoice, and no other bill or balance moved.
    await make(client, h, a["id"], b["id"])
    await asyncio.gather(*(client.post(f"{URL}/missed-invoices", headers=h, json={"sale_ids": [after["id"]]}) for _ in range(2)))
    for s in (a, b, after):
        assert len(await documents(client, h, s["id"])) == 1
    assert await documents(client, h, before["id"]) == first and await balance(client, h, cust) == due
    # From now on it is an invoice like any other.
    await edited(client, h, a, discount_mode="final", final_amount="1957.00")
    assert [(d["revision_no"], d["status"]) for d in await documents(client, h, a["id"])] == [(1, "superseded"), (2, "issued")]


async def _created(s, sale_id):
    from app.modules.gst.document_models import GstDocument
    return (await s.execute(select(GstDocument.created_at).where(GstDocument.sale_id == sale_id))).scalar_one()


async def test_an_issued_invoice_is_corrected_as_usual_while_the_register_is_off(client, h, clock):  # noqa: F811
    cust, (a, b) = await customer(client, h), await pieces(client, h, "1000", "2000")
    s = await saved(client, h, bill(cust, [a, b]))
    await switch(client, h, "off")
    await edited(client, h, s, remove_product_ids=[b])
    assert [(d["revision_no"], d["status"], d["taxable"]) for d in await documents(client, h, s["id"])] == [
        (1, "superseded", "3000.00"), (2, "issued", "1000.00")]
    assert (await missed(client, h, [s["id"]])) == {} == await excluded(client, h, s["id"])
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert (await documents(client, h, s["id"]))[-1]["status"] == "cancelled"


async def test_a_month_waits_for_the_missing_invoices_and_a_filed_one_never_changes(client, h, filing_clock):  # noqa: F811
    from tests.test_gst_returns import file, review
    clock, p0 = filing_clock, filing_clock.period(0)  # noqa: F811
    cust, ids = await customer(client, h), await pieces(client, h, "1000", "2000", "3000")
    await saved(client, h, bill(cust, ids[:1]))
    await switch(client, h, "off")
    a, b = [await saved(client, h, bill(cust, [i])) for i in ids[1:]]
    clock.go(1, 5)
    # Before the month is reviewed every bill needs its invoice, or a written explanation.
    m = await get(client, h, f"months/{p0}")
    rows = {e["ref"]: e for e in m["exceptions"] if e["code"] == "bill_without_invoice"}
    assert set(rows) == {a["bill_no"], b["bill_no"]} and not m["may_review"] and "invoice" in " ".join(m["review_blockers"])
    await review(client, h, p0, status=409)
    r = await client.post(f"{URL}/months/{p0}/notes", headers=h, json={
        "keys": [rows[a["bill_no"]]["key"]], "state": "explained", "note": "Reported in Zinger"})
    assert r.status_code == 201, r.text
    await review(client, h, p0, status=409)                                       # the other one is still open
    # An earlier month's bill gets its invoice in its own month as long as that is open.
    await switch(client, h, "on")
    seen = await missed(client, h, [a["id"], b["id"]])
    assert [seen[x["id"]]["explained"] for x in (a, b)] == ["Reported in Zinger", ""]
    await make(client, h, b["id"])
    (d,) = await documents(client, h, b["id"])
    assert (d["doc_no"], d["document_date"], d["reporting_period"]) == (b["bill_no"], str(clock.month(0).replace(day=10)), p0)
    await review(client, h, p0)
    for step in ("reviewed", "filed"):
        x = (await missed(client, h, [a["id"]]))[a["id"]]
        assert (x["can_make"], x["why_not"]) == (False, f"The month {p0} is {step}")
        assert step in (await make(client, h, a["id"], status=409))["message"]
        if step == "reviewed":
            await file(client, h, p0)
    total = (await get(client, h, f"months/{p0}/gstr1"))["total"]
    await switch(client, h, "off")
    await switch(client, h, "on")
    assert await documents(client, h, a["id"]) == [] and (await get(client, h, f"months/{p0}/gstr1"))["total"] == total
    assert (await excluded(client, h, a["id"]))[a["id"]]["state"] == "explained"
    # All or nothing: with one that cannot be made, none is.
    await switch(client, h, "off")
    c = await saved(client, h, bill(cust, await pieces(client, h, "4000")))
    await switch(client, h, "on")
    assert "Nothing was made" in (await make(client, h, c["id"], a["id"], status=409))["message"]
    assert await documents(client, h, c["id"]) == []


async def test_silver_given_while_it_is_off_is_on_record_and_purchases_keep_their_gst(client, h, clock):  # noqa: F811
    from tests import test_gst_dealer_silver as T
    from tests.test_purchase_transaction_type import _create, _ctx, _post, cgst_sgst, gm_line, payload
    await option("metal_two_supply", "on", clock.first)
    await option("reverse_charge", "on", clock.first)
    await T.rate(client, h, clock.today, 190)
    did = await T.dealer_of(client, h, credit_metal="100", credit_value="5000")
    mine = await T._save(client, h, did, [T.opening(metal_by_metal=10)], **T.grams(10))
    assert [x["doc_type"] for x in await T.docs_of(client, h, mine["id"])] == ["MI"]
    await switch(client, h, "off")
    s = await get(client, h, "state")
    assert (s["metal_two_supply"], s["reverse_charge"]) == (False, False)
    t = await T._save(client, h, did, [T.opening(metal_by_metal=20)], **T.grams(20))
    assert await T.docs_of(client, h, t["id"]) == [] and t["metal_two_supply"] is False
    out = (await excluded(client, h, t["id"], kind="dealer_transaction"))[t["id"]]
    assert (out["entity_type"], out["ref"], D(out["pure_wt"]), out["state"]) == ("dealer_transaction", t["txn_no"], D(20), "missing")
    m = await get(client, h, f"months/{clock.period(0)}")
    assert t["txn_no"] in {e["ref"] for e in m["exceptions"] if e["code"] == "silver_without_invoice"}
    # What was issued before is corrected as usual.
    await T.amend(client, h, mine, [T.opening(metal_by_metal=15)], **T.grams(15))
    assert [x["revision_no"] for x in await T.docs_of(client, h, mine["id"])] == [1, 2]
    # The GST of a purchase is saved as always. One under reverse charge needs its Self-Invoice, so it waits for the register.
    c = await _ctx(client, h)
    body = payload(c, [gm_line(c)], transaction_date=str(clock.today), credit_date=str(clock.today), dealer_id=did, **cgst_sgst(c))
    p = await _post(client, h, (await _create(client, h, body))["id"])
    assert D(p["tax_amount"]) == D("29.26") and p["items"][0]["hsn"]["label"] == "7113"
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], dealer_id=await T.dealer_of(client, h, gstin=""),
                          reverse_charge=True, invoice_no="RC-1", transaction_date=str(clock.today), credit_date=str(clock.today)))
    assert r.status_code == 422, r.text


async def test_before_the_register_nothing_is_missing(client, h):
    """Never switched on: bills are not on any list, as before."""
    from tests.gst_register import clean
    await clean()
    await _enter(client, h)
    try:
        s = await saved(client, h, bill(await customer(client, h), await pieces(client, h, "1000")))
        assert (await get(client, h, "missed-invoices"))["total"] == 0 and await excluded(client, h, s["id"]) == {}
        view = await get(client, h, "overview")
        assert (view["starts_on"], view["register_on"], view["missed_invoices"]) == (None, False, 0)
        assert {"dealers", "purchases"} <= set(view["missing"])                  # what the Missing details screen showed
        # Switched on during the day: the bills of that day are in the register's first day, so they are shown too.
        await switch(client, h, "on")
        assert (await missed(client, h, [s["id"]]))[s["id"]]["can_make"] and await state(client, h) == (str(dates.business_today()), True, True)
    finally:
        await clean()


async def test_a_register_that_starts_inside_a_month_counts_from_its_first_day(client, h, clock):  # noqa: F811
    """Owner 2026-12-28: what was saved earlier in that month is on no GST list and in no check. The same records of a later
    day are, and a purchase from before the start still counts once it is added to the input credit register by hand."""
    from sqlalchemy import update

    from app.modules.gst.document_models import GstOption
    from tests import test_gst_dealer_silver as T
    from tests.test_purchase_returns import _one, untagged
    from tests.test_purchase_transaction_type import _create, _ctx, _post, cgst_sgst, gm_line, payload
    from tests.test_repair_orders import repair
    start, p0 = clock.first.replace(day=15), clock.period(0)
    await _db(lambda s: s.execute(update(GstOption).where(GstOption.option_key == "register").values(valid_from=start)))
    c, cust = await _ctx(client, h), await customer(client, h)
    did = await T.dealer_of(client, h, credit_metal="500")
    soon = str(clock.month(1))

    async def records(day) -> dict:
        clock.go(0, day)
        await T.rate(client, h, clock.today, 185)
        body = payload(c, [gm_line(c)], transaction_date=str(clock.today), credit_date=str(clock.today), dealer_id=did, invoice_no=f"I-{day}",
                       supplier_invoice_date=str(clock.today), **cgst_sgst(c))
        p, q = [await _post(client, h, (await _create(client, h, {**body, "invoice_no": f"{n}-{day}"}))["id"]) for n in "IJ"]
        await _db(lambda s: s.execute(update(Purchase).where(Purchase.id.in_((p["id"], q["id"]))).values(supplier_gstin="")))
        return {"bill": (await saved(client, h, bill(cust, await pieces(client, h, "1000"))))["bill_no"], "purchase": p["receipt_no"], "id": p["id"],
                "return": (await _one(client, h, did, [untagged(p["items"][0]["id"], 1, "5")], method="value"))["return_no"],
                "silver": (await T._save(client, h, did, [T.opening(metal_by_metal=20)], **T.grams(20)))["txn_no"],
                "repair": (await repair(client, h, c, cust=cust, delivery_date=soon))["order_no"], "other": q["id"], "other_no": q["receipt_no"]}
    from app.modules.purchases.models import Purchase
    old, new = await records(5), await records(20)

    async def seen() -> set[str]:
        m = await get(client, h, f"months/{p0}")
        assert [(x["no"], x["problems"]) for x in m["checks"] if x["state"] == "differs"] == []
        rows = [*(await get(client, h, "registers/purchases", period=p0, page_size=200))["items"],
                *(await get(client, h, "registers/dealer-credit-notes", period=p0, page_size=200))["items"]]
        missing = (await get(client, h, "missing"))["purchases"]["items"]
        return ({e["ref"] for e in m["exceptions"]} | {r.get("ref") or r["return_no"] for r in rows}
                | {x["name"].split(" · ")[0] for x in missing} | {x["bill_no"] for x in (await get(client, h, "missed-invoices"))["items"]})
    refs = await seen()
    assert {new[k] for k in ("purchase", "return", "silver", "repair", "other_no")} <= refs
    assert not {old[k] for k in ("bill", "purchase", "return", "silver", "repair", "other_no")} & refs
    three = {x["code"]: x["count"] for x in (await get(client, h, f"months/{p0}/gstr3b"))["missing"]}
    assert (three["silver_without_invoice"], three["repair_advances"]) == (1, 1)

    # The Admin says the earlier purchase still counts: it is on the lists again, and so is its return.
    r = await client.post(f"{URL}/earlier-purchases", headers=h, json={"purchase_id": old["id"], "reason": "Its credit was not claimed yet"})
    assert r.status_code == 201, r.text
    refs = await seen()
    assert {old["purchase"], old["return"]} <= refs and not {old[k] for k in ("bill", "silver", "repair", "other_no")} & refs
