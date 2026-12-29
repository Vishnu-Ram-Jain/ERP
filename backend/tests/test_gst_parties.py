"""GST details of customers and dealers (GST Phase 1A): a new or changed GSTIN is checked in full, an old value never
blocks a save, and dealers with missing details are listed, never blocked."""
import pytest
from sqlalchemy import update

from tests._required import dealer_required
from tests._unique import uniq
from tests.test_gst_masters import _audit, _get
from tests.test_purchase_transaction_type import _h
from tests.test_sales import _db, customer

pytestmark = pytest.mark.asyncio

GOOD, OTHER = "36ABCDE1234F1Z1", "27AAPFU0939F1ZV"
WRONG_CHECK = "36ABCDE1234F1Z5"


async def _dealer_body(client, h, **kw):
    return {"name": f"GST Dealer {uniq(4)}", "short_code": "GD" + uniq(5).upper(), "contact_number": "9000000020",
            **await dealer_required(client, h), **kw}


async def _new_dealer(client, h, **kw):
    r = await client.post("/api/dealers", headers=h, json=await _dealer_body(client, h, **kw))
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize(("fields", "field", "text"), [
    ({"gstin": "36ABCDE1234F1"}, "gstin", "15 characters"),
    ({"gstin": WRONG_CHECK}, "gstin", "last character does not match"),
    ({"gstin": OTHER, "state_code": "36"}, "state_code", "belongs to Maharashtra"),
    ({"state_code": "99"}, "state_code", "Choose a State"),
    ({"gst_reg_type": "regular"}, "gst_reg_type", "Enter the GSTIN"),
    ({"gst_reg_type": "unregistered", "gstin": GOOD}, "gst_reg_type", "has no GSTIN"),
    ({"gst_reg_type": "sez"}, "gst_reg_type", "Choose Unregistered")])
async def test_wrong_gst_details_are_refused(client, admin_token, fields, field, text):
    """The same rules for customers and dealers; only a customer's type needs a GSTIN."""
    h = _h(admin_token)
    body = {"name": "G", "mobile": "9" + str(abs(hash(str(fields))) % 10**9).zfill(9), "pincode": "500089", **fields}
    r = await client.post("/api/customers", headers=h, json=body)
    assert r.status_code == 422 and text in r.json()["details"]["field_errors"][field], r.text
    mine = {("gstin_number" if k == "gstin" else k): v for k, v in fields.items()}
    r = await client.post("/api/dealers", headers=h, json=await _dealer_body(client, h, **mine))
    if fields == {"gst_reg_type": "regular"}:
        assert r.status_code == 201 and r.json()["gst_missing"] == ["State", "GSTIN"], r.text
    else:
        assert r.status_code == 422 and text in r.json()["details"]["field_errors"]["gstin_number" if field == "gstin" else field], r.text


async def test_the_state_comes_from_the_gstin_or_the_states_name(client, admin_token):
    h = _h(admin_token)
    d = await _new_dealer(client, h, gstin_number="27aapfu0939f1zv", gst_reg_type="regular")
    assert (d["gstin_number"], d["state_code"], d["gst_missing"]) == (OTHER, "27", [])
    d = await _new_dealer(client, h, state="Telangana", gst_reg_type="unregistered")
    assert (d["state_code"], d["gst_missing"]) == ("36", [])            # confirmed unregistered: complete without a GSTIN
    d = await _new_dealer(client, h, state="Hyderabad side")
    assert (d["state_code"], d["gst_missing"]) == (None, ["GST registration type", "State", "GSTIN"])


async def test_an_old_value_never_blocks_a_save_and_changes_are_audited(client, admin_token):
    from app.modules.customers.models import Customer
    from app.modules.dealers.models import Dealer
    h = _h(admin_token)
    d = await _new_dealer(client, h)
    await _db(lambda s: s.execute(update(Dealer).where(Dealer.id == d["id"]).values(gstin_number="applied for")))
    body = {**await _dealer_body(client, h), "short_code": d["short_code"], "gstin_number": "applied for", "description": "new note"}
    r = await client.put(f"/api/dealers/{d['id']}", headers=h, json=body)
    assert r.status_code == 200 and r.json()["gstin_number"] == "applied for", r.text
    assert (await _audit("dealer", d["id"], "update")).after is None            # nothing about GST changed
    # A request that does not know the new fields keeps them.
    r = await client.put(f"/api/dealers/{d['id']}", headers=h, json={**body, "gstin_number": GOOD, "gst_reg_type": "regular"})
    assert r.status_code == 200, r.text
    log = await _audit("dealer", d["id"], "update")
    assert log.before == {"gstin_number": "applied for", "state_code": None, "gst_reg_type": None}
    assert log.after == {"gstin_number": GOOD, "state_code": "36", "gst_reg_type": "regular"}
    r = await client.put(f"/api/dealers/{d['id']}", headers=h, json={k: v for k, v in body.items() if k != "gstin_number"})
    assert (r.json()["gstin_number"], r.json()["state_code"], r.json()["gst_reg_type"]) == (GOOD, "36", "regular")

    cid = await customer(client, h)
    await _db(lambda s: s.execute(update(Customer).where(Customer.id == cid).values(gstin=WRONG_CHECK)))
    row = await _get(client, h, f"customers/{cid}")
    mine = {"name": row["name"], "mobile": row["mobile"], "pincode": "500089", "gstin": WRONG_CHECK}
    assert (await client.put(f"/api/customers/{cid}", headers=h, json=mine)).status_code == 200
    r = await client.put(f"/api/customers/{cid}", headers=h, json={**mine, "gstin": "36ABCDE1234F1Z7"})
    assert r.status_code == 422
    r = await client.put(f"/api/customers/{cid}", headers=h, json={**mine, "gstin": GOOD, "gst_reg_type": "composition"})
    assert r.status_code == 200 and (r.json()["state_code"], r.json()["gst_reg_type"]) == ("36", "composition")
    assert (await _audit("customer", cid, "update")).before["gstin"] == WRONG_CHECK


async def test_dealers_with_missing_details_are_listed(client, admin_token):
    h = _h(admin_token)
    full = await _new_dealer(client, h, gstin_number=GOOD, gst_reg_type="regular")
    part = await _new_dealer(client, h, state_code="36")
    for d, listed in ((full, False), (part, True)):
        r = await _get(client, h, f"dealers?gst_missing=true&dealer_id={d['id']}")
        assert (r["total"] == 1) is listed
    missing = (await _get(client, h, "gst/missing"))["dealers"]
    row = next(x for x in missing["items"] if x["id"] == part["id"])
    assert row["missing"] == ["GST registration type", "GSTIN"] and full["id"] not in {x["id"] for x in missing["items"]}
