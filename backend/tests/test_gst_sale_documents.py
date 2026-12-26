"""Tax documents of a bill (GST Phase 1B): the invoice, its revisions within the month, and the Credit Note, Debit Note
and added invoice after the month. The figures of the design's examples 1 to 7."""
import asyncio
import random
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tests.gst_register import GSTIN, OTHER_STATE, SAME_STATE, bill, clock, copy, documents, net, option, short  # noqa: F401
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _db, _key, balance, cancel, customer, exchange_row, save, saved, weight_pieces

pytestmark = pytest.mark.asyncio
D = Decimal
ADDRESS = {"address": "12 Test Street", "city": "Hyderabad", "state": "Telangana"}


async def pieces(client, h, *prices):
    """One silver piece for each fixed price (its taxable value)."""
    c = await _ctx(client, h)
    ids = await weight_pieces(client, h, c, len(prices))
    from tests.test_sales import _set
    for pid, price in zip(ids, prices):
        await _set(pid, sale_price=D(price))
    return ids


async def sale_edit(client, h, sale, key=None, preview=False, **kw):
    body = {"discount_mode": sale["discount_mode"], "discount_pct": sale["discount_pct"],
            "final_amount": sale["final_amount"], **kw}
    if preview:
        r = await client.post(f"/api/sales/{sale['id']}/edit-preview", headers=h, json=body)
    else:
        body = {"reason": "Customer changed the items", "due_date": sale["due_date"], "remark": sale["remark"], **body}
        if body.get("remove_product_ids"):
            body.setdefault("items_returned", True)
        r = await client.post(f"/api/sales/{sale['id']}/edit", headers={**h, "Idempotency-Key": key or _key()}, json=body)
    return r


async def edited(client, h, sale, **kw):
    r = await sale_edit(client, h, sale, **kw)
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_bill_before_the_register_has_no_document(client, admin_token):
    h = _h(admin_token)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    assert await documents(client, h, s["id"]) == []


async def test_a_new_bill_makes_its_invoice(client, admin_token, clock):
    h = _h(admin_token)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, await pieces(client, h, "10000"), due_date=None, payments=[
        {"mode": "Cash", "amount": "10300"}]))
    (d,) = await documents(client, h, s["id"])
    assert short([d]) == [("INV", 1, "issued", "10000.00", "300.00", "10300.00")]
    assert (d["doc_no"], d["document_date"], d["reporting_period"], d["place_of_supply"], d["supply"]) == (
        s["bill_no"], str(clock.today), clock.period(), "36-Telangana", "intra")
    c = await copy(client, h, d["id"])
    assert (c["invoice"]["bill_no"], c["invoice"]["bill_total"], c["invoice"]["seller"]["gstin"],
            c["invoice"]["place_of_supply"]) == (s["bill_no"], "10300.00", GSTIN, "36-Telangana")
    printed = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()
    assert printed["document_id"] == d["id"] and printed["invoice"] == c["invoice"]


async def test_within_the_month_a_change_revises_the_invoice(client, admin_token, clock):
    h = _h(admin_token)
    cust = await customer(client, h)
    ids = await pieces(client, h, "4000", "2000", "3000")
    s = await saved(client, h, bill(cust, ids[:2]))
    clock.go(0, 20)
    p = (await sale_edit(client, h, s, preview=True, remove_product_ids=[ids[1]], add_lines=[
        {"product_id": ids[2]}])).json()
    assert [(x["kind"], x["number"], x["taxable"], x["total"]) for x in p["documents"]] == [
        ("revision", s["bill_no"], "7000.00", "7210.00")], p
    s = await edited(client, h, s, remove_product_ids=[ids[1]], add_lines=[{"product_id": ids[2]}])
    rows = await documents(client, h, s["id"])
    assert short(rows) == [("INV", 1, "superseded", "6000.00", "180.00", "6180.00"),
                           ("INV", 2, "issued", "7000.00", "210.00", "7210.00")]
    assert {(r["doc_no"], r["document_date"]) for r in rows} == {(s["bill_no"], str(clock.month(0).replace(day=10)))}
    # Payment terms and remarks are not part of the tax document.
    s = await edited(client, h, s, remark="Call before coming")
    assert len(await documents(client, h, s["id"])) == 2
    # Cancelled in the month: the number stays, nothing else is issued.
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert short(await documents(client, h, s["id"]))[1] == ("INV", 2, "cancelled", "7000.00", "210.00", "7210.00")


async def test_after_the_month_less_is_a_credit_note_and_more_an_added_invoice(client, admin_token, clock):
    """Examples 4 and 5: remove 2,000; add 3,000."""
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    ids = await pieces(client, h, "4000", "2000", "3000")
    s = await saved(client, h, bill(cust, ids[:2]))
    clock.go(1, 5)
    p = (await sale_edit(client, h, s, preview=True, remove_product_ids=[ids[1]])).json()
    assert [(x["kind"], x["taxable"], x["tax"], x["total"]) for x in p["documents"]] == [
        ("credit_note", "2000.00", "60.00", "2060.00")] and p["warnings"] == []
    s = await edited(client, h, s, remove_product_ids=[ids[1]])
    inv, cn = await documents(client, h, s["id"])
    assert short([inv, cn]) == [("INV", 1, "issued", "6000.00", "180.00", "6180.00"),
                                ("CN", 1, "issued", "2000.00", "60.00", "2060.00")]
    assert cn["doc_no"].startswith("CN") and cn["reporting_period"] == clock.period(1)
    assert cn["links"] == [{"relation": "adjusts", "no": s["bill_no"], "date": inv["document_date"]}]
    s = await edited(client, h, s, add_lines=[{"product_id": ids[2]}])
    extra = (await documents(client, h, s["id"]))[2]
    assert short([extra]) == [("INV", 1, "issued", "3000.00", "90.00", "3090.00")]
    assert extra["doc_no"] != s["bill_no"] and extra["document_date"] == str(clock.today)
    assert extra["links"][0]["relation"] == "added_to"
    c = (await copy(client, h, extra["id"]))["invoice"]
    assert (c["bill_no"], c["added_to"], len(c["lines"]), c["bill_total"], c["payments"]) == (
        extra["doc_no"], s["bill_no"], 1, "3090.00", [])
    # The number is used: the next bill takes the one after it, and there is no second sale.
    nxt = await saved(client, h, bill(cust, await pieces(client, h, "500")))
    assert int(nxt["bill_no"][-5:]) == int(extra["doc_no"][-5:]) + 1
    total = await net(client, h, s["id"])
    assert (total["taxable"], total["total"]) == (D(s["taxable_value"]), D(s["bill_total"])) == (D("7000"), D("7210"))
    # Removed in the same month as it was added: the added invoice is cancelled, not credited.
    s = await edited(client, h, s, remove_product_ids=[ids[2]])
    assert [r[0:3] for r in short(await documents(client, h, s["id"]))] == [
        ("INV", 1, "issued"), ("CN", 1, "issued"), ("INV", 1, "cancelled")]
    # Full cancellation: a Credit Note for what is left.
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert short(await documents(client, h, s["id"]))[-1] == ("CN", 1, "issued", "4000.00", "120.00", "4120.00")
    assert set((await net(client, h, s["id"])).values()) == {D("0")}


async def test_a_smaller_discount_after_the_month_is_a_debit_note(client, admin_token, clock):
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "10000"), discount_mode="percent", discount_pct="10"))
    clock.go(1)
    s = await edited(client, h, s, discount_pct="5")
    assert short(await documents(client, h, s["id"])) == [
        ("INV", 1, "issued", "9000.00", "270.00", "9270.00"), ("DN", 1, "issued", "500.00", "15.00", "515.00")]
    assert await balance(client, h, cust) == -D(s["bill_total"])


async def test_a_note_without_an_address_is_issued_with_a_warning(client, admin_token, clock):
    """Decision D4."""
    from app.modules.gst.documents import ADDRESS_WARNING
    h = _h(admin_token)
    cust = await customer(client, h)
    ids = await pieces(client, h, "4000", "2000")
    s = await saved(client, h, bill(cust, ids))
    clock.go(1)
    assert (await sale_edit(client, h, s, preview=True, remove_product_ids=[ids[1]])).json()["warnings"] == [ADDRESS_WARNING]
    s = await edited(client, h, s, remove_product_ids=[ids[1]])
    cn = (await documents(client, h, s["id"]))[1]
    assert cn["address_missing"] is True
    before = await copy(client, h, cn["id"])
    assert before["paper"]["address_missing"] is True and before["paper"]["party"]["address"] == ""
    body = {"address": "12 Test Street", "state_code": "36", "reason": "Customer gave the address"}
    r = await client.post(f"/api/gst/documents/{cn['id']}/address", headers=h, json=body)
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["document"]["address_missing"] is False and after["paper"] == before["paper"]
    assert (after["details"][0]["party_address"], after["details"][0]["state"]) == ("12 Test Street", "Telangana")
    assert {k: after["document"][k] for k in ("doc_no", "document_date", "reporting_period", "total")} == {
        k: cn[k] for k in ("doc_no", "document_date", "reporting_period", "total")}
    c = (await client.get(f"/api/customers/{cust}", headers=h)).json()
    assert (c["address"], c["state"]) == ("12 Test Street", "Telangana")


async def test_random_edits_over_three_months_add_up_to_the_bill(client, admin_token, clock):
    """Random edits over three months: the documents always add up to the bill, tax and paisa included."""
    h = _h(admin_token)
    rnd = random.Random(20261226)
    cust = await customer(client, h, **ADDRESS)
    pool = await pieces(client, h, *[f"{rnd.randint(300, 9000)}.{rnd.randint(0, 99):02d}" for _ in range(12)])
    s = await saved(client, h, bill(cust, pool[:4], discount_mode="percent", discount_pct="3.7"))
    on, spare = pool[:4], pool[4:]
    for step in range(14):
        if step in (4, 9):
            clock.go(step // 4)
        kw = {}
        if rnd.random() < 0.5 and len(on) > 1:
            kw["remove_product_ids"] = [on.pop(rnd.randrange(len(on)))]
        if rnd.random() < 0.5 and spare:
            on.append(spare.pop())
            kw["add_lines"] = [{"product_id": on[-1]}]
        if not kw or rnd.random() < 0.4:
            kw["discount_pct"] = f"{rnd.randint(0, 900) / 100}"
        r = await sale_edit(client, h, s, **kw)
        assert r.status_code == 200, (step, kw, r.text)
        s = r.json()
        got = await net(client, h, s["id"])
        assert got == {k: D(s[k]) for k in ("cgst", "sgst", "igst")} | {
            "taxable": D(s["taxable_value"]), "total": D(s["bill_total"])}, (step, kw)
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert set((await net(client, h, s["id"])).values()) == {D("0")}
