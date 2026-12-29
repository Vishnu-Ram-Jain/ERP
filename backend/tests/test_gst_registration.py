"""The shop's GST registration (GST Phase 1A): dated entries, what a new bill keeps, and where its GSTIN is printed."""
import asyncio
import datetime as dt

import pytest
import pytest_asyncio
from sqlalchemy import delete

from app.common.dates import business_today
from tests._branches import at, two  # noqa: F401
from tests.test_gst_masters import _audit, _get
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_repair_orders import bill_repair, repair
from tests.test_sales import _db, bill, customer, save, saved, weight_pieces

pytestmark = pytest.mark.asyncio

GSTIN, OTHER = "36ABCDE1234F1Z1", "27AAPFU0939F1ZV"
TODAY = business_today()
YESTERDAY = TODAY - dt.timedelta(days=1)


@pytest_asyncio.fixture(autouse=True)
async def no_registration():
    """The other tests run before the shop enters its registration."""
    yield
    from app.modules.gst.models import GstRegistration
    await _db(lambda s: s.execute(delete(GstRegistration)))


def _body(**kw):
    return {"legal_name": "Test Proprietor", "trade_name": "Test Registered Jewellery", "gstin": GSTIN, "address": "1 Test Road, Test Town",
            "pincode": "500001", "registered_on": "2020-07-01", "valid_from": "2020-07-01", **kw}


async def _enter(client, h, status=201, **kw):
    r = await client.post("/api/gst/registrations", headers=h, json=_body(**kw))
    assert r.status_code == status, r.text
    return r.json()


async def _bills(client, h, n=1):
    c = await _ctx(client, h)
    return await customer(client, h), await weight_pieces(client, h, c, n)


async def _seller(client, h, sid):
    return (await _get(client, h, f"sales/{sid}/invoice"))["invoice"]["seller"]


async def test_the_invoice_prints_the_branch_and_not_the_registered_address(client, admin_token, two):  # noqa: F811
    """Owner 2026-12-29. The registered name and GSTIN stay; a document already issued keeps what it was issued with."""
    h = _h(admin_token)
    one, other = at(h, two.one), at(h, two.two)
    await _enter(client, h)

    async def place(**kw):
        r = await client.put(f"/api/branches/{two.two}", headers=h, json={
            "name": "Second", "address_line1": "5 Lake Road", "city": "Hyderabad", "state_code": "36", "pincode": "500032",
            "phone": "9000000002", **kw})
        assert r.status_code == 200, r.text
    c = await _ctx(client, other)
    cust, ids = await customer(client, other), await weight_pieces(client, other, c, 3)
    before = await saved(client, other, bill(cust, ids[:1]))                                    # the branch has no address of its own yet
    await place()
    after = await saved(client, other, bill(cust, ids[1:2]))
    here = await saved(client, one, bill(cust, await weight_pieces(client, one, await _ctx(client, one), 1)))
    await place(address_line1="9 Hill Road")
    a, b, m = [await _seller(client, x, s["id"]) for x, s in ((other, before), (other, after), (one, here))]
    assert [x["issued_from"] for x in (a, b, m)] == ["", "5 Lake Road, Hyderabad - 500032", ""]
    assert {(x["trade_name"], x["gstin"], x["registered_address"]) for x in (a, b, m)} == {
        ("Test Registered Jewellery", GSTIN, "1 Test Road, Test Town, Telangana - 500001")}


async def test_a_new_bill_keeps_the_registered_details_and_an_old_one_its_own(client, admin_token):
    h = _h(admin_token)
    cust, (a, b, c) = await _bills(client, h, 3)
    old = await saved(client, h, bill(cust, [a]))
    before = await _seller(client, h, old["id"])
    assert before["trade_name"] == "" and before["registered_address"] == ""
    await _enter(client, h)
    new = await saved(client, h, bill(cust, [b]))
    s = await _seller(client, h, new["id"])
    assert (s["gstin"], s["trade_name"], s["registered_address"], s["state_code"]) == (
        GSTIN, "Test Registered Jewellery", "1 Test Road, Test Town, Telangana - 500001", "36")
    assert (s["name"], s["address"]) == (before["name"], before["address"])             # the brand is the print settings'
    assert await _seller(client, h, old["id"]) == before
    # New details from today: yesterday's bill date and the saved bill keep the earlier ones.
    rows = await _enter(client, h, trade_name="New Trade Name", valid_from=str(TODAY), reason="Certificate amended")
    assert [(r["trade_name"], r["valid_from"], r["valid_to"]) for r in rows] == [
        ("New Trade Name", str(TODAY), None), ("Test Registered Jewellery", "2020-07-01", str(YESTERDAY))]
    assert await _seller(client, h, new["id"]) == s
    late = await saved(client, h, bill(cust, [c], bill_date=str(YESTERDAY)))
    assert (await _seller(client, h, late["id"]))["trade_name"] == "Test Registered Jewellery"


async def test_a_bill_needs_an_active_registration_on_its_date(client, admin_token):
    h = _h(admin_token)
    cust, (a,) = await _bills(client, h)
    rows = await _enter(client, h, registered_on=str(TODAY), valid_from=str(TODAY))
    r = await save(client, h, bill(cust, [a], bill_date=str(YESTERDAY)))
    assert r.status_code == 422 and "no active GST registration" in r.json()["message"] and "bill_date" in r.json()["details"]["field_errors"]
    r = await client.put(f"/api/gst/registrations/{rows[0]['id']}", headers=h, json=_body(
        registered_on=str(TODAY), valid_from=str(TODAY), status="suspended", reason="Suspended by the officer"))
    assert r.status_code == 200, r.text
    r = await save(client, h, bill(cust, [a]))
    assert r.status_code == 422 and "the registration is suspended" in r.json()["message"]
    assert (await _get(client, h, f"inventory/{a}"))["status"] == "in_stock"


async def test_dates_reasons_and_corrections(client, admin_token):
    h = _h(admin_token)
    r = await _enter(client, h, status=422, valid_from=str(TODAY + dt.timedelta(days=1)))
    assert "cannot start in the future" in r["message"]
    for bad in ({"gstin": "36ABCDE1234F1Z5"}, {"gstin": ""}, {"valid_from": "2019-01-01"}, {"pincode": "12"}, {"trade_name": " "}):
        await _enter(client, h, status=422, **bad)
    first = (await _enter(client, h))[0]
    assert (first["state_code"], first["state"]) == ("36", "Telangana")
    assert "reason" in (await _enter(client, h, status=422, valid_from=str(TODAY)))["message"]
    assert "must start later" in (await _enter(client, h, status=409, valid_from="2020-07-01", reason="Again again"))["message"]
    url = f"/api/gst/registrations/{first['id']}"
    assert (await client.put(url, headers=h, json=_body(trade_name="Fixed"))).status_code == 422
    r = await client.put(url, headers=h, json=_body(trade_name="Fixed", reason="Typing mistake"))
    assert r.status_code == 200 and r.json()[0]["trade_name"] == "Fixed" and len(r.json()) == 1
    log = await _audit("gst_registration", first["id"], "update")
    assert (log.before["trade_name"], log.after["trade_name"], log.after["change_reason"]) == (
        "Test Registered Jewellery", "Fixed", "Typing mistake")
    await _enter(client, h, gstin=OTHER, valid_from=str(TODAY), reason="Moved to another State")
    r = await client.put(url, headers=h, json=_body(reason="Change history"))
    assert r.status_code == 409 and "earlier entries are history" in r.json()["message"]


async def test_the_registrations_gstin_replaces_the_print_settings_one(client, admin_token):
    h = _h(admin_token)
    url = "/api/print-settings/sale_invoice"
    cur = await _get(client, h, "print-settings/sale_invoice")
    assert cur["gstin_from_registration"] is False
    own = cur["settings"]["general"]["gstin"]
    await _enter(client, h)
    cur = await _get(client, h, "print-settings/sale_invoice")
    assert (cur["settings"]["general"]["gstin"], cur["gstin_from_registration"]) == (GSTIN, True)
    assert (await _get(client, h, "reports/shop-header"))["gstin"] == GSTIN
    r = await client.put(url, headers=h, json={"base_version": cur["version"], "settings": cur["settings"]})
    assert r.status_code == 200, r.text
    from app.modules.print_settings import service
    assert (await _db(lambda s: service.row(s, "sale_invoice"))).settings["general"]["gstin"] == own    # what was stored is kept


async def test_a_repair_bill_carries_the_service_code(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await bill_repair(client, h, await repair(client, h, c), payments=[{"mode": "Cash", "amount": "880"}])
    assert r.status_code == 201, r.text
    assert (await _get(client, h, f"sales/{r.json()['id']}/invoice"))["invoice"]["repair_code"] == "9987"


async def test_only_the_gst_permission_sees_and_changes_it(client, admin_token):
    from tests.test_inventory_edit import _user
    h = _h(admin_token)
    await _enter(client, h)
    clerk, reader = await _user(client, h, ["sale:read", "print_settings:manage"]), await _user(client, h, ["gst:read"])
    assert (await client.get("/api/gst/registrations", headers=clerk)).status_code == 403
    assert (await client.get("/api/gst/registrations", headers=reader)).status_code == 200
    assert (await client.post("/api/gst/registrations", headers=reader, json=_body())).status_code == 403


async def test_two_people_entering_the_registration_at_once_save_it_once(client, admin_token):
    """Both take the branch lock: the second sees the first and is asked for a reason."""
    h = _h(admin_token)
    rs = await asyncio.gather(*(client.post("/api/gst/registrations", headers=h, json=_body(trade_name=n)) for n in ("One", "Two")))
    assert sorted(r.status_code for r in rs) == [201, 422], [r.text for r in rs]
    assert len(await _get(client, h, "gst/registrations")) == 1
