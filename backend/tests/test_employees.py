"""Tests for Phase 2: employees, lookups, RBAC user management, sensitive gating."""
import re

import pytest

from tests._required import employee_required

pytestmark = pytest.mark.asyncio


async def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _make_employee_payload(client, headers, name, doj="2026-09-13"):
    designations = (await client.get("/api/lookups/designation", headers=headers)).json()
    branches = (await client.get("/api/branches", headers=headers)).json()
    branch_id = branches[0]["id"]
    return {
        **await employee_required(client, headers),
        "name": name,
        "contact_number": "9999900000",
        "branch_id": branch_id,
        "default_branch_id": branch_id,
        "designation_id": designations[0]["id"],
        "doj": doj,
        "address1": "Manikonda",
        "salary": {"salary": "25000.00"},
        "bank": {"bank_id": None, "account_number": "1234567890", "ifsc_code": "HDFC0001"},
    }


async def test_lookups_seeded(client, admin_token):
    headers = await _auth(admin_token)
    desigs = (await client.get("/api/lookups/designation", headers=headers)).json()
    labels = {d["label"] for d in desigs}
    assert "Sales Executive" in labels


async def test_create_employee_generates_code(client, admin_token):
    headers = await _auth(admin_token)
    payload = await _make_employee_payload(client, headers, "Gadde Srinivas Reddy")
    resp = await client.post("/api/employees", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # M{MM}{YY}emp{NNN}  -> DOJ 2026-09-13 => M0926emp001
    assert re.fullmatch(r"M0926emp\d{3}", body["code"]), body["code"]
    assert body["salary"] == "25000.00"
    assert body["bank"]["account_number"] == "1234567890"


async def test_second_employee_sequence_increments(client, admin_token):
    headers = await _auth(admin_token)
    # ERP-DEV-078: the sequence is global, so other tests may have created employees first. Two
    # employees created one after the other get consecutive numbers, whatever ran before.
    codes = []
    for name in ("Satish Reddy", "Ravi Kumar"):
        p = await _make_employee_payload(client, headers, name)
        r = await client.post("/api/employees", headers=headers, json=p)
        assert r.status_code == 201, r.text
        codes.append(r.json()["code"])
    first, second = (re.fullmatch(r"M0926emp(\d{3,})", c) for c in codes)
    assert first and second, codes
    assert int(second.group(1)) == int(first.group(1)) + 1, codes


async def test_employee_list_and_active_toggle(client, admin_token):
    headers = await _auth(admin_token)
    listing = (await client.get("/api/employees?active=true", headers=headers)).json()
    assert listing["total"] >= 2
    emp_id = listing["items"][0]["id"]

    # Deactivate
    r = await client.patch(
        f"/api/employees/{emp_id}/active", headers=headers, json={"is_active": False}
    )
    assert r.status_code == 200

    active_ids = {
        e["id"] for e in (await client.get("/api/employees?active=true", headers=headers)).json()["items"]
    }
    inactive_ids = {
        e["id"] for e in (await client.get("/api/employees?active=false", headers=headers)).json()["items"]
    }
    assert emp_id not in active_ids
    assert emp_id in inactive_ids

    # Reactivate so other tests see it
    await client.patch(
        f"/api/employees/{emp_id}/active", headers=headers, json={"is_active": True}
    )


async def test_employee_search(client, admin_token):
    headers = await _auth(admin_token)
    res = (await client.get("/api/employees?search=Satish", headers=headers)).json()
    assert any("Satish" in e["name"] for e in res["items"])


async def test_rbac_user_without_salary_permission(client, admin_token):
    headers = await _auth(admin_token)

    # An employee to view
    p = await _make_employee_payload(client, headers, "K.Prasanthi")
    emp = (await client.post("/api/employees", headers=headers, json=p)).json()

    # Create a limited employee-user (read employees only, no salary/bank)
    roles = (await client.get("/api/rbac/roles", headers=headers)).json()
    emp_role = next(r for r in roles if r["name"] == "Employee")
    create = await client.post(
        "/api/rbac/users",
        headers=headers,
        json={
            "username": "sales1",
            "password": "sales123",
            "full_name": "Sales One",
            "role_id": emp_role["id"],
            "permission_codes": ["employee:read"],
        },
    )
    assert create.status_code == 201, create.text

    # Log in as the limited user
    login = await client.post(
        "/api/auth/login", data={"username": "sales1", "password": "sales123"}
    )
    sales_headers = await _auth(login.json()["access_token"])

    # Can read the employee, but salary & bank are hidden
    detail = (await client.get(f"/api/employees/{emp['id']}", headers=sales_headers)).json()
    assert detail["salary"] is None
    assert detail["bank"] is None

    # Cannot create employees (no permission)
    forbidden = await client.post(
        "/api/employees", headers=sales_headers, json=p
    )
    assert forbidden.status_code == 403

    # Admin (superuser) does see salary
    admin_detail = (await client.get(f"/api/employees/{emp['id']}", headers=headers)).json()
    assert admin_detail["salary"] == "25000.00"


async def test_pincode_format_validation(client, admin_token):
    headers = await _auth(admin_token)
    # Too short -> path validation 422 (no network call)
    resp = await client.get("/api/geo/pincode/123", headers=headers)
    assert resp.status_code == 422
