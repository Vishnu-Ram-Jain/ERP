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
    # The list of Settings → GST: 4 digits, with today's rate and the categories that use each code.
    assert {"7113", "7114", "7118", "7106", "7112"} <= {r["hsn_code"] for r in rows}
    silver = next(r for r in rows if r["hsn_code"] == "7113")
    assert (silver["hsn_name"], silver["is_active"], str(silver["gst_rate"])) == ("Silver jewellery and its parts", True, "3.000")
    assert {"LINKS", "HOOKS"} <= set(silver["categories"])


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
    """Owner 2026-12-27: one list. A code comes from Settings → GST with its rate; Products → HSN Codes shows it."""
    from sqlalchemy import delete

    from app.modules.gst.models import GstRate
    from app.modules.hsn_codes.models import HsnCode
    from tests.test_sales import _db
    h = await _h(admin_token)
    body = {"code": "7116", "kind": "HSN", "description": "Silver with pearls", "rate": "3", "valid_from": "2026-04-01", "reason": "New goods"}

    async def listed():
        return next((r for r in (await client.get("/api/hsn-codes", headers=h)).json() if r["hsn_code"] == "7116"), None)
    try:
        assert await listed() is None and (await client.post("/api/hsn-codes", headers=h, json={"hsn_code": "7116"})).status_code == 405
        created = await client.post("/api/gst/rates", headers=h, json=body)
        assert created.status_code == 201, created.text
        row = await listed()
        assert (row["hsn_name"], str(row["gst_rate"]), row["categories"], row["is_active"]) == ("Silver with pearls", "3.000", [], True)
        edited = {k: created.json()[k] for k in ("unit_code", "reference")} | {"description": "Pearl jewellery", "reason": "Better name"}
        assert (await client.put(f"/api/gst/rates/{created.json()['id']}", headers=h, json=edited)).status_code == 200
        assert (await listed())["hsn_name"] == "Pearl jewellery"
    finally:
        await _db(lambda s: s.execute(delete(HsnCode).where(HsnCode.hsn_code == "7116")))
        await _db(lambda s: s.execute(delete(GstRate).where(GstRate.code == "7116")))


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
