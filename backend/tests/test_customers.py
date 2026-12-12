"""Tests for the Customer module."""
import re

import pytest

pytestmark = pytest.mark.asyncio


async def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_customer_lookups_seeded(client, admin_token):
    headers = await _auth(admin_token)
    types = (await client.get("/api/lookups/customer_type", headers=headers)).json()
    assert "Customer" in {t["label"] for t in types}


async def test_create_customer_generates_code(client, admin_token):
    headers = await _auth(admin_token)
    types = (await client.get("/api/lookups/customer_type", headers=headers)).json()
    type_id = next(t["id"] for t in types if t["label"] == "Customer")

    payload = {
        "name": "Sri Krishna",
        "mobile": "9966659323",
        "address": "Manikonda, Hyderabad",
        "pincode": "500089",
        "customer_type_id": type_id,
        "referrer_name": "Ramani",
        "referrer_mobile": "9550599294",
        "referral_count": 2,
    }
    resp = await client.post("/api/customers", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert re.fullmatch(r"MCUST\d{6}", body["code"]), body["code"]
    assert body["customer_type"]["label"] == "Customer"
    # Aggregates default to 0/None until Sales module exists
    assert body["no_of_sales"] == 0
    assert body["last_purchase_date"] is None
    assert body["enroll_date"] is not None  # defaults to today


async def test_customer_requires_mandatory_fields(client, admin_token):
    headers = await _auth(admin_token)
    resp = await client.post(
        "/api/customers", headers=headers, json={"name": "No Mobile"}
    )
    assert resp.status_code == 422  # mobile, address, pincode missing


async def test_customer_list_search_and_referrals(client, admin_token):
    headers = await _auth(admin_token)
    await client.post(
        "/api/customers",
        headers=headers,
        json={"name": "Lakshmi Prasanna", "mobile": "9963605007",
              "address": "Attapur", "pincode": "500048"},
    )
    listing = (await client.get("/api/customers?search=Lakshmi", headers=headers)).json()
    assert listing["total"] >= 1
    cust = listing["items"][0]
    assert "created_by_name" in cust

    ref = (await client.get(f"/api/customers/{cust['id']}/referrals", headers=headers)).json()
    assert "referral_count" in ref


async def test_customer_update_and_delete(client, admin_token):
    headers = await _auth(admin_token)
    created = (
        await client.post(
            "/api/customers",
            headers=headers,
            json={"name": "Temp Cust", "mobile": "9000000000",
                  "address": "X", "pincode": "500001"},
        )
    ).json()
    cid = created["id"]

    upd = await client.put(
        f"/api/customers/{cid}",
        headers=headers,
        json={"name": "Temp Cust Updated", "mobile": "9000000000",
              "address": "X", "pincode": "500001"},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Temp Cust Updated"

    dele = await client.delete(f"/api/customers/{cid}", headers=headers)
    assert dele.status_code == 204
    # Soft-deleted: no longer listed
    gone = await client.get(f"/api/customers/{cid}", headers=headers)
    assert gone.status_code == 404


async def test_chit_customer_filter(client, admin_token):
    headers = await _auth(admin_token)
    await client.post(
        "/api/customers",
        headers=headers,
        json={"name": "Chit Person", "mobile": "9111111111",
              "address": "Y", "pincode": "500002", "is_chit_customer": True},
    )
    chit = (await client.get("/api/customers?chit_only=true", headers=headers)).json()
    assert all(c["is_chit_customer"] for c in chit["items"])
    assert any(c["name"] == "Chit Person" for c in chit["items"])
