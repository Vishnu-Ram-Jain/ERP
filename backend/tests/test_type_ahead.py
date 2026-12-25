"""Type-ahead suggestions (Phase 3, item 8).

* Add Product > Purchase ID: GET /api/inventory/receipt-suggestions offers only posted
  purchases with pieces still to tag (no drafts, no cancelled, none fully tagged), matched
  on the current or earlier Purchase ID, ignoring case, after 5 characters, at most 10.
* The list-screen suggestions (Customer Mobile, Dealer/Purchase Contact Number, Inventory
  Tag Number, Purchase List Purchase ID) reuse the list filters: checked here for the same
  contains / case / limit behaviour.
"""
import uuid

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests._idem import tag_headers
from tests._unique import uniq
from tests.test_tagging import _make_purchase

pytestmark = pytest.mark.asyncio


def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _suggest(client, h, q, **params):
    r = await client.get("/api/inventory/receipt-suggestions", headers=h, params={"q": q, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def _tag(client, h, receipt_no, n):
    st = (await client.get(f"/api/inventory/receipt/{receipt_no}", headers=h)).json()
    line = st["lines"][0]
    body = {"receipt_no": receipt_no, "purchase_item_id": line["purchase_item_id"],
            "product_type_id": st["product_type_id"], "category_id": line["category_id"],
            "subcategory_id": line["subcategory_id"], "section_id": line["section_id"],
            "items": [{"gross_wt": "1.000", "sale_mc": "10"} for _ in range(n)]}
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json=body)
    assert r.status_code == 201, r.text


async def test_a_posted_purchase_with_pending_pieces_is_offered(client, admin_token):
    h = _h(admin_token)
    p = await _make_purchase(client, h, pcs=4)
    got = await _suggest(client, h, p["receipt_no"].lower())          # ignores case
    assert [s["receipt_no"] for s in got] == [p["receipt_no"]]
    s = got[0]
    assert s["pending_qty"] == 4 and s["dealer_name"] and s["transaction_date"] == "2026-02-02"
    # Anywhere in the number, not only at the start.
    assert p["receipt_no"] in [x["receipt_no"] for x in await _suggest(client, h, p["receipt_no"][3:])]


async def test_pending_count_follows_tagging_and_a_fully_tagged_purchase_is_not_offered(client, admin_token):
    h = _h(admin_token)
    p = await _make_purchase(client, h, pcs=3, gross="30.000")
    await _tag(client, h, p["receipt_no"], 2)
    assert (await _suggest(client, h, p["receipt_no"]))[0]["pending_qty"] == 1
    await _tag(client, h, p["receipt_no"], 1)
    assert await _suggest(client, h, p["receipt_no"]) == []


async def test_drafts_and_cancelled_purchases_are_not_offered(client, admin_token):
    h = _h(admin_token)
    p = await _make_purchase(client, h, pcs=2)
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Goods returned to dealer"})
    assert r.status_code == 200, r.text
    assert await _suggest(client, h, p["receipt_no"]) == []
    # Tagging it is refused too: eligibility is checked again when saving.
    st = await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)
    assert st.status_code == 422 and "cancelled" in st.json()["message"]


async def test_the_earlier_purchase_id_is_searched_too(client, admin_token):
    h = _h(admin_token)
    p = await _make_purchase(client, h, pcs=1)
    old = f"M2526Q{uniq(6).upper()}"
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET original_receipt_no = :o WHERE id = :i"),
                           {"o": old, "i": p["id"]})
    got = await _suggest(client, h, old[-8:].lower())
    assert [(s["receipt_no"], s["original_receipt_no"]) for s in got] == [(p["receipt_no"], old)]


async def test_five_characters_and_ten_results_at_most(client, admin_token):
    h = _h(admin_token)
    for _ in range(11):
        await _make_purchase(client, h, pcs=1)
    assert await _suggest(client, h, "Y252") == []
    assert await _suggest(client, h, "   Y252   ") == []
    many = await _suggest(client, h, "Y2526")
    assert len(many) == 10
    # Newest first: transaction date, then the latest purchase.
    assert many == sorted(many, key=lambda s: s["transaction_date"], reverse=True)
    r = await client.get("/api/inventory/receipt-suggestions", headers=h, params={"q": "Y2526", "limit": 11})
    assert r.status_code == 422


async def test_suggestions_need_inventory_read(client, admin_token):
    h = _h(admin_token)
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp = next(r for r in roles if r["name"] == "Employee")
    uname = f"ta{uuid.uuid4().hex[:8]}"
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "Passw0rd123", "full_name": "T", "role_id": emp["id"],
        "permission_codes": ["customer:read"]})
    assert r.status_code == 201, r.text
    tok = (await client.post("/api/auth/login", data={"username": uname, "password": "Passw0rd123"})).json()["access_token"]
    r = await client.get("/api/inventory/receipt-suggestions", headers=_h(tok), params={"q": "Y2526"})
    assert r.status_code == 403


async def test_list_filters_behind_the_other_suggestions(client, admin_token):
    """Customer Mobile, Dealer Contact and Tag Number suggestions use the list filters:
    contained anywhere, ignoring case, and limited by page_size=10."""
    h = _h(admin_token)
    tag = uniq(6)
    mobile = "6" + str(uuid.uuid4().int)[:9]
    c = await client.post("/api/customers", headers=h, json={"name": f"TA {tag}", "mobile": mobile, "pincode": "500089"})
    assert c.status_code == 201, c.text
    got = (await client.get("/api/customers", headers=h, params={"f_mobile": mobile[2:8], "page_size": 10})).json()
    assert mobile in [x["mobile"] for x in got["items"]]
    dealers = (await client.get("/api/dealers", headers=h, params={"contact_number": "90000", "page_size": 10})).json()
    assert len(dealers["items"]) <= 10
    p = await _make_purchase(client, h, pcs=1)
    await _tag(client, h, p["receipt_no"], 1)
    st = (await client.get(f"/api/inventory?f_receipt_no={p['receipt_no']}&status=all", headers=h)).json()
    tag_no = st["items"][0]["tag_number"]
    found = (await client.get("/api/inventory", headers=h, params={
        "f_tag_number": tag_no[1:].lower(), "page_size": 10, "status": "all"})).json()
    assert tag_no in [x["tag_number"] for x in found["items"]]
    purchases = (await client.get("/api/purchases", headers=h, params={"receipt_no": p["receipt_no"].lower(), "page_size": 10})).json()
    assert [x["receipt_no"] for x in purchases["items"]] == [p["receipt_no"]]


async def test_every_type_ahead_source_respects_its_list_permission(client, admin_token):
    """The six type-ahead fields read the list each sits on (customers, dealers, purchases,
    inventory) or the Add Product suggestions; each needs that list's read permission."""
    h = _h(admin_token)
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp = next(r for r in roles if r["name"] == "Employee")
    uname = f"tb{uuid.uuid4().hex[:8]}"
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "Passw0rd123", "full_name": "T", "role_id": emp["id"],
        "permission_codes": ["metal_rate:read"]})
    assert r.status_code == 201, r.text
    tok = (await client.post("/api/auth/login", data={"username": uname, "password": "Passw0rd123"})).json()["access_token"]
    for path, params in (("/api/customers", {"f_mobile": "98480"}), ("/api/dealers", {"contact_number": "90000"}),
                         ("/api/purchases", {"receipt_no": "Y2627"}), ("/api/purchases", {"contact_number": "90000"}),
                         ("/api/inventory", {"f_tag_number": "QAP-9"}),
                         ("/api/inventory/receipt-suggestions", {"q": "Y2627"})):
        assert (await client.get(path, headers=_h(tok), params=params)).status_code == 403, path
