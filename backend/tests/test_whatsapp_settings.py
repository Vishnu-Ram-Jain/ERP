"""Settings → WhatsApp Integration (owner decisions D2, D5, D10; docs/WHATSAPP_MODULE.md).

Meta is never called: ``client.http_client`` is replaced by an ``httpx.MockTransport``. The .env values are set on the
in-memory settings object only (monkeypatch), never in a file."""
import json
import uuid

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.audit.models import AuditLog
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.main import app
from app.modules.whatsapp import client as wa_client
from app.rbac.models import Permission, Role
from app.rbac.permissions import PERMISSION_CATALOG

TOKEN = "EAAG-test-token-" + "x" * 40
APP_SECRET = "app-secret-" + "y" * 20
VERIFY = "verify-" + "z" * 20
CODES = {"whatsapp:send", "whatsapp:resend", "whatsapp_history:read", "whatsapp_settings:manage"}


def _h(token):
    return {"Authorization": f"Bearer {token}"}


async def _user(client, h, codes):
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp = next(r for r in roles if r["name"] == "Employee")
    uname = f"wa{uuid.uuid4().hex[:8]}"
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "Passw0rd123", "full_name": "WhatsApp Tester",
        "role_id": emp["id"], "permission_codes": codes})
    assert r.status_code == 201, r.text
    tok = (await client.post("/api/auth/login", data={"username": uname, "password": "Passw0rd123"})).json()
    return _h(tok["access_token"])


@pytest.fixture
def configured(monkeypatch):
    values = {"whatsapp_access_token": SecretStr(TOKEN), "whatsapp_phone_number_id": "1234567890",
              "whatsapp_business_account_id": "9876543210", "whatsapp_graph_api_version": "v23.0",
              "whatsapp_template_name": "invoice_document", "whatsapp_template_language": "en",
              "whatsapp_render_base_url": "http://127.0.0.1:8000"}
    for name, value in values.items():
        monkeypatch.setattr(settings, name, value)


@pytest.fixture
def webhook_secrets(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_app_secret", SecretStr(APP_SECRET))
    monkeypatch.setattr(settings, "whatsapp_webhook_verify_token", SecretStr(VERIFY))


def _meta(monkeypatch, handler):
    seen = []

    def wrapped(request: httpx.Request):
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(wa_client, "http_client", lambda: httpx.AsyncClient(
        base_url="https://graph.test", transport=httpx.MockTransport(wrapped)))
    return seen


TEMPLATE = {"name": "invoice_document", "language": "en", "status": "APPROVED", "category": "UTILITY",
            "components": [{"type": "HEADER", "format": "DOCUMENT"},
                           {"type": "BODY", "text": "Dear {{1}}, thank you for shopping at {{2}}. Your invoice "
                                                    "{{3}} dated {{4}} is attached."}]}


def _good(request: httpx.Request):
    if request.url.path.endswith("/message_templates"):
        return httpx.Response(200, json={"data": [TEMPLATE]})
    return httpx.Response(200, json={"display_phone_number": "+91 90000 00000", "verified_name": "Silvix Test",
                                     "quality_rating": "GREEN", "id": "1234567890"})


async def _audit_rows() -> list[AuditLog]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(AuditLog).where(AuditLog.entity_type == "whatsapp_settings")
                                     .order_by(AuditLog.id))).scalars())


async def _settings(client, h):
    r = await client.get("/api/whatsapp/settings", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _save(client, h, **changes):
    current = (await _settings(client, h))["state"]
    body = {"base_version": current["version"], "enabled": current["enabled"],
            "webhooks_enabled": current["webhooks_enabled"], **changes}
    return await client.put("/api/whatsapp/settings", headers=h, json=body)


async def _off(client, h):
    r = await _save(client, h, enabled=False, webhooks_enabled=False)
    assert r.status_code == 200, r.text


# --- permissions ---------------------------------------------------------------------------------------------------

def test_the_four_permissions_are_in_the_catalog():
    assert CODES <= {code for code, _, _ in PERMISSION_CATALOG}


async def test_the_employee_role_has_no_whatsapp_permission_by_default(client, admin_token):
    listed = {p["code"] for p in (await client.get("/api/rbac/permissions", headers=_h(admin_token))).json()
              if p["module"] == "whatsapp"}
    assert listed == CODES
    async with AsyncSessionLocal() as s:
        given = set((await s.execute(select(Permission.code).join(Role.permissions)
                                     .where(Role.name == "Employee"))).scalars())
    assert not given & CODES


async def test_every_settings_route_needs_the_settings_permission(client, admin_token):
    h = _h(admin_token)
    other = await _user(client, h, ["whatsapp:send", "whatsapp:resend", "whatsapp_history:read", "sale:read"])
    calls = [("GET", "/api/whatsapp/settings"), ("PUT", "/api/whatsapp/settings"),
             ("POST", "/api/whatsapp/settings/test"), ("POST", "/api/whatsapp/settings/pdf-check")]
    paths = {(m, r.path) for r in app.routes if getattr(r, "path", "").startswith("/api/whatsapp/settings")
             for m in r.methods}
    assert paths == set(calls)
    for method, path in calls:
        body = {"base_version": 0, "enabled": False, "webhooks_enabled": False} if method == "PUT" else None
        r = await client.request(method, path, headers=other, json=body)
        assert r.status_code == 403, (method, path, r.text)
        assert r.json()["code"] == "permission_denied"
    manager = await _user(client, h, ["whatsapp_settings:manage"])
    assert (await client.get("/api/whatsapp/settings", headers=manager)).status_code == 200


async def test_status_is_open_to_every_signed_in_user_and_shows_nothing_else(client, admin_token):
    plain = await _user(client, _h(admin_token), [])
    r = await client.get("/api/whatsapp/status", headers=plain)
    assert r.status_code == 200
    assert set(r.json()) == {"active", "delivery_status"}
    assert (await client.get("/api/whatsapp/status")).status_code == 401


# --- configuration and secrets ---------------------------------------------------------------------------------------

async def test_not_configured_cannot_be_switched_on(client, admin_token):
    h = _h(admin_token)
    data = await _settings(client, h)
    assert data["configuration"]["configured"] is False
    assert data["state"]["active"] is False
    r = await _save(client, h, enabled=True)
    assert r.status_code == 422
    assert r.json()["details"] == {"field": "enabled"}
    assert "WHATSAPP_ACCESS_TOKEN" in r.json()["message"]


async def test_no_response_or_audit_row_contains_a_secret(client, admin_token, configured, webhook_secrets,
                                                          monkeypatch):
    h = _h(admin_token)
    _meta(monkeypatch, _good)
    texts = [(await client.get("/api/whatsapp/settings", headers=h)).text,
             (await client.get("/api/whatsapp/status", headers=h)).text,
             (await client.post("/api/whatsapp/settings/test", headers=h)).text,
             (await _save(client, h, enabled=True, webhooks_enabled=True)).text]
    rows = await _audit_rows()
    assert {"test_connection", "update"} <= {a.action for a in rows}
    audit = json.dumps([[a.before, a.after] for a in rows], default=str)
    for text in texts + [audit]:
        for secret in (TOKEN, APP_SECRET, VERIFY):
            assert secret not in text
    items = {i["name"]: i for i in json.loads(texts[0])["configuration"]["items"]}
    for name in ("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_WEBHOOK_VERIFY_TOKEN"):
        assert items[name] == {"name": name, "secret": True, "required": name == "WHATSAPP_ACCESS_TOKEN",
                               "set": True, "value": None}
    assert items["WHATSAPP_PHONE_NUMBER_ID"]["value"] == "1234567890"
    await _off(client, h)


# --- the two switches ------------------------------------------------------------------------------------------------

async def test_switching_on_and_off_is_versioned_and_audited(client, admin_token, configured):
    h = _h(admin_token)
    r = await _save(client, h, enabled=True)
    assert r.status_code == 200, r.text
    state = r.json()["state"]
    assert state["enabled"] is True and state["active"] is True and state["webhooks_active"] is False
    status = (await client.get("/api/whatsapp/status", headers=h)).json()
    assert status == {"active": True, "delivery_status": False}
    stale = await client.put("/api/whatsapp/settings", headers=h, json={
        "base_version": state["version"] - 1, "enabled": False, "webhooks_enabled": False})
    assert stale.status_code == 409
    assert (await _settings(client, h))["state"]["enabled"] is True
    await _off(client, h)
    last = [a for a in await _audit_rows() if a.action == "update"][-2:]
    assert [a.after["enabled"] for a in last] == [True, False]
    assert last[1].before["version"] == last[0].after["version"]


async def test_a_switch_saved_on_stops_working_when_the_env_value_goes(client, admin_token, configured, monkeypatch):
    h = _h(admin_token)
    assert (await _save(client, h, enabled=True)).status_code == 200
    monkeypatch.setattr(settings, "whatsapp_access_token", SecretStr(""))
    state = (await _settings(client, h))["state"]
    assert state["enabled"] is True and state["active"] is False
    assert (await client.get("/api/whatsapp/status", headers=h)).json()["active"] is False
    await _off(client, h)


async def test_delivery_status_needs_sending_on_and_both_webhook_secrets(client, admin_token, configured,
                                                                          monkeypatch):
    h = _h(admin_token)
    r = await _save(client, h, enabled=False, webhooks_enabled=True)
    assert r.status_code == 422 and r.json()["details"] == {"field": "webhooks_enabled"}
    r = await _save(client, h, enabled=True, webhooks_enabled=True)
    assert r.status_code == 422 and "WHATSAPP_APP_SECRET" in r.json()["message"]
    monkeypatch.setattr(settings, "whatsapp_app_secret", SecretStr(APP_SECRET))
    r = await _save(client, h, enabled=True, webhooks_enabled=True)
    assert r.status_code == 422                                   # the verify token is still missing
    monkeypatch.setattr(settings, "whatsapp_webhook_verify_token", SecretStr(VERIFY))
    r = await _save(client, h, enabled=True, webhooks_enabled=True)
    assert r.status_code == 200, r.text
    assert r.json()["state"]["webhooks_active"] is True
    assert (await client.get("/api/whatsapp/status", headers=h)).json() == {"active": True, "delivery_status": True}
    await _off(client, h)


async def test_unknown_fields_are_refused(client, admin_token):
    h = _h(admin_token)
    r = await client.put("/api/whatsapp/settings", headers=h, json={
        "base_version": 0, "enabled": False, "webhooks_enabled": False, "access_token": "x"})
    assert r.status_code == 422


# --- test connection (sends nothing) ---------------------------------------------------------------------------------

async def test_connection_reads_the_number_and_the_template_and_sends_nothing(client, admin_token, configured,
                                                                               monkeypatch):
    h = _h(admin_token)
    seen = _meta(monkeypatch, _good)
    r = await client.post("/api/whatsapp/settings/test", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True, body
    assert [c["name"] for c in body["checks"]] == ["Business number", "Template"]
    assert body["state"]["last_test_ok"] is True
    assert {req.method for req in seen} == {"GET"}                 # nothing is sent or uploaded
    assert [req.url.path for req in seen] == ["/v23.0/1234567890", "/v23.0/9876543210/message_templates"]
    assert all(req.headers["Authorization"] == f"Bearer {TOKEN}" for req in seen)
    assert all(TOKEN not in str(req.url) for req in seen)


@pytest.mark.parametrize("change, expected", [
    ({"status": "PENDING"}, "not APPROVED"),
    ({"category": "MARKETING"}, "not UTILITY"),
    ({"components": [{"type": "HEADER", "format": "IMAGE"}, TEMPLATE["components"][1]]}, "not a Document"),
    ({"components": [TEMPLATE["components"][0], {"type": "BODY", "text": "Total {{1}} {{2}} {{3}} {{4}} {{5}}"}]},
     "exactly the 4 values"),
    ({"language": "en_US"}, "No template"),
])
async def test_connection_explains_what_is_wrong_with_the_template(client, admin_token, configured, monkeypatch,
                                                                    change, expected):
    def handler(request):
        if request.url.path.endswith("/message_templates"):
            return httpx.Response(200, json={"data": [{**TEMPLATE, **change}]})
        return _good(request)

    _meta(monkeypatch, handler)
    body = (await client.post("/api/whatsapp/settings/test", headers=_h(admin_token))).json()
    assert body["ok"] is False
    assert expected in body["checks"][-1]["detail"]


async def test_connection_explains_an_expired_token_without_showing_it(client, admin_token, configured, monkeypatch):
    _meta(monkeypatch, lambda request: httpx.Response(401, json={"error": {
        "message": "Error validating access token", "type": "OAuthException", "code": 190}}))
    body = (await client.post("/api/whatsapp/settings/test", headers=_h(admin_token))).json()
    assert body["ok"] is False
    assert "access token is invalid or has expired" in body["checks"][0]["detail"]
    assert TOKEN not in json.dumps(body)


async def test_connection_when_meta_cannot_be_reached(client, admin_token, configured, monkeypatch):
    def handler(request):
        raise httpx.ConnectError("no route", request=request)

    _meta(monkeypatch, handler)
    body = (await client.post("/api/whatsapp/settings/test", headers=_h(admin_token))).json()
    assert body["ok"] is False and "could not be reached" in body["checks"][0]["detail"]


async def test_connection_without_configuration_calls_nothing(client, admin_token, monkeypatch):
    seen = _meta(monkeypatch, _good)
    body = (await client.post("/api/whatsapp/settings/test", headers=_h(admin_token))).json()
    assert body["ok"] is False and body["checks"][0]["name"] == "Configuration"
    assert seen == []
