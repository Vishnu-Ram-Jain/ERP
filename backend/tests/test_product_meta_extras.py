"""Tests for the new Meta Data tables: Section, HSN, Tax master."""
import pytest
from tests._nontag import nontag_refs

pytestmark = pytest.mark.asyncio


async def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def test_taxes_seeded(client, admin_token):
    h = await _h(admin_token)
    rows = (await client.get("/api/taxes", headers=h)).json()
    labels = [r["label"] for r in rows]
    # Only the rows a workflow uses, each exactly once (GST Phase 1A).
    for label in ("CGST - 1.5 (Purchase)", "SGST - 1.5 (Purchase)", "IGST - 3 (Purchase)", "CGST - 1.5 (Sale)",
                  "SGST - 1.5 (Sale)", "IGST - 3 (Sale_Others)", "CGST - 9 (Repair)", "SGST - 9 (Repair)",
                  "IGST - 18 (Repair_Others)"):
        assert labels.count(label) == 1, label
    assert not [x for x in labels if any(w in x for w in ("Gift", "Stone", "Karigar", "Accessories", "Expense"))]


async def test_sections_seeded_with_floor(client, admin_token):
    h = await _h(admin_token)
    rows = (await client.get("/api/product-sections", headers=h)).json()
    names = {r["name"] for r in rows}
    assert "Necklace Section" in names
    nk = next(r for r in rows if r["name"] == "Necklace Section")
    assert nk["floor"] and nk["floor"]["label"] == "Ground Floor"


async def test_hsn_seeded(client, admin_token):
    h = await _h(admin_token)
    rows = (await client.get("/api/hsn-codes", headers=h)).json()
    silver = next(r for r in rows if r["hsn_code"] == "711311")
    assert silver["hsn_type"] == "Receipt"
    assert silver["product_type"]["label"] == "Silver"
    assert str(silver["tax_pct"]) in ("3.000", "3")


async def test_section_crud(client, admin_token):
    h = await _h(admin_token)
    floors = (await client.get("/api/lookups/floor", headers=h)).json()
    gf = next(f["id"] for f in floors if f["label"] == "Ground Floor")
    created = await client.post("/api/product-sections", headers=h,
                                json={"name": "Test Section", "floor_id": gf})
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    upd = await client.put(f"/api/product-sections/{sid}", headers=h,
                           json={"name": "Test Section 2", "floor_id": gf})
    assert upd.json()["name"] == "Test Section 2"
    assert (await client.delete(f"/api/product-sections/{sid}", headers=h)).status_code == 204


async def test_hsn_crud_with_tax(client, admin_token):
    h = await _h(admin_token)
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    taxes = (await client.get("/api/taxes", headers=h)).json()
    tax = next(t for t in taxes if t["label"] == "SGST - 1.5 (Sale)")
    created = await client.post("/api/hsn-codes", headers=h, json={
        "product_type_id": silver, "hsn_name": "Silver Test", "hsn_code": "7112",
        "hsn_type": "Issue", "tax_id": tax["id"], "tax_pct": "1.5",
    })
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["tax"]["label"] == "SGST - 1.5 (Sale)"
    assert body["product_type"]["label"] == "Silver"


async def test_inventory_uses_section_table(client, admin_token):
    """A product's section now resolves against product_sections, not the lookup."""
    h = await _h(admin_token)
    sections = (await client.get("/api/product-sections", headers=h)).json()
    sec = sections[0]
    prod = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h),
        "name": "Section Test",
        "gross_wt": "2", "less_wt": "0", "section_id": sec["id"],
    })
    assert prod.status_code == 201, prod.text
    assert prod.json()["section"]["label"] == sec["name"]
