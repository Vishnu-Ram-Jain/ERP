"""DEF-06 — permission refusals use the application's error envelope.

The real response shapes, asserted exactly (the frontend's tests use these bodies):
* 403 (missing permission): {"code": "permission_denied", "message": ..., "details": {}}
* 401 (no / invalid token): FastAPI's {"detail": ...} with WWW-Authenticate — unchanged.
"""
import pytest

from tests._idem import new_key, tag_headers
from tests.test_purchase_transaction_type import _ctx, _create, _h, _post, payload, piece_line
from tests.test_tagging_hardening import _employee, _set_perms

pytestmark = pytest.mark.asyncio

FORBIDDEN = {"code": "permission_denied", "message": "You do not have permission to perform this action.", "details": {}}


async def test_tag_endpoint_403_is_the_application_envelope(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c)])))["id"])
    _uid, eh = await _employee(client, h, ["inventory:read"])
    r = await client.post("/api/inventory/tag", headers=tag_headers(eh), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 1, "sale_price": "500"})
    assert r.status_code == 403
    assert r.json() == FORBIDDEN                                     # exact shape, no "detail"


@pytest.mark.parametrize("method, path", [("GET", "/api/purchases"), ("GET", "/api/inventory"),
                                          ("POST", "/api/purchases"), ("GET", "/api/rbac/users")])
async def test_every_permission_refusal_uses_the_same_envelope(client, admin_token, method, path):
    h = _h(admin_token)
    _uid, eh = await _employee(client, h, [])
    r = await client.request(method, path, headers=eh, json={} if method == "POST" else None)
    assert r.status_code == 403 and r.json() == FORBIDDEN


async def test_401_shapes_are_unchanged(client):
    r = await client.post("/api/inventory/tag", headers={"Idempotency-Key": new_key()}, json={})
    assert r.status_code == 401 and r.json() == {"detail": "Not authenticated"}
    r = await client.post("/api/inventory/tag", headers={"Authorization": "Bearer bad.token", "Idempotency-Key": new_key()}, json={})
    assert r.status_code == 401 and r.json() == {"detail": "Could not validate credentials"}
    assert r.headers.get("www-authenticate") == "Bearer"


async def test_retry_403_after_a_committed_request_never_carries_the_key_check_marker(client, admin_token):
    """The frontend keeps an unresolved operation on a retry's 403 unless the refusal says
    the key was checked; an authorisation refusal never says so (nothing is looked up)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c)])))["id"])
    uid, eh = await _employee(client, h, ["inventory:create", "inventory:read"])
    key = new_key()
    body = {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 1, "sale_price": "500"}
    assert (await client.post("/api/inventory/tag", headers=tag_headers(eh, key), json=body)).status_code == 201
    await _set_perms(client, h, uid, ["inventory:read"])
    r = await client.post("/api/inventory/tag", headers=tag_headers(eh, key), json=body)
    assert r.status_code == 403 and r.json() == FORBIDDEN
    st = await client.get(f"/api/inventory/tag-requests/{key}", headers=eh)   # recovery still works
    assert st.status_code == 200 and st.json()["status"] == "recorded"
