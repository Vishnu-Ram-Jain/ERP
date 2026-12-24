"""Customers' WhatsApp numbers (owner decisions D6, D12, D14, D16; corrections 4 and 5; docs/WHATSAPP_MODULE.md).

A history table beside the customer master: the master and its responses never change; a correction ends the old
row and adds a new one; a stale screen gets a 409; the registered mobile is only a labelled suggestion."""
import uuid

from sqlalchemy import select

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal
from app.modules.whatsapp.models import CustomerWhatsAppNumber
from tests.test_whatsapp_settings import _h, _user

URL = "/api/whatsapp/customers/{}/number"


async def _customer(client, h, mobile=None, **kw):
    mobile = mobile or "9" + str(uuid.uuid4().int)[:9]
    r = await client.post("/api/customers", headers=h, json={"name": kw.pop("name", "WA Customer"), "mobile": mobile,
                                                             **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def _post(client, h, cid, **body):
    body.setdefault("source", "customer_profile")
    return await client.post(URL.format(cid), headers=h, json=body)


async def _rows(cid):
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(CustomerWhatsAppNumber).where(CustomerWhatsAppNumber.customer_id == cid)
                                     .order_by(CustomerWhatsAppNumber.id))).scalars())


async def test_the_registered_mobile_is_only_a_labelled_suggestion(client, admin_token):
    h = _h(admin_token)
    c = await _customer(client, h)
    r = await client.get(URL.format(c["id"]), headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["current"] is None and body["history"] == []
    assert body["suggestion"]["source"] == "registered_mobile"
    assert body["suggestion"]["number"] == "+91" + c["mobile"]
    assert await _rows(c["id"]) == []                                    # nothing stored by reading
    foreign = await _customer(client, h, mobile="+971501234567")
    assert (await client.get(URL.format(foreign["id"]), headers=h)).json()["suggestion"] is None


async def test_set_correct_no_whatsapp_and_remove_keep_the_whole_history(client, admin_token):
    h = _h(admin_token)
    c = await _customer(client, h)
    before = (await client.get(f"/api/customers/{c['id']}", headers=h)).json()

    r = await _post(client, h, c["id"], action="set", number="98480 12345", source="customer_created")
    assert r.status_code == 200, r.text
    first = r.json()["current"]
    assert first["number"] == "+919848012345" and first["display"] == "+91 98480 12345"
    assert first["source"] == "customer_created" and r.json()["suggestion"] is None

    r = await _post(client, h, c["id"], action="set", number="+91 98480 12345", expected_current_id=first["id"])
    assert r.status_code == 200 and r.json()["current"]["id"] == first["id"]     # same number: nothing written

    r = await _post(client, h, c["id"], action="set", number="+971 50 123 4567", expected_current_id=first["id"])
    second = r.json()["current"]
    assert second["number"] == "+971501234567"
    r = await _post(client, h, c["id"], action="no_whatsapp", expected_current_id=second["id"])
    third = r.json()["current"]
    assert third["no_whatsapp"] is True and third["number"] is None
    assert r.json()["suggestion"] is None                                # no suggestion while "No WhatsApp"
    r = await _post(client, h, c["id"], action="remove", expected_current_id=third["id"])
    body = r.json()
    assert body["current"] is None and body["suggestion"] is not None

    rows = await _rows(c["id"])
    assert [(x.number_e164, x.no_whatsapp, x.is_current, x.end_reason) for x in rows] == [
        ("+919848012345", False, False, "corrected"), ("+971501234567", False, False, "no_whatsapp"),
        (None, True, False, "removed")]
    assert [h_["id"] for h_ in body["history"]] == [x.id for x in reversed(rows)]   # newest first
    assert all(h_["set_by_name"] for h_ in body["history"])
    after = (await client.get(f"/api/customers/{c['id']}", headers=h)).json()
    after.pop("updated_at", None), before.pop("updated_at", None)
    assert after == before                                               # the customer master did not change

    async with AsyncSessionLocal() as s:
        logs = list((await s.execute(select(AuditLog).where(AuditLog.entity_type == "customer_whatsapp_number",
                                                            AuditLog.entity_id == c["id"])
                                     # Deterministic: oldest first (PostgreSQL returns rows in no fixed order).
                                     .order_by(AuditLog.id))).scalars())
    assert [a.action for a in logs] == ["whatsapp_number.set", "whatsapp_number.set", "whatsapp_number.no_whatsapp",
                                        "whatsapp_number.remove"]
    text = str([[a.before, a.after] for a in logs])
    assert "9848012345" not in text and "+91 98XXX XX345" in text        # masked in the audit


async def test_a_stale_screen_cannot_overwrite(client, admin_token):
    h = _h(admin_token)
    c = await _customer(client, h)
    first = (await _post(client, h, c["id"], action="set", number="9848012345")).json()["current"]
    r = await _post(client, h, c["id"], action="set", number="9848012346")            # screen showed "nothing"
    assert r.status_code == 409 and r.json()["code"] == "conflict"
    r = await _post(client, h, c["id"], action="set", number="9848012346", expected_current_id=first["id"] + 999)
    assert r.status_code == 409
    assert [x.number_e164 for x in await _rows(c["id"])] == ["+919848012345"]
    r = await _post(client, h, c["id"], action="remove", expected_current_id=None)
    assert r.status_code == 409


async def test_invalid_input_is_refused_with_the_field(client, admin_token):
    h = _h(admin_token)
    c = await _customer(client, h)
    r = await _post(client, h, c["id"], action="set", number="5848012345")
    assert r.status_code == 422 and r.json()["details"] == {"field": "number"}
    r = await _post(client, h, c["id"], action="no_whatsapp", number="9848012345")
    assert r.status_code == 422
    r = await _post(client, h, c["id"], action="set", number="9848012345", source="send_dialog")
    assert r.status_code == 422                                          # recorded only by a send (phase 5)
    r = await _post(client, h, c["id"], action="remove")
    assert r.status_code == 409                                          # nothing to remove
    assert (await _post(client, h, 999999, action="set", number="9848012345")).status_code == 404
    assert await _rows(c["id"]) == []


async def test_permissions(client, admin_token):
    h = _h(admin_token)
    c = await _customer(client, h)
    nobody = await _user(client, h, [])
    assert (await client.get(URL.format(c["id"]), headers=nobody)).status_code == 403
    assert (await _post(client, nobody, c["id"], action="set", number="9848012345")).status_code == 403

    reader = await _user(client, h, ["customer:read"])
    creator = await _user(client, h, ["customer:read", "customer:create"])
    editor = await _user(client, h, ["customer:read", "customer:update"])
    # Creation flows: customer:create records the first entry only.
    r = await _post(client, creator, c["id"], action="set", number="9848012345", source="customer_created")
    assert r.status_code == 200, r.text
    current = r.json()["current"]
    assert current["number"] is None and current["display"] == "+91 98XXX XX345"   # masked without customer:update
    r = await _post(client, creator, c["id"], action="set", number="9848012346", expected_current_id=current["id"])
    assert r.status_code == 403
    seen = (await client.get(URL.format(c["id"]), headers=reader)).json()
    assert seen["current"]["display"] == "+91 98XXX XX345" and seen["can_change"] is False
    full = (await client.get(URL.format(c["id"]), headers=editor)).json()
    assert full["current"]["number"] == "+919848012345" and full["can_change"] is True
    r = await _post(client, editor, c["id"], action="set", number="9848012346", expected_current_id=current["id"])
    assert r.status_code == 200 and r.json()["current"]["number"] == "+919848012346"


async def test_a_deleted_customer_is_not_found(client, admin_token):
    h = _h(admin_token)
    c = await _customer(client, h)
    assert (await client.delete(f"/api/customers/{c['id']}", headers=h)).status_code == 204
    assert (await client.get(URL.format(c["id"]), headers=h)).status_code == 404
    assert (await _post(client, h, c["id"], action="set", number="9848012345")).status_code == 404
