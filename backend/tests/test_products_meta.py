"""Tests for Products / Meta Data + the Product-Type unification."""
import pytest
from tests._hsn import code_id

pytestmark = pytest.mark.asyncio


async def _h(token):
    return {"Authorization": f"Bearer {token}"}


async def test_product_types_seeded(client, admin_token):
    rows = (await client.get("/api/product-types", headers=await _h(admin_token))).json()
    names = {r["name"] for r in rows}
    assert len(rows) == 12
    assert {"Silver", "Silver Articles", "Gold", "Diamond"} <= names


async def test_create_product_type(client, admin_token):
    h = await _h(admin_token)
    resp = await client.post(
        "/api/product-types", headers=h,
        json={"name": "Test Metal", "description": "x", "order_no": 99},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "Test Metal"
    # duplicate rejected
    dup = await client.post("/api/product-types", headers=h, json={"name": "Test Metal"})
    assert dup.status_code == 409


async def test_rate_groups_now_from_product_types(client, admin_token):
    """Silver Rates still groups by Silver / Silver Articles (now product types)."""
    groups = (await client.get("/api/metal-rates/groups", headers=await _h(admin_token))).json()
    names = {g["name"] for g in groups}
    assert names == {"Silver", "Silver Articles"}
    silver = next(g for g in groups if g["name"] == "Silver")
    assert len(silver["purities"]) == 7


async def test_daily_rate_has_extra_columns(client, admin_token):
    h = await _h(admin_token)
    groups = (await client.get("/api/metal-rates/groups", headers=h)).json()
    silver = next(g for g in groups if g["name"] == "Silver")
    p = next(x for x in silver["purities"] if x["label"] == "99.9")
    await client.put(
        "/api/metal-rates/daily", headers=h,
        json={"rate_date": "2026-09-14", "base_rate": "242.00"},
    )
    rows = (await client.get("/api/metal-rates/daily?date=2026-09-14", headers=h)).json()
    row = next(r for r in rows if r["purity_id"] == p["id"])
    assert row["rate_per_gram"] == "242.00"
    # extras default to the base rate
    assert row["online_rate"] == "242.00"
    assert row["unit"] == "1/gm"


async def test_create_meta_records(client, admin_token):
    h = await _h(admin_token)
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")

    # Metal standard
    ms = await client.post("/api/metal-standards", headers=h,
                           json={"name": "Test Std", "product_type_id": silver})
    assert ms.status_code == 201, ms.text

    # Purity (new)
    pu = await client.post("/api/metal-rates/purities", headers=h,
                           json={"product_type_id": silver, "value": "88", "label": "88"})
    assert pu.status_code == 201, pu.text
    assert pu.json()["product_type"]["label"] == "Silver"
    # duplicate rejected
    dup = await client.post("/api/metal-rates/purities", headers=h,
                            json={"product_type_id": silver, "value": "88"})
    assert dup.status_code == 409
    purities = (await client.get("/api/metal-rates/purities", headers=h)).json()
    assert any(p["label"] == "88" for p in purities)
    # clean up so the "exactly 7 Silver purities" assertions elsewhere hold
    await client.delete(f"/api/metal-rates/purities/{pu.json()['id']}", headers=h)

    # Category -> Subcategory -> Specification chain
    cat = (await client.post("/api/product-categories", headers=h,
                             json={"name": "TEST CAT", "product_type_id": silver, "hsn_id": await code_id(client, h)})).json()
    sub = await client.post("/api/product-subcategories", headers=h,
                            json={"name": "Test Sub", "category_id": cat["id"],
                                  "product_type_id": silver, "short_code": "TSB",
                                  "tag_prefix": "TSC"})
    assert sub.status_code == 201, sub.text
    spec = await client.post("/api/product-specifications", headers=h,
                             json={"product_type_id": silver, "category_id": cat["id"],
                                   "subcategory_id": sub.json()["id"],
                                   "name": "SIZE 5", "value": "5"})
    assert spec.status_code == 201, spec.text

    # Product label
    lbl = await client.post("/api/product-labels", headers=h,
                            json={"name": "Test Label", "display_name": "Test Label"})
    assert lbl.status_code == 201, lbl.text


async def test_meta_lists(client, admin_token):
    h = await _h(admin_token)
    standards = (await client.get("/api/metal-standards", headers=h)).json()
    assert any(s["name"] == "999" for s in standards)
    cats = (await client.get("/api/product-categories", headers=h)).json()
    assert any(c["name"] == "BAR SILVER" for c in cats)
    labels = (await client.get("/api/product-labels", headers=h)).json()
    assert any(x["name"] == "Bangles" for x in labels)
    # empty lists still return 200
    assert (await client.get("/api/product-subcategories", headers=h)).status_code == 200
    assert (await client.get("/api/product-specifications", headers=h)).status_code == 200


async def test_subcategory_is_created_without_a_short_code(client, admin_token):
    """ERP-DEV-014: the Subcategory form no longer has a Short Code. It stays optional on the
    server; an existing value is kept when the client sends it back (the form does). Neither the
    Short Code nor the Tag Prefix takes part in new Tag Numbers (8 digits from the shop-wide
    counter, owner approval 2026-12-16)."""
    from app.modules.inventory.numbering import is_valid_tag_number
    from tests._nontag import nontag_refs

    h = await _h(admin_token)
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    cat = (await client.post("/api/product-categories", headers=h,
                             json={"name": "SC Test Cat", "product_type_id": types["Silver"], "hsn_id": await code_id(client, h)})).json()
    r = await client.post("/api/product-subcategories", headers=h, json={
        "name": "No Code Sub", "category_id": cat["id"], "product_type_id": types["Silver"]})
    assert r.status_code == 201, r.text
    assert (r.json()["short_code"], r.json()["tag_prefix"]) == ("", "")
    # An older subcategory's Short Code (historical data) survives an edit.
    old = (await client.post("/api/product-subcategories", headers=h, json={
        "name": "Old Code Sub", "category_id": cat["id"], "product_type_id": types["Silver"],
        "short_code": "COINS"})).json()
    body = {"name": "Old Code Sub 2", "category_id": cat["id"], "product_type_id": types["Silver"],
            "short_code": old["short_code"]}
    r = await client.put(f"/api/product-subcategories/{old['id']}", headers=h, json=body)
    assert r.status_code == 200 and r.json()["short_code"] == "COINS", r.text
    # A piece of that subcategory still gets a plain 8-digit Tag Number: no prefix, no code.
    piece = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "category_id": cat["id"], "subcategory_id": old["id"],
        "name": "Coin", "gross_wt": "1"})
    assert piece.status_code == 201, piece.text
    assert is_valid_tag_number(piece.json()["tag_number"])


async def test_subcategory_edit_without_tag_prefix_keeps_it(client, admin_token):
    """Owner 2026-12-22: Tag Prefix left the Subcategory screens; an edit that does not send
    it keeps the stored (historical) value."""
    h = await _h(admin_token)
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    cat = (await client.post("/api/product-categories", headers=h,
                             json={"name": "TP Keep Cat", "product_type_id": types["Silver"], "hsn_id": await code_id(client, h)})).json()
    sub = (await client.post("/api/product-subcategories", headers=h, json={
        "name": "TP Keep Sub", "category_id": cat["id"], "product_type_id": types["Silver"],
        "tag_prefix": "OLD"})).json()
    r = await client.put(f"/api/product-subcategories/{sub['id']}", headers=h, json={
        "name": "TP Keep Sub 2", "category_id": cat["id"], "product_type_id": types["Silver"]})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["tag_prefix"]) == ("TP Keep Sub 2", "OLD")


async def test_section_and_category_edits_without_floor_keep_it(client, admin_token):
    """Owner 2026-12-22: Floor left the screens; an edit that does not send it keeps the
    stored floor (historical data and existing inventory relationships are unchanged)."""
    h = await _h(admin_token)
    floor = (await client.get("/api/lookups/floor", headers=h)).json()[0]["id"]
    sec = (await client.post("/api/product-sections", headers=h, json={"name": "Floor Keep Sec", "floor_id": floor})).json()
    r = await client.put(f"/api/product-sections/{sec['id']}", headers=h, json={"name": "Floor Keep Sec 2"})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["floor_id"]) == ("Floor Keep Sec 2", floor)
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    cat = (await client.post("/api/product-categories", headers=h, json={
        "name": "Floor Keep Cat", "product_type_id": types["Silver"], "floor": "Ground", "hsn_id": await code_id(client, h)})).json()
    r = await client.put(f"/api/product-categories/{cat['id']}", headers=h, json={
        "name": "Floor Keep Cat 2", "product_type_id": types["Silver"]})
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["floor"]) == ("Floor Keep Cat 2", "Ground")
