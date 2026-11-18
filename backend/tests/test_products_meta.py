"""Tests for Products / Meta Data + the Product-Type unification."""
import pytest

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
                             json={"name": "TEST CAT", "product_type_id": silver})).json()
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
