"""Filter options (owner's final review 2026-12-22): the searchable Dealer and Customer filters work for the users of
the screens that have them, without the dealer or customer module's read permission, and show only id, name and code."""
import uuid

import pytest

from tests._required import dealer_required
from tests._unique import uniq

pytestmark = pytest.mark.asyncio


def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _user_with(client, h, perms: list[str]) -> dict:
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp_role = next(r for r in roles if r["name"] == "Employee")
    uname, pw = f"f{uuid.uuid4().hex[:8]}", "Passw0rd123"
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": pw, "full_name": "T", "role_id": emp_role["id"], "permission_codes": perms})
    assert r.status_code == 201, r.text
    return _h((await client.post("/api/auth/login", data={"username": uname, "password": pw})).json()["access_token"])


async def test_dealer_and_customer_filter_options(client, admin_token):
    h = _h(admin_token)
    tag = uniq(6)
    d = await client.post("/api/dealers", headers=h, json={"name": f"Filter Dealer {tag}", "short_code": f"F{tag[:4]}",
                                                           "contact_number": "9876543210",
                                                           **await dealer_required(client, h)})
    assert d.status_code == 201, d.text
    d = d.json()
    mobile = f"9{uuid.uuid4().int % 10**9:09d}"
    cu = await client.post("/api/customers", headers=h, json={"name": f"Filter Customer {tag}", "mobile": mobile})
    assert cu.status_code == 201, cu.text
    cu = cu.json()
    stock = await _user_with(client, h, ["inventory:read"])
    sales = await _user_with(client, h, ["sale:read"])
    none = await _user_with(client, h, ["expense:read"])

    for who in (stock, sales):
        r = await client.get("/api/dealers/filter-options", headers=who, params={"search": tag})
        assert r.status_code == 200, r.text
        assert r.json() == [{"id": d["id"], "name": d["name"], "extra": d["short_code"]}]   # nothing else
        assert (await client.get("/api/dealers/filter-options", headers=who, params={"id": d["id"]})).json()[0]["id"] == d["id"]
    assert (await client.get("/api/dealers", headers=stock)).status_code == 403              # no dealer:read granted
    assert (await client.get(f"/api/dealers/{d['id']}", headers=stock)).status_code == 403

    r = await client.get("/api/customers/filter-options", headers=sales, params={"search": mobile})   # by mobile
    assert r.status_code == 200 and r.json() == [{"id": cu["id"], "name": cu["name"], "extra": cu["code"]}], r.text
    assert mobile not in r.text                                                              # never returned
    assert (await client.get("/api/customers", headers=sales)).status_code == 403
    assert (await client.get("/api/customers/filter-options", headers=stock)).status_code == 403
    for path in ("/api/dealers/filter-options", "/api/customers/filter-options"):
        assert (await client.get(path, headers=none)).status_code == 403
