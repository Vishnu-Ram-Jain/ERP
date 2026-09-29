"""Tests for the Dealer module."""
import re

import pytest

from tests._required import dealer_required

pytestmark = pytest.mark.asyncio


async def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _refs(client, headers):
    types = (await client.get("/api/lookups/dealer_type", headers=headers)).json()
    # Metal type is now the canonical Product Type list, not a lookup.
    metals = (await client.get("/api/product-types/options", headers=headers)).json()
    proofs = (await client.get("/api/lookups/proof_type", headers=headers)).json()
    return types, metals, proofs


async def test_dealer_lookups_seeded(client, admin_token):
    headers = await _auth(admin_token)
    types, metals, proofs = await _refs(client, headers)
    assert {t["label"] for t in types} >= {"Dealer", "Smith"}
    assert "Kacha Silver" in {m["label"] for m in metals}
    assert "Aadhaar Card" in {p["label"] for p in proofs}


async def test_create_dealer_generates_unique_id(client, admin_token):
    headers = await _auth(admin_token)
    types, metals, proofs = await _refs(client, headers)
    payload = {
        "name": "Sri Balaji Bullion",
        "short_code": "SBB01",
        "type_id": types[0]["id"],
        "metal_type_id": next(m["id"] for m in metals if m["label"] == "Silver"),
        "contact_number": "9876543210",
        "credit_value": "5000.00",
        "credit_metal": "100.500",
        "proof_type_id": proofs[0]["id"],
        "id_proof_number": "TS1420110062821",
        "state": "Telangana",
        "district": "Hyderabad",
        "enroll_date": "2026-09-13",
    }
    resp = await client.post("/api/dealers", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert re.fullmatch(r"MDLR\d{6}", body["unique_id"]), body["unique_id"]
    assert body["short_code"] == "SBB01"
    assert body["credit_value"] == "5000.00"
    assert body["metal_type"]["label"] == "Silver"


async def test_short_code_min_length(client, admin_token):
    headers = await _auth(admin_token)
    types, metals, _ = await _refs(client, headers)
    resp = await client.post(
        "/api/dealers",
        headers=headers,
        json={"name": "X", "short_code": "AB", "contact_number": "9",
              "type_id": types[0]["id"]},
    )
    assert resp.status_code == 422  # short_code must be > 3 chars


async def test_short_code_unique(client, admin_token):
    headers = await _auth(admin_token)
    types, _, _ = await _refs(client, headers)
    base = {"name": "Dup", "short_code": "DUPCODE", "contact_number": "9111111111",
            **await dealer_required(client, headers)}
    r1 = await client.post("/api/dealers", headers=headers, json=base)
    assert r1.status_code == 201
    r2 = await client.post("/api/dealers", headers=headers, json=base)
    assert r2.status_code == 409  # duplicate short code


async def test_dealer_list_totals_and_filter(client, admin_token):
    headers = await _auth(admin_token)
    types, metals, _ = await _refs(client, headers)
    await client.post(
        "/api/dealers", headers=headers,
        json={"name": "Karnataka Metals", "short_code": "KAR01",
              "contact_number": "9000000001", **await dealer_required(client, headers),
              "state": "Karnataka", "credit_value": "1000.00"},
    )
    listing = (await client.get("/api/dealers", headers=headers)).json()
    assert "page_totals" in listing
    assert listing["page_totals"]["count"] == len(listing["items"])
    # state filter
    kar = (await client.get("/api/dealers?state=Karnataka", headers=headers)).json()
    assert all("Karnataka" in (d["state"] or "") for d in kar["items"])


async def test_dealer_update_and_delete(client, admin_token):
    headers = await _auth(admin_token)
    types, _, _ = await _refs(client, headers)
    created = (
        await client.post(
            "/api/dealers", headers=headers,
            json={"name": "Temp Dealer", "short_code": "TMPD1",
                  "contact_number": "9222222222", **await dealer_required(client, headers)},
        )
    ).json()
    did = created["id"]
    upd = await client.put(
        f"/api/dealers/{did}", headers=headers,
        json={"name": "Temp Dealer 2", "short_code": "TMPD1",
              "contact_number": "9222222222", **await dealer_required(client, headers)},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Temp Dealer 2"

    dele = await client.delete(f"/api/dealers/{did}", headers=headers)
    assert dele.status_code == 204
    gone = await client.get(f"/api/dealers/{did}", headers=headers)
    assert gone.status_code == 404
