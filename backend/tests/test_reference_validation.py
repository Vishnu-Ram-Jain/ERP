"""DEF-05 — unknown master-data references get a field-specific 422 (not a generic
database 409), checked server-side after authorisation, and nothing is written."""
import pytest
from sqlalchemy import text

from app.core.database import engine
from tests._idem import tag_headers
from tests._nontag import nontag_refs
from tests._unique import uniq
from tests.test_purchase_transaction_type import _ctx, _create, _h, _post, _resubmit, payload, piece_line
from tests.test_tagging_hardening import _employee

pytestmark = pytest.mark.asyncio
MISSING = 987654


async def _count(table: str) -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()


def _assert_field_error(r, field):
    assert r.status_code == 422, r.text
    j = r.json()
    assert j["code"] == "validation_error" and field in j["details"]["field_errors"], j
    assert f"#{MISSING} was not found" in j["details"]["field_errors"][field]
    return j


@pytest.mark.parametrize("field", ["dealer_id", "product_type_id", "tax_detail_id", "tax_detail_sgst_id"])
async def test_unknown_header_reference_on_create(client, admin_token, field):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = await _count("purchases")
    r = await client.post("/api/purchases", headers=h, json=payload(c, [piece_line(c)], **{field: MISSING}))
    _assert_field_error(r, field)
    assert await _count("purchases") == before


# Line tax no longer exists (purchase-level tax): a line tax_id is refused outright
# (test_purchase_settlement.py), so it is not a line reference any more.
@pytest.mark.parametrize("field", ["category_id", "subcategory_id", "section_id", "hsn_id"])
async def test_unknown_line_reference_on_create(client, admin_token, field):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = await _count("purchase_items")
    r = await client.post("/api/purchases", headers=h, json=payload(c, [piece_line(c, **{field: MISSING})]))
    j = _assert_field_error(r, f"items.0.{field}")
    assert j["details"]["field_errors"][f"items.0.{field}"].startswith("Row 1:")
    assert await _count("purchase_items") == before


async def test_unknown_reference_on_draft_edit_and_amendment(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    d = await _create(client, h, payload(c, [piece_line(c)]))
    _assert_field_error(await client.put(f"/api/purchases/{d['id']}", headers=h,
                                         json=_resubmit(d, dealer_id=MISSING)), "dealer_id")
    p = await _post(client, h, d["id"])
    body = _resubmit(p, reason="Correct the section")
    body["items"][0]["section_id"] = MISSING
    _assert_field_error(await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body), "items.0.section_id")
    assert (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json()[0]["change_type"] == "post"


async def test_references_already_held_are_not_rechecked(client, admin_token):
    """A purchase whose dealer was later deleted can still be edited for other fields."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    from tests._required import dealer_required
    import uuid
    dl = await client.post("/api/dealers", headers=h, json={
        "name": "Ref Dealer", "short_code": "RFD" + uniq(4), "contact_number": "9000000099",
        **await dealer_required(client, h)})
    assert dl.status_code == 201, dl.text
    d = await _create(client, h, payload(c, [piece_line(c)], dealer_id=dl.json()["id"]))
    assert (await client.delete(f"/api/dealers/{dl.json()['id']}", headers=h)).status_code == 204
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=_resubmit(d, remark="unrelated edit"))
    assert r.status_code == 200, r.text
    # ...but a deleted dealer cannot be newly chosen.
    d2 = await _create(client, h, payload(c, [piece_line(c)]))
    r2 = await client.put(f"/api/purchases/{d2['id']}", headers=h, json=_resubmit(d2, dealer_id=dl.json()["id"]))
    assert r2.status_code == 422 and "dealer_id" in r2.json()["details"]["field_errors"]


@pytest.mark.parametrize("field", ["purity_id", "section_id", "dealer_id", "product_label_id", "floor_id",
                                   "weight_range_id", "inward_type_id", "order_type_id"])
async def test_unknown_reference_on_non_tag_entry(client, admin_token, field):
    h = _h(admin_token)
    before = await _count("products")
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "gross_wt": "2", field: MISSING})
    _assert_field_error(r, field)
    assert await _count("products") == before


async def test_lookup_reference_of_the_wrong_kind_is_refused(client, admin_token):
    h = _h(admin_token)
    weight_range = (await client.get("/api/lookups/weight_range", headers=h)).json()[0]["id"]
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "gross_wt": "2", "floor_id": weight_range})   # not a floor
    assert r.status_code == 422 and "floor_id" in r.json()["details"]["field_errors"]


async def test_unknown_inward_type_on_tagging_is_refused_after_the_key_check(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c)])))["id"])
    body = {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 1, "sale_price": "500",
            "inward_type_id": MISSING}
    keys_before = await _count("inventory_tag_requests")
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json=body)
    j = _assert_field_error(r, "inward_type_id")
    assert j["details"].get("idempotency_checked") is True           # nothing committed under the key
    assert await _count("inventory_tag_requests") == keys_before


async def test_authorisation_comes_before_reference_validation(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _uid, eh = await _employee(client, h, ["purchase:read"])
    r = await client.post("/api/purchases", headers=eh, json=payload(c, [piece_line(c)], dealer_id=MISSING))
    assert r.status_code == 403 and r.json()["code"] == "permission_denied"
    assert str(MISSING) not in r.text
