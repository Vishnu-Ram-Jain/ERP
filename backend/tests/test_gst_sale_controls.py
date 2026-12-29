"""The GST register around a bill (Phase 1B): options, dates, tax type, corrections, old-silver vouchers and cash, and
the safeguards: one document per event, unchangeable documents, months and rollback."""
import asyncio
import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DatabaseError

from tests.gst_register import (  # noqa: F401
    GSTIN,
    OTHER_STATE,
    SAME_STATE,
    bill,
    clean,
    clock,
    copy,
    documents,
    net,
    option,
    short,
)
from tests.test_gst_registration import _enter
from tests.test_gst_sale_documents import ADDRESS, edited, pieces, sale_edit
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h
from tests.test_sales import _db, _key, balance, cancel, customer, exchange_row, save, saved

pytestmark = pytest.mark.asyncio
D = Decimal


def errors(r) -> dict:
    assert r.status_code == 422, r.text
    return r.json()["details"]["field_errors"]


async def correct(client, h, sale, key=None, preview=False, **kw):
    body = {"supply": sale["supply"], "buyer_gstin": sale["buyer_gstin"], **kw}
    if preview:
        return await client.post(f"/api/sales/{sale['id']}/correct-preview", headers=h, json=body)
    return await client.post(f"/api/sales/{sale['id']}/correct", headers={**h, "Idempotency-Key": key or _key()},
                             json={"reason": "The tax type was wrong", **body})


# ------------------------------------------------------------------ options
async def test_the_settings_apply_at_once_and_keep_who_changed_them(client, admin_token):
    """Owner 2026-12-27: a switch has no date. The history has the user and the exact time."""
    h = _h(admin_token)
    from app.common.dates import business_today
    today = business_today()

    async def put(key, value, status=201, **kw):
        r = await client.post("/api/gst/options", headers=h, json={"option_key": key, "value": value, "reason": "Approved by the owner", **kw})
        assert r.status_code == status, r.text
        return r.json()

    async def state():
        return (await client.get("/api/gst/state", headers=h)).json()
    try:
        await clean()
        assert "no active GST registration" in (await put("register", "on", 422))["message"]
        await _enter(client, h)
        # Its settings may be prepared before; they count once the register is on.
        await put("metal_two_supply", "on")
        await put("cash_limit", "-5", 422)
        await put("cash_limit", "10000")
        s = await state()
        assert (s["starts_on"], s["active"], s["register_on"], s["metal_two_supply"], s["cash_limit"], s["shop_state"], s["silver_code"]) == (
            None, False, False, False, "10000", "36", "7106")
        for key in ("register", "metal_two_supply", "cash_limit", "rcm_rent"):
            assert "has no date" in (await put(key, "on", 422, valid_from=str(today)))["message"]
        for key in ("job_work", "metal_invoice_hsn", "interest_method", "note_table"):         # these settings are gone
            await put(key, "on", 422)
        rows = await put("register", "on")
        assert {r["option_key"]: r["valid_from"] for r in rows} == {k: str(today) for k in ("register", "metal_two_supply", "cash_limit")}
        s = await state()
        assert (s["starts_on"], s["active"], s["register_on"], s["metal_two_supply"]) == (str(today), True, True, True)
        assert "already" in (await put("register", "on", 409))["message"]
        # A second change on the same day replaces the value; the history keeps both.
        rows = await put("cash_limit", "8000")
        assert [r["value"] for r in rows if r["option_key"] == "cash_limit"] == ["8000"]
        seen = [x for x in (await client.get("/api/gst/options/history", headers=h)).json() if x["option_key"] == "cash_limit"][:2]
        assert [(x["before"], x["value"]) for x in seen] == [("10000", "8000"), (None, "10000")]
        assert all(x["by"] and x["at"] and x["reason"] == "Approved by the owner" for x in seen)
        # An amount of the law may be entered before the day it changes.
        await put("late_fee_day", "60", valid_from=str(today + dt.timedelta(days=30)))
        await put("late_fee_day", "60", 422, valid_from=str(today - dt.timedelta(days=1)))
    finally:
        await clean()


async def test_a_started_register_cannot_be_moved(client, admin_token):
    """It can be switched off and on again, but the day it began stays."""
    h = _h(admin_token)
    from app.common.dates import business_today
    first = business_today().replace(day=1)
    try:
        await clean()
        await _enter(client, h)
        await option("register", "on", first)
        for value, on in (("off", False), ("on", True)):
            for extra, status in (({"valid_from": str(first - dt.timedelta(days=31))}, 422), ({}, 201)):
                r = await client.post("/api/gst/options", headers=h, json={"option_key": "register", "value": value, "reason": "Tried out", **extra})
                assert r.status_code == status, r.text
            s = (await client.get("/api/gst/state", headers=h)).json()
            assert (s["starts_on"], s["active"], s["register_on"]) == (str(first), True, on)
    finally:
        await clean()


async def test_the_register_starts_on_the_first_of_a_coming_month(client, admin_token):
    """Saved by the version before (new switches have no date): it is shown, and can be called off or replaced by today."""
    h = _h(admin_token)
    from app.common.dates import business_today
    today = business_today()
    coming = (today.replace(day=1) + dt.timedelta(days=32)).replace(day=1)

    async def put(value, status=201):
        r = await client.post("/api/gst/options", headers=h, json={"option_key": "register", "value": value, "reason": "Another plan"})
        assert r.status_code == status, r.text
        return [(x["value"], x["valid_from"]) for x in r.json()] if status == 201 else r.json()

    async def state():
        s = (await client.get("/api/gst/state", headers=h)).json()
        return s["starts_on"], s["active"], s["register_on"]
    try:
        await clean()
        await _enter(client, h)
        await option("register", "on", coming)
        assert await state() == (str(coming), False, False)
        assert await put("off") == [("off", str(today))] and await state() == (None, False, False)       # called off: it never started
        assert "off already" in (await put("off", 409))["message"]
        await clean()
        await _enter(client, h)
        await option("register", "on", coming)
        assert await put("on") == [("on", str(today))] and await state() == (str(today), True, True)     # now instead
    finally:
        await clean()


# ------------------------------------------------------------------ dates and tax type
async def test_a_bill_date_in_an_earlier_month_is_refused(client, admin_token, clock):
    h = _h(admin_token)
    cust, (a,) = await customer(client, h), await pieces(client, h, "1000")
    clock.go(1, 2)
    r = await save(client, h, bill(cust, [a], bill_date=str(clock.month(0))))
    assert "bill_date" in errors(r) and "earlier month" in r.json()["message"]
    await saved(client, h, bill(cust, [a], bill_date=str(clock.month(1))))


async def test_the_tax_type_follows_the_place_of_supply(client, admin_token, clock):
    h = _h(admin_token)
    cust = await customer(client, h, state="Maharashtra", address="4 Hill Road")
    a, b, c, d = await pieces(client, h, "1000", "1000", "1000", "1000")
    s = await saved(client, h, bill(cust, [a]))                           # a counter sale is local
    (doc,) = await documents(client, h, s["id"])
    assert (doc["supply"], doc["place_of_supply"]) == ("intra", "36-Telangana")
    sent = dict(delivery_mode="courier", delivery_address="4 Hill Road, Mumbai", delivery_state_code="27")
    assert "supply_reason" in errors(await save(client, h, bill(cust, [b], **sent)))
    assert "delivery_state_code" in errors(await save(client, h, bill(cust, [b], delivery_mode="courier",
                                                                     delivery_address="4 Hill Road")))
    s = await saved(client, h, bill(cust, [b], supply="inter", **sent))
    (doc,) = await documents(client, h, s["id"])
    assert (doc["igst"], doc["place_of_supply"]) == ("30.00", "27-Maharashtra")
    assert (await copy(client, h, doc["id"]))["invoice"]["delivery_address"] == "4 Hill Road, Mumbai"
    # A registered buyer: the State of the GSTIN. Another type is possible, with a reason.
    s = await saved(client, h, bill(cust, [c], supply="inter", b2b=True, buyer_gstin=OTHER_STATE))
    assert (await documents(client, h, s["id"]))[0]["place_of_supply"] == "27-Maharashtra"
    s = await saved(client, h, bill(cust, [d], b2b=True, buyer_gstin=OTHER_STATE, supply_reason="Accountant asked for this"))
    from app.modules.gst.document_models import GstDocument
    row = await _db(lambda x: _one(x, select(GstDocument).where(GstDocument.sale_id == s["id"])))
    assert (row.supply, row.supply_rule, row.supply_reason) == ("intra", "registered", "Accountant asked for this")


async def test_the_buyer_state_fills_the_tax_type(client, admin_token):
    h = _h(admin_token)
    cust = await customer(client, h, state="Maharashtra")
    r = await client.get("/api/gst/buyer", headers=h, params={"party_type": "customer", "party_id": cust})
    assert r.json() == {"state_code": "27", "address_missing": True}
    r = await client.get("/api/gst/buyer", headers=h, params={"party_type": "dealer", "party_id": 999999})
    assert r.status_code == 404


async def _one(session, stmt):
    return (await session.execute(stmt)).scalar_one()


async def test_a_large_consumer_bill_needs_the_address(client, admin_token, clock):
    h = _h(admin_token)
    a, b = await pieces(client, h, "50000", "49999")
    cust = await customer(client, h)
    assert "customer_id" in errors(await save(client, h, bill(cust, [a])))
    await saved(client, h, bill(cust, [b]))
    await saved(client, h, bill(await customer(client, h, **ADDRESS), [a]))


async def test_an_edit_that_makes_the_bill_large_needs_the_address(client, admin_token, clock):
    """The rule of a new bill, also when an edit or a correction issues the invoice; a note alone is never stopped."""
    h = _h(admin_token)
    small, more, big, last = await pieces(client, h, "49000", "2000", "60000", "500")
    cust = await customer(client, h, city="Hyderabad", state="Telangana")               # no address line
    s = await saved(client, h, bill(cust, [small]))
    add = {"add_lines": [{"product_id": more}]}
    p = (await sale_edit(client, h, s, preview=True, **add)).json()
    assert not p["can_edit"] and "customer's address" in p["blocked"][0]
    r = await sale_edit(client, h, s, **add)
    assert r.status_code == 409 and "customer's address" in r.json()["message"]
    assert len(await documents(client, h, s["id"])) == 1                                    # nothing was saved
    r = await client.put(f"/api/customers/{cust}", headers=h, json={
        "name": s["party_name"], "mobile": s["party_mobile"], "city": "Hyderabad", **ADDRESS})
    assert r.status_code == 200, r.text
    s = await edited(client, h, s, **add)
    new = (await documents(client, h, s["id"]))[-1]
    paper = await copy(client, h, new["id"])
    assert ADDRESS["address"] in paper["invoice"]["buyer"]["address"] and new["taxable"] == "51000.00"    # and it is printed
    s = await edited(client, h, s, add_lines=[{"product_id": last}])
    # A business bill needs its GSTIN, not this rule; corrected to a consumer's, it does.
    firm = await customer(client, h, state="Telangana", gstin=SAME_STATE)
    b = await saved(client, h, bill(firm, [big], b2b=True, buyer_gstin=SAME_STATE))
    r = await correct(client, h, b, buyer_gstin="")
    assert r.status_code == 409 and "customer's address" in r.json()["message"], r.text
    # Next month: less is a Credit Note, with or without an address.
    clock.go(1)
    await _db(lambda x: x.execute(text("UPDATE customers SET address = '' WHERE id = :i"), {"i": cust}))
    s = await edited(client, h, s, remove_product_ids=[more])
    assert [r["doc_type"] for r in await documents(client, h, s["id"])][-1] == "CN"


async def test_an_added_piece_of_another_gst_rate_needs_its_own_bill(client, admin_token, clock):
    from app.modules.gst.models import GstRate
    h = _h(admin_token)
    a, b = await pieces(client, h, "1000", "2000")
    s = await saved(client, h, bill(await customer(client, h), [a]))
    code = (await _db(lambda x: x.execute(text("SELECT hsn_code FROM sale_items WHERE sale_id = :i"), {"i": s["id"]}))).scalar_one()
    where = (GstRate.code == code, GstRate.valid_to.is_(None))
    old = (await _db(lambda x: x.execute(select(GstRate.rate).where(*where)))).scalar_one()
    try:
        await _db(lambda x: x.execute(update(GstRate).where(*where).values(rate=5)))
        e = errors(await sale_edit(client, h, s, add_lines=[{"product_id": b}]))
        assert "separate bill" in e["add_lines.0"]
    finally:
        await _db(lambda x: x.execute(update(GstRate).where(*where).values(rate=old)))


# ------------------------------------------------------------------ correct invoice
async def test_correcting_the_tax_type(client, admin_token, clock):
    """Example 7: in the month a new revision; after it a Credit Note and a new invoice. The bill total stays."""
    h = _h(admin_token)
    cust = await customer(client, h, state="Maharashtra", address="4 Hill Road")
    a, b = await pieces(client, h, "10000", "10000")
    sent = dict(supply="inter", delivery_mode="courier", delivery_address="4 Hill Road, Mumbai", delivery_state_code="27")
    s1, s2 = await saved(client, h, bill(cust, [a])), await saved(client, h, bill(cust, [b]))
    p = (await correct(client, h, s1, preview=True, **sent)).json()
    assert ([x["kind"] for x in p["documents"]], p["igst"], p["cgst"], p["bill_total"]) == (
        ["revision"], "300.00", "0.00", "10300.00")
    assert len(await documents(client, h, s1["id"])) == 1                 # the preview saved nothing
    key = _key()
    r = await correct(client, h, s1, key=key, **sent)
    assert r.status_code == 200, r.text
    assert (r.json()["bill_total"], r.json()["igst"], r.json()["cgst"]) == ("10300.00", "300.00", "0.00")
    rows = await documents(client, h, s1["id"])
    assert short(rows) == [("INV", 1, "superseded", "10000.00", "300.00", "10300.00"),
                           ("INV", 2, "issued", "10000.00", "300.00", "10300.00")]
    assert (rows[1]["igst"], rows[1]["place_of_supply"]) == ("300.00", "27-Maharashtra")
    again = await correct(client, h, s1, key=key, **sent)
    assert again.headers.get("Idempotent-Replayed") == "true" and len(await documents(client, h, s1["id"])) == 2

    clock.go(1)
    before = await balance(client, h, cust)
    r = await correct(client, h, s2, **sent)
    assert r.status_code == 200, r.text
    old, cn, new = await documents(client, h, s2["id"])
    assert [(d["doc_type"], d["status"], d["cgst"], d["igst"], d["total"]) for d in (old, cn, new)] == [
        ("INV", "issued", "150.00", "0.00", "10300.00"), ("CN", "issued", "150.00", "0.00", "10300.00"),
        ("INV", "issued", "0.00", "300.00", "10300.00")]
    assert (cn["place_of_supply"], new["links"][0]["relation"], new["links"][0]["no"]) == (
        "36-Telangana", "replaces", s2["bill_no"])
    assert await balance(client, h, cust) == before
    # Then an ordinary cancellation in the same month: the new invoice is cancelled, nothing is credited twice.
    assert (await cancel(client, h, s2["id"], items_returned=True)).status_code == 200
    assert [d["status"] for d in await documents(client, h, s2["id"])] == ["issued", "issued", "cancelled"]
    assert set((await net(client, h, s2["id"])).values()) == {D("0")}


async def test_only_the_right_may_correct(client, admin_token, clock):
    h = _h(admin_token)
    cust, (a,) = await customer(client, h), await pieces(client, h, "1000")
    s = await saved(client, h, bill(cust, [a]))
    staff = await _user(client, h, ["sale:create", "sale:read", "sale:edit", "sale:cancel"])
    assert (await correct(client, staff, s, buyer_gstin=SAME_STATE)).status_code == 403
    assert (await client.get("/api/gst/documents", headers=staff)).status_code == 403
    assert (await client.get(f"/api/gst/documents/{(await documents(client, h, s['id']))[0]['id']}", headers=staff)
            ).status_code == 200                                          # a cashier prints the documents of a bill
    r = await correct(client, h, s, buyer_gstin=SAME_STATE)
    assert r.status_code == 200 and r.json()["b2b"] is True, r.text
    r = await correct(client, h, r.json())
    assert r.status_code == 422 and "No changes" in r.json()["message"]
    doc = (await documents(client, h, s["id"]))[1]
    assert (doc["party_gstin"], doc["to_send"]) == (SAME_STATE, True)
    r = await client.post(f"/api/gst/documents/{doc['id']}/sent", headers=staff)
    assert r.status_code == 200 and r.json()["to_send"] is False


# ------------------------------------------------------------------ old silver
async def test_old_silver_makes_an_internal_voucher_and_cash_is_limited(client, admin_token, clock):
    """Example 9: old silver above the bill; the rest is paid out in cash up to 10,000 a day."""
    h = _h(admin_token)
    await option("cash_limit", "10000", clock.first)
    cust = await customer(client, h)
    a, b, c = await pieces(client, h, "4000", "4000", "4000")
    old = dict(exchange=[exchange_row(gross_wt="60", less_wt="0", purity_pct="80", rate_per_g="200")],  # 12,000
               due_date=None, excess_settlement="cash", excess_payout_mode="Cash")
    s = await saved(client, h, bill(cust, [a], **old))
    rows = await documents(client, h, s["id"])
    assert [(r["doc_type"], r["statutory"], r["reporting_period"], r["total"]) for r in rows] == [
        ("INV", True, clock.period(), "4120.00"), ("PV", False, None, "12000.00")]
    paper = (await copy(client, h, rows[1]["id"]))["paper"]
    assert (paper["title"], paper["set_off"], paper["paid_out"], paper["payout_mode"]) == (
        "Purchase Voucher", "4120.00", "7880.00", "Cash")
    r = await save(client, h, bill(cust, [b], **old))
    assert "excess_payout_mode" in errors(r) and "7,880.00 was already paid" in r.json()["message"]
    await saved(client, h, bill(cust, [b], **{**old, "excess_payout_mode": "UPI"}))
    clock.go(0, 11)
    await saved(client, h, bill(cust, [c], **old))                        # another day
    assert (await cancel(client, h, s["id"], items_returned=True, exchange_returned=True)).status_code in (200, 422)


# ------------------------------------------------------------------ safeguards
async def test_the_same_request_twice_makes_one_document(client, admin_token, clock):
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    ids = await pieces(client, h, "1000", "2000")
    key = _key()
    body = bill(cust, ids)
    r1, r2 = await asyncio.gather(save(client, h, body, key), save(client, h, body, key))
    assert {r1.status_code, r2.status_code} <= {201, 409, 503} and 201 in (r1.status_code, r2.status_code)
    s = (r1 if r1.status_code == 201 else r2).json()
    assert len(await documents(client, h, s["id"])) == 1
    clock.go(1)
    key = _key()
    out = await asyncio.gather(*(sale_edit(client, h, s, key=key, remove_product_ids=[ids[0]]) for _ in range(3)))
    assert 200 in {r.status_code for r in out} and {r.status_code for r in out} <= {200, 409, 503}, [r.text for r in out]
    assert [d["doc_type"] for d in await documents(client, h, s["id"])] == ["INV", "CN"]
    # A payment and a cancellation sent twice at once answer the same way.
    key = _key()
    pay = {"payments": [{"mode": "Cash", "amount": "100"}]}
    out = await asyncio.gather(*(client.post(f"/api/sales/{s['id']}/collect", headers={**h, "Idempotency-Key": key},
                                             json=pay) for _ in range(3)))
    assert 200 in {r.status_code for r in out} and {r.status_code for r in out} <= {200, 409, 503}, [r.text for r in out]
    key = _key()
    out = await asyncio.gather(*(cancel(client, h, s["id"], key=key, items_returned=True, settlement="refund", refunds=[
        {"mode": "Cash", "amount": "100"}]) for _ in range(3)))
    assert 200 in {r.status_code for r in out} and {r.status_code for r in out} <= {200, 409, 503}, [r.text for r in out]
    assert [d["doc_type"] for d in await documents(client, h, s["id"])] == ["INV", "CN", "CN"]


async def test_numbers_have_no_gap_when_two_notes_are_saved_together(client, admin_token, clock):
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    sales = []
    for _ in range(3):
        ids = await pieces(client, h, "1000", "2000")
        sales.append((await saved(client, h, bill(cust, ids)), ids))
    clock.go(1)
    out = await asyncio.gather(*(sale_edit(client, h, s, remove_product_ids=[ids[0]]) for s, ids in sales))
    for (s, ids), r in zip(sales, out):
        if r.status_code == 503:
            r = await sale_edit(client, h, s, remove_product_ids=[ids[0]])
        assert r.status_code == 200, r.text
    nos = []
    for s, _ in sales:
        nos += [int(d["doc_no"][-5:]) for d in await documents(client, h, s["id"]) if d["doc_type"] == "CN"]
    nos.sort()
    assert nos == list(range(nos[0], nos[0] + 3))


async def test_a_failed_save_uses_no_number_and_leaves_nothing(client, admin_token, clock, monkeypatch):
    from app.modules.gst import documents as docs
    from app.modules.gst.document_models import GstDocument
    from app.modules.instance.models import NumberSeries
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    ids = await pieces(client, h, "1000", "2000")
    s = await saved(client, h, bill(cust, ids))
    clock.go(1)

    async def state():
        return await _db(lambda x: _rows(x, select(func.count(GstDocument.id)))), await _db(
            lambda x: _rows(x, select(NumberSeries.last_no).where(NumberSeries.kind == "credit_note")))
    before = await state()
    real = docs.record_audit

    async def broken(*a, **kw):
        raise RuntimeError("disk full")
    monkeypatch.setattr(docs, "record_audit", broken)
    with pytest.raises(RuntimeError):
        await sale_edit(client, h, s, remove_product_ids=[ids[0]])
    monkeypatch.setattr(docs, "record_audit", real)
    assert await state() == before
    now = (await client.get(f"/api/sales/{s['id']}", headers=h)).json()
    assert now["bill_total"] == s["bill_total"] and all(i["is_active"] for i in now["items"])


async def _rows(session, stmt):
    return list((await session.execute(stmt)).scalars())


@pytest.mark.parametrize("sql", [
    "UPDATE gst_documents SET total = 1 WHERE id = :id",
    "UPDATE gst_documents SET party_gstin = 'X' WHERE id = :id",
    "UPDATE gst_documents SET snapshot = '{}' WHERE id = :id",
    "DELETE FROM gst_documents WHERE id = :id",
    "UPDATE gst_document_lines SET taxable = 1 WHERE document_id = :id",
    "DELETE FROM gst_document_lines WHERE document_id = :id",
])
async def test_the_database_refuses_to_change_an_issued_document(client, admin_token, clock, sql):
    h = _h(admin_token)
    s = await saved(client, h, bill(await customer(client, h), await pieces(client, h, "1000")))
    (doc,) = await documents(client, h, s["id"])
    before = await copy(client, h, doc["id"])
    with pytest.raises(DatabaseError):
        await _db(lambda x: x.execute(text(sql), {"id": doc["id"]}))
    assert await copy(client, h, doc["id"]) == before


async def test_correcting_the_name_after_the_month(client, admin_token, clock):
    """The Credit Note carries the name of the invoice it corrects; the new invoice the corrected one."""
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    clock.go(1)
    r = await correct(client, h, s, buyer_name="Corrected Name", reason="Name was misspelt")
    assert r.status_code == 200, r.text
    assert [(d["doc_type"], d["party_name"], d["total"]) for d in await documents(client, h, s["id"])] == [
        ("INV", "Sale Customer", "1030.00"), ("CN", "Sale Customer", "1030.00"), ("INV", "Corrected Name", "1030.00")]
    assert (await client.get(f"/api/customers/{cust}", headers=h)).json()["name"] == "Sale Customer"
    assert await balance(client, h, cust) == -D("1030.00")


async def test_a_reprint_never_follows_later_changes(client, admin_token, clock):
    """Registration, print settings and customer details change; the issued invoice does not."""
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    s = await saved(client, h, bill(cust, await pieces(client, h, "1000")))
    (doc,) = await documents(client, h, s["id"])
    before = await copy(client, h, doc["id"])
    await _enter(client, h, trade_name="Another Trade Name", valid_from="2021-01-01", reason="Certificate amended")
    cur = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    new = {**cur["settings"], "general": {**cur["settings"]["general"], "company_name": "Another Shop Name"}}
    r = await client.put("/api/print-settings/sale_invoice", headers=h, json={"base_version": cur["version"], "settings": new})
    assert r.status_code == 200, r.text
    r = await client.put(f"/api/customers/{cust}", headers=h, json={
        "name": "Renamed Customer", "mobile": before["invoice"]["buyer"]["mobile"], "address": "99 New Street"})
    assert r.status_code == 200, r.text
    assert await copy(client, h, doc["id"]) == before
    assert (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"] == before["invoice"]
    live = (await client.get(f"/api/sales/{s['id']}/invoice?statement=true", headers=h)).json()
    assert live["invoice"]["statement"] is True and live["document_id"] is None


async def test_a_month_that_is_not_open_takes_no_document(client, admin_token, clock):
    from app.modules.gst.document_models import GstPeriod
    h = _h(admin_token)
    cust, (a, b) = await customer(client, h), await pieces(client, h, "1000", "2000")
    s = await saved(client, h, bill(cust, [a]))

    async def status(value):
        async def run(x):
            (await x.execute(select(GstPeriod).where(GstPeriod.period == clock.period()))).scalar_one().status = value
        await _db(run)
    await status("reviewed")
    try:
        for r in (await save(client, h, bill(cust, [b])), await cancel(client, h, s["id"], items_returned=True)):
            assert r.status_code == 409 and "already reviewed" in r.json()["message"], r.text
        assert (await client.get(f"/api/sales/{s['id']}", headers=h)).json()["status"] == "active"
    finally:
        await status("open")


async def test_a_bill_from_before_the_register(client, admin_token, clock):
    """A bill saved without a document, changed after the start: a Credit Note against its old number, never twice."""
    from app.modules.gst.document_models import GstOption
    h = _h(admin_token)
    cust = await customer(client, h, **ADDRESS)
    ids = await pieces(client, h, "4000", "2000")
    await _db(lambda x: _move(x, GstOption, clock.month(1)))
    s = await saved(client, h, bill(cust, ids))
    assert await documents(client, h, s["id"]) == []
    clock.go(1)
    s = await edited(client, h, s, remove_product_ids=[ids[1]])
    (cn,) = await documents(client, h, s["id"])
    assert short([cn]) == [("CN", 1, "issued", "2000.00", "60.00", "2060.00")]
    assert cn["links"] == [{"relation": "adjusts", "no": s["bill_no"], "date": s["bill_date"]}]
    assert (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["document_id"] is None
    assert (await cancel(client, h, s["id"], items_returned=True)).status_code == 200
    assert short(await documents(client, h, s["id"]))[1] == ("CN", 1, "issued", "4000.00", "120.00", "4120.00")


async def _move(session, model, day):
    (await session.execute(select(model).where(model.option_key == "register"))).scalar_one().valid_from = day
