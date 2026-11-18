"""End-to-end smoke tests for the Phase 0 + Phase 1 foundation."""
import pytest

from app.common.dates import business_today

pytestmark = pytest.mark.asyncio


async def test_health(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


async def test_login_and_me(client, admin_token):
    resp = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["username"] == "admin"
    assert body["is_superuser"] is True
    assert body["permissions"] == ["*"]


async def test_login_bad_password(client):
    resp = await client.post(
        "/api/auth/login", data={"username": "admin", "password": "wrong"}
    )
    assert resp.status_code == 401


async def test_me_requires_auth(client):
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


async def test_rate_groups_seeded(client, admin_token):
    resp = await client.get(
        "/api/metal-rates/groups",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    groups = resp.json()
    names = {g["name"] for g in groups}
    assert names == {"Silver", "Silver Articles"}
    silver = next(g for g in groups if g["name"] == "Silver")
    assert len(silver["purities"]) == 7  # 99.9, 96.8, 92.5, 90, 80, 70, 65


async def test_set_and_read_daily_rates(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    today = business_today().isoformat()

    groups = (await client.get("/api/metal-rates/groups", headers=headers)).json()
    silver = next(g for g in groups if g["name"] == "Silver")
    p999 = next(p for p in silver["purities"] if p["label"] == "99.9")

    # Set a rate
    resp = await client.put(
        "/api/metal-rates/daily",
        headers=headers,
        json={"rate_date": today, "base_rate": "242.50"},
    )
    assert resp.status_code == 200, resp.text

    # Read it back via /live: the 99.9 rate is exactly the entered base rate ...
    live = (await client.get("/api/metal-rates/live", headers=headers)).json()
    row = next(r for r in live if r["purity_id"] == p999["id"])
    assert row["rate_per_gram"] == "242.50" and row["is_base"] is True

    # ... and every other active purity was calculated from it (none left unset)
    assert all(r["rate_per_gram"] is not None for r in live)

    # Update the same rate (idempotent upsert)
    resp = await client.put(
        "/api/metal-rates/daily",
        headers=headers,
        json={"rate_date": today, "base_rate": "245.00"},
    )
    assert resp.status_code == 200
    live = (await client.get("/api/metal-rates/live", headers=headers)).json()
    row = next(r for r in live if r["purity_id"] == p999["id"])
    assert row["rate_per_gram"] == "245.00"


async def test_rate_validation_rejects_zero(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    resp = await client.put(
        "/api/metal-rates/daily",
        headers=headers,
        json={"rate_date": business_today().isoformat(), "base_rate": "0"},
    )
    assert resp.status_code == 422  # gt=0 constraint
