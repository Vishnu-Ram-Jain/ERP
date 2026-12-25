"""GST Phase 1A (owner 2026-12-25): the code of a category, GST codes and rates by date, the Tax Master by date, and who
may change them."""
import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import delete, select, update

from tests._unique import uniq
from tests.test_purchase_transaction_type import _ctx, _h, _create, _post, cgst_sgst, gm_line, payload
from tests.test_sales import _db, _set, bill, customer, save, saved, weight_pieces

pytestmark = pytest.mark.asyncio


async def _get(client, h, path):
    r = await client.get(f"/api/{path}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _audit(entity_type, entity_id, action):
    from app.audit.models import AuditLog
    return await _db(lambda s: _last(s, AuditLog, entity_type, entity_id, action))


async def _last(s, model, entity_type, entity_id, action):
    return (await s.execute(select(model).where(model.entity_type == entity_type, model.entity_id == entity_id,
                                                model.action == action).order_by(model.id.desc()).limit(1))).scalar_one()


async def _employee_headers(client, h, *codes):
    """An employee holding only these permissions."""
    from tests.test_inventory_edit import _user
    return await _user(client, h, list(codes))


# ------------------------------------------------------------------ the code of a piece
async def test_a_piece_is_billed_with_its_categorys_code(client, admin_token):
    """Coins, frames and jewellery on one bill; a piece filed under the wrong product type still gets the right code."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cats = {x["name"]: x for x in await _get(client, h, "product-categories")}
    assert {n: cats[n]["hsn_code"] for n in ("BAR SILVER", "SILVER COIN", "SILVER PHOTO FRAME", "AGARBATHI STANDS", "LINKS", "HOOKS")} == {
        "BAR SILVER": "7106", "SILVER COIN": "7118", "SILVER PHOTO FRAME": "7114", "AGARBATHI STANDS": "7114", "LINKS": "711311",
        "HOOKS": "711311"}
    types = {t["name"]: t["id"] for t in await _get(client, h, "product-types")}
    pieces = await weight_pieces(client, h, c, 4)
    for pid, name in zip(pieces, ("SILVER COIN", "SILVER PHOTO FRAME", "LINKS")):
        await _set(pid, category_id=cats[name]["id"], product_type_id=types["Silver Articles"])
    await _set(pieces[3], product_type_id=types["Silver Articles"])          # its category has no code: the product type's
    s = await saved(client, h, bill(await customer(client, h), pieces))
    assert [i["hsn_code"] for i in s["items"]] == ["7118", "7114", "711311", "7114"]


async def test_changing_a_categorys_code_never_changes_a_saved_bill(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    codes = {x["hsn_code"]: x["id"] for x in await _get(client, h, "hsn-codes")}
    cat = {"name": f"Own code {uniq(5)}", "product_type_id": c["silver"]}
    r = await client.post("/api/product-categories", headers=h, json={**cat, "hsn_id": codes["7118"]})
    assert r.status_code == 201 and r.json()["hsn_code"] == "7118", r.text
    cid = r.json()["id"]
    for p in (a, b):
        await _set(p, category_id=cid)
    cust = await customer(client, h)
    first = await saved(client, h, bill(cust, [a]))
    # A body without the code keeps it; a changed one is audited.
    assert (await client.put(f"/api/product-categories/{cid}", headers=h, json=cat)).json()["hsn_code"] == "7118"
    assert (await client.put(f"/api/product-categories/{cid}", headers=h, json={**cat, "hsn_id": codes["7114"]})).json()["hsn_code"] == "7114"
    log = await _audit("product_category", cid, "update")
    assert (log.before["hsn_id"], log.after["hsn_id"]) == (codes["7118"], codes["7114"])
    second = await saved(client, h, bill(cust, [b]))
    assert second["items"][0]["hsn_code"] == "7114"
    assert (await _get(client, h, f"sales/{first['id']}"))["items"][0]["hsn_code"] == "7118"
    # A code a category uses cannot be deleted or switched off.
    for r in (await client.delete(f"/api/hsn-codes/{codes['7114']}", headers=h),
              await client.put(f"/api/hsn-codes/{codes['7114']}", headers=h, json={"hsn_name": "x", "hsn_code": "7114", "is_active": False})):
        assert r.status_code == 409 and "is the code of the category" in r.json()["message"], r.text


async def test_hsn_codes_come_from_the_gst_reference_and_used_ones_are_locked(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    body = {"hsn_name": f"H {uniq(4)}", "product_type_id": None, "tax_pct": "3"}
    for code, text in (("7120", "is not in the GST codes"), ("711", "pattern"), ("71 11", "pattern")):
        r = await client.post("/api/hsn-codes", headers=h, json={**body, "hsn_code": code})
        assert r.status_code == 422 and text in r.text, r.text
    hsn = (await client.post("/api/hsn-codes", headers=h, json={**body, "hsn_code": "7112"})).json()
    line = {**gm_line(c), "hsn_id": hsn["id"]}
    p = await client.post("/api/purchases", headers=h, json=payload(c, [line]))
    assert p.status_code == 201, p.text
    r = await client.put(f"/api/hsn-codes/{hsn['id']}", headers=h, json={**body, "hsn_code": "7114"})
    assert r.status_code == 409 and "the code itself cannot change" in r.json()["message"]
    r = await client.delete(f"/api/hsn-codes/{hsn['id']}", headers=h)
    assert r.status_code == 409 and "Switch it off instead" in r.json()["message"]
    r = await client.put(f"/api/hsn-codes/{hsn['id']}", headers=h, json={**body, "hsn_code": "7112", "is_active": False, "note": "Not used"})
    assert r.status_code == 200 and (r.json()["is_active"], r.json()["note"]) == (False, "Not used")
    assert (await _audit("hsn_code", hsn["id"], "update")).before["is_active"] is True


# ------------------------------------------------------------------ the statutory reference
def _rate(**kw):
    return {"code": "7115", "kind": "HSN", "description": "Other articles", "rate": "3", "valid_from": "2026-04-01",
            "reason": "New code", **kw}


@pytest.fixture
async def no_test_rates():
    yield
    from app.modules.gst.models import GstRate
    await _db(lambda s: s.execute(delete(GstRate).where(GstRate.code.in_(("7115", "9988")))))


async def test_a_new_rate_is_a_new_row_and_the_old_one_ends_the_day_before(client, admin_token, no_test_rates):
    h = _h(admin_token)
    first = await client.post("/api/gst/rates", headers=h, json=_rate())
    assert first.status_code == 201 and first.json()["statutory_from"] is None, first.text       # nobody confirmed a date
    for day in ("2026-04-01", "2026-03-31"):
        r = await client.post("/api/gst/rates", headers=h, json=_rate(rate="5", valid_from=day))
        assert r.status_code == 409 and "must start after it" in r.json()["message"]
    assert (await client.post("/api/gst/rates", headers=h, json=_rate(rate="5", valid_from="2027-01-01"))).status_code == 201
    rows = [r for r in await _get(client, h, "gst/rates") if r["code"] == "7115"]
    assert [(r["rate"], r["valid_from"], r["valid_to"]) for r in rows] == [
        ("5.000", "2027-01-01", None), ("3.000", "2026-04-01", "2026-12-31")]
    from app.modules.gst.service import rate_on
    for day, rate in ((dt.date(2026, 3, 31), None), (dt.date(2026, 12, 31), D("3")), (dt.date(2027, 1, 1), D("5"))):
        found = await _db(lambda s, day=day: rate_on(s, "7115", day))
        assert (found and found.rate) == rate
    # Dates and the notification may be completed; a period may not overlap the next row.
    edit = {"description": "Other articles", "statutory_from": "2025-09-22", "reference": "9/2025", "valid_to": "2026-12-31", "reason": "Confirmed"}
    r = await client.put(f"/api/gst/rates/{first.json()['id']}", headers=h, json=edit)
    assert r.status_code == 200 and r.json()["statutory_from"] == "2025-09-22" and r.json()["rate"] == "3.000"
    log = await _audit("gst_rate", first.json()["id"], "update")
    assert (log.before["statutory_from"], log.after["statutory_from"], log.after["reason"]) == (None, "2025-09-22", "Confirmed")
    assert (await client.put(f"/api/gst/rates/{first.json()['id']}", headers=h, json={**edit, "valid_to": None})).status_code == 409


@pytest.mark.parametrize(("change", "text"), [
    ({"treatment": "exempt"}, "Only a taxable code has a rate"), ({"kind": "SAC"}, "start with 99"), ({"code": "9988"}, "start with 99"),
    ({"code": "711"}, "pattern"), ({"rate": "101"}, "less than or equal to 100"), ({"reason": ""}, "at least 5"), ({"unit_code": "BOX"}, "Unit must be")])
async def test_a_wrong_rate_row_is_refused(client, admin_token, change, text):
    r = await client.post("/api/gst/rates", headers=_h(admin_token), json=_rate(**change))
    assert r.status_code == 422 and text in r.text, r.text


# ------------------------------------------------------------------ the Tax Master
async def test_a_bill_uses_the_tax_row_of_its_date(client, admin_token):
    """A new rate from a date: bills before it, saved bills and the old row stay as they are."""
    from app.common.dates import business_today
    from app.modules.taxes.models import Tax
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b, x = await weight_pieces(client, h, c, 3)
    cust = await customer(client, h)
    day = business_today()
    old = {t["id"]: t for t in await _get(client, h, "taxes") if t["purpose"] == "Sale"}
    try:
        r = await client.post("/api/taxes/new-rate", headers=h, json={"purpose": "Sale", "rate": "5", "valid_from": str(day), "reason": "New notification"})
        assert r.status_code == 201 and [(t["tax_type"], D(t["rate"])) for t in r.json()] == [("CGST", D("2.5")), ("SGST", D("2.5"))], r.text
        yesterday = await saved(client, h, bill(cust, [a], bill_date=str(day - dt.timedelta(days=1))))
        today = await saved(client, h, bill(cust, [b]))
        assert (yesterday["cgst_rate"], today["cgst_rate"]) == ("1.500", "2.500")
        rows = {t["id"]: t for t in await _get(client, h, "taxes")}
        assert {rows[i]["valid_to"] for i in old} == {str(day - dt.timedelta(days=1))} and {rows[i]["is_active"] for i in old} == {True}
        # The comparison lists the difference and corrects nothing.
        cmp = {(r["code"], r["use"]): r for r in await _get(client, h, "gst/comparison")}
        assert cmp["711311", "Sale, same State"]["result"] == "different" and cmp["711311", "Sale, other State"]["result"] == "same"
        assert (cmp["9987", "Repair, same State"]["reference_rate"], cmp["9987", "Repair, same State"]["result"]) == ("18.000", "same")
        before = {(r["code"], r["use"]): r["result"] for r in await _get(client, h, f"gst/comparison?on={day - dt.timedelta(days=1)}")}
        assert before["711311", "Sale, same State"] == "same"
        # A row a bill used keeps its rate and cannot be deleted; a second row for the same dates is refused.
        used = r.json()[0]
        r = await client.put(f"/api/taxes/{used['id']}", headers=h, json={"label": used["label"], "tax_type": "CGST", "rate": "9", "purpose": "Sale"})
        assert r.status_code == 409 and "is used by a sales bill, so its rate cannot change" in r.json()["message"], r.text
        assert (await client.delete(f"/api/taxes/{used['id']}", headers=h)).status_code == 409
        r = await client.post("/api/taxes", headers=h, json={"label": f"Second {uniq(4)}", "tax_type": "CGST", "rate": "1.5", "purpose": "Sale"})
        assert r.status_code == 409 and "Use New rate from a date" in r.json()["message"]
    finally:
        await _db(lambda s: s.execute(update(Tax).where(Tax.purpose == "Sale", Tax.valid_from.is_not(None)).values(is_active=False, is_deleted=True)))
        await _db(lambda s: s.execute(update(Tax).where(Tax.id.in_(old)).values(valid_to=None)))
    assert (await saved(client, h, bill(cust, [x])))["cgst_rate"] == "1.500"


async def test_a_retired_or_out_of_date_tax_cannot_be_chosen_for_a_purchase(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    made = {}
    for kind in ("CGST", "SGST"):
        r = await client.post("/api/taxes", headers=h, json={"label": f"{kind} old {uniq(5)}", "tax_type": kind, "rate": "2.5",
                                                             "purpose": "Purchase", "valid_to": "2026-01-31"})
        assert r.status_code == 201, r.text
        made[kind] = r.json()
    tax = {**cgst_sgst(c), "tax_detail_id": made["CGST"]["id"], "tax_detail_sgst_id": made["SGST"]["id"]}
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **tax))
    assert r.status_code == 422 and "applies only until 31-01-2026" in r.json()["message"], r.text
    for t in made.values():
        body = {"label": t["label"], "tax_type": t["tax_type"], "rate": "2.5", "purpose": "Purchase", "valid_to": None, "is_active": False}
        assert (await client.put(f"/api/taxes/{t['id']}", headers=h, json=body)).status_code == 200
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **tax))
    assert r.status_code == 422 and "is switched off" in r.json()["message"], r.text


# ------------------------------------------------------------------ permissions
async def test_only_the_gst_permission_changes_gst_masters(client, admin_token):
    h = _h(admin_token)
    staff = await _employee_headers(client, h, "product_meta:read", "product_meta:manage")
    codes = {x["hsn_code"]: x["id"] for x in await _get(client, h, "hsn-codes")}
    refused = [
        await client.post("/api/taxes", headers=staff, json={"label": "x", "tax_type": "CGST"}),
        await client.post("/api/taxes/new-rate", headers=staff, json={"purpose": "Sale", "rate": "5", "valid_from": "2027-01-01", "reason": "reason"}),
        await client.post("/api/hsn-codes", headers=staff, json={"hsn_name": "x", "hsn_code": "7112"}),
        await client.delete(f"/api/hsn-codes/{codes['711311']}", headers=staff),
        await client.post("/api/gst/rates", headers=staff, json=_rate()),
        await client.get("/api/gst/registrations", headers=staff), await client.get("/api/gst/missing", headers=staff),
        await client.get("/api/gst/comparison", headers=staff), await client.get("/api/gst/imports", headers=staff),
        await client.post("/api/product-categories", headers=staff, json={"name": f"P {uniq(5)}", "hsn_id": codes["7114"]})]
    assert [r.status_code for r in refused] == [403] * len(refused), [r.text for r in refused]
    r = await client.post("/api/product-categories", headers=staff, json={"name": f"P {uniq(5)}"})      # as before
    assert r.status_code == 201
    r = await client.put(f"/api/product-categories/{r.json()['id']}", headers=staff, json={"name": r.json()["name"], "hsn_id": codes["7114"]})
    assert r.status_code == 403
    reader = await _employee_headers(client, h, "gst:read")
    assert (await client.get("/api/gst/registrations", headers=reader)).status_code == 200
    assert (await client.post("/api/gst/rates", headers=reader, json=_rate())).status_code == 403
