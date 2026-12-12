"""Tests for the Inventory (product item) module."""
import pytest
from tests._nontag import nontag_refs

pytestmark = pytest.mark.asyncio


async def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def test_inventory_lookups_seeded(client, admin_token):
    h = await _h(admin_token)
    inward = (await client.get("/api/lookups/inward_type", headers=h)).json()
    assert "SINGLE" in {i["label"] for i in inward}


async def test_create_inventory_computes_weights(client, admin_token):
    h = await _h(admin_token)
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    groups = (await client.get("/api/metal-rates/groups", headers=h)).json()
    p925 = next(p["id"] for g in groups if g["name"] == "Silver"
                for p in g["purities"] if p["label"] == "92.5")

    payload = {
        "tag_number": "TESTTAG001",
        "name": "SILVER BRACELET",
        "product_type_id": silver,
        "purity_id": p925,
        "pcs": 1,
        "pcs_rate": "5000.00",
        "gross_wt": "12.500",
        "less_wt": "2.500",
        "hm_charge": "45",       # sent by an earlier client: ignored (decision G)
        "hm_tax_pct": "18",
        "specifications": [{"name": "SIZE", "value": "5"}],
        "additional_charges": [{"charge_type": "Polish", "units": "pcs", "pieces": 1, "value": "50"}],
    }
    resp = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), **payload})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["net_wt"] == "10.000"          # 12.5 - 2.5
    assert body["pure_wt"] == "9.250"          # 10 * 92.5%
    assert body["avail_wt"] == "10.000"
    # H/M is no longer entered (decision G): a new direct entry stores 0, like tagging
    assert [float(body[k]) for k in ("hm_charge", "hm_tax_pct", "hm_with_tax")] == [0, 0, 0]
    assert body["total_amount"] == "5000.00"   # pcs_rate * pcs (default)
    assert body["specifications"][0]["value"] == "5"


async def test_tag_number_unique(client, admin_token):
    h = await _h(admin_token)
    base = {"tag_number": "DUPTAG", "name": "X", "gross_wt": "1", "less_wt": "0"}
    r1 = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), **base})
    assert r1.status_code == 201
    r2 = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), **base})
    assert r2.status_code == 409


async def test_inventory_list_and_summary(client, admin_token):
    h = await _h(admin_token)
    listing = (await client.get("/api/inventory", headers=h)).json()
    assert "summary" in listing
    assert listing["summary"]["count"] == listing["total"]
    assert listing["summary"]["total_gross_wt"] is not None
    # search
    res = (await client.get("/api/inventory?search=BRACELET", headers=h)).json()
    assert any("BRACELET" in r["name"] for r in res["items"])


async def test_an_edit_never_changes_the_locked_fields(client, admin_token):
    """ERP-DEV-033 (supersedes "tagged inventory is read-only"): an asset is edited with a
    reason, but its Tag Number, Purchase ID and Dealer never change, and a refused edit
    changes nothing. Photos still cannot be uploaded."""
    h = await _h(admin_token)
    created = (
        await client.post("/api/inventory", headers=h,
                          json={**await nontag_refs(client, h), "tag_number": "TMPTAG", "name": "Temp",
                                "gross_wt": "5", "less_wt": "1"})
    ).json()
    pid = created["id"]
    body = {"tag_number": "HACKED", "name": "Temp Updated", "gross_wt": "99",
            "receipt_number": "M2627RMO0001", "dealer_id": 1, "reason": "Trying to move it"}
    for method in ("put", "patch"):
        r = await client.request(method.upper(), f"/api/inventory/{pid}", headers=h, json=body)
        assert r.status_code == 422, r.text
        fe = r.json()["details"]["field_errors"]
        assert {"tag_number", "receipt_number", "dealer_id"} <= set(fe), fe
        assert "never changes" in fe["tag_number"]
    img = await client.post(f"/api/inventory/{pid}/image?field=portrait", headers=h,
                            files={"file": ("a.png", b"x", "image/png")})
    assert img.status_code == 409
    after = (await client.get(f"/api/inventory/{pid}", headers=h)).json()
    assert (after["tag_number"], after["name"], after["gross_wt"]) == ("TMPTAG", "Temp", "5.000")
    assert (await client.put("/api/inventory/999999", headers=h, json={})).status_code == 404


async def test_void_requires_reason(client, admin_token):
    h = await _h(admin_token)
    pid = (await client.post("/api/inventory", headers=h,
                             json={**await nontag_refs(client, h), "name": "Void me", "gross_wt": "2"})).json()["id"]
    assert (await client.delete(f"/api/inventory/{pid}", headers=h)).status_code == 422
    dele = await client.delete(f"/api/inventory/{pid}?reason=Tagged by mistake", headers=h)
    assert dele.status_code == 204
    # Voided pieces stay viewable (read-only) for traceability, but are no longer stock.
    v = (await client.get(f"/api/inventory/{pid}", headers=h)).json()
    assert v["status"] == "voided" and v["void_reason"] == "Tagged by mistake"
    listed = (await client.get("/api/inventory?search=Void me", headers=h)).json()["items"]
    assert pid not in [r["id"] for r in listed]


async def test_direct_entry_cannot_claim_a_receipt(client, admin_token):
    h = await _h(admin_token)
    r = await client.post("/api/inventory", headers=h,
                          json={"name": "Sneaky", "gross_wt": "1", "receipt_number": "M2627RMO0001"})
    assert r.status_code == 422 and "Purchase ID" in r.json()["message"]   # Phase 3 wording
