"""Non-Tag Entry from Add Sale (owner 2026-12-24, Batch 2; D5).

Settings → Sales Configuration "Allow Non-Tag Entry from Add Sale" (off by default, print_settings:manage). While on,
a user with sale:create AND inventory:create saves the Non-Tag Entry form from Add Sale: the piece is created exactly
as Non-Tag Entry creates it and comes back ready for the bill. Retries with the same Idempotency-Key create nothing.
"""
import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests._nontag import nontag_refs
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h
from tests.test_sales import bill, customer, saved

pytestmark = pytest.mark.asyncio
URL = "/api/sales/non-tag-items"


def _key() -> str:
    return f"nt-{uuid.uuid4().hex}"


async def _count(sql: str) -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text(sql))).scalar_one()


async def _products() -> int:
    return await _count("SELECT COUNT(*) FROM products")


async def _body(client, h, **over) -> dict:
    return {**await nontag_refs(client, h), "name": "Sale NT", "gross_wt": "4.250", "pcs": 1, "mc": "12",
            "mc_type": "/gm", "wastage": "5", **over}


async def config(client, h, on: bool) -> None:
    cur = (await client.get("/api/print-settings/sales_config", headers=h)).json()
    r = await client.put("/api/print-settings/sales_config", headers=h,
                         json={"base_version": cur["version"], "settings": {"allow_non_tag_entry": on}})
    assert r.status_code == 200, r.text
    assert r.json()["settings"] == {"allow_non_tag_entry": on}


async def post(client, h, body, key=None):
    return await client.post(URL, headers={**h, "Idempotency-Key": key or _key()}, json=body)


async def test_the_setting_is_off_by_default_and_only_managers_change_it(client, admin_token):
    h = _h(admin_token)
    await config(client, h, False)
    seller = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read"])
    got = await client.get("/api/print-settings/sales_config", headers=seller)
    assert got.status_code == 200 and got.json()["settings"] == {"allow_non_tag_entry": False}
    assert got.json()["defaults"] == {"allow_non_tag_entry": False} and got.json()["catalogue"] == []
    r = await client.put("/api/print-settings/sales_config", headers=seller,
                         json={"base_version": got.json()["version"], "settings": {"allow_non_tag_entry": True}})
    assert r.status_code == 403
    assert (await client.get("/api/print-settings/sales_config")).status_code == 401
    bad = await client.put("/api/print-settings/sales_config", headers=h,
                           json={"base_version": got.json()["version"], "settings": {"allow_non_tag_entry": True, "x": 1}})
    assert bad.status_code == 422
    # It is not a printed document: no logo.
    for method in ("get", "delete"):
        assert (await getattr(client, method)("/api/print-settings/sales_config/logo", headers=h)).status_code == 404
    # Switched off: refused, nothing created.
    before = await _products()
    r = await post(client, seller, await _body(client, h))
    assert r.status_code == 409 and "switched off" in r.json()["message"] and r.json()["details"] == {"saved": False}
    assert await _products() == before


async def test_both_sale_and_stock_permissions_are_needed(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        body = await _body(client, h)
        before = await _products()
        only_sale = await _user(client, h, ["sale:create"])
        r = await post(client, only_sale, body)
        assert r.status_code == 403 and "inventory:create" in r.json()["message"]
        only_stock = await _user(client, h, ["inventory:create", "product_meta:read"])
        assert (await post(client, only_stock, body)).status_code == 403
        editor = await _user(client, h, ["sale:edit", "inventory:create"])
        assert (await post(client, editor, body)).status_code == 403
        assert (await client.post(URL, json=body, headers={"Idempotency-Key": _key()})).status_code == 401
        assert await _products() == before
    finally:
        await config(client, h, False)


async def test_the_piece_is_created_like_non_tag_entry_and_ready_for_the_bill(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        seller = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read", "sale:view_cost",
                                         "inventory:read"])
        body = await _body(client, h)
        before = await _products()
        r = await post(client, seller, body)
        assert r.status_code == 201, r.text
        piece = r.json()
        assert len(piece["tag_number"]) == 8 and piece["tag_number"].isdigit() and await _products() == before + 1
        # The same piece the standalone Non-Tag Entry makes from the same form (Purchase Value, charges).
        alone = await client.post("/api/inventory", headers=h, json=body)
        assert alone.status_code == 201, alone.text
        mine = (await client.get(f"/api/inventory/{piece['product_id']}", headers=h)).json()
        for f in ("purchase_value", "net_wt", "gross_wt", "net_mc", "sale_mc", "sale_mc_type", "status"):
            assert mine[f] == alone.json()[f], f
        assert mine["status"] == "in_stock" and mine["receipt_number"] in ("", None)
        assert piece["purchase_value"] == mine["purchase_value"]
        assert int(alone.json()["tag_number"]) > int(piece["tag_number"])       # normal numbering, next number
        # Audited like Non-Tag Entry, plus the Add Sale record.
        actions = await _count(f"SELECT COUNT(*) FROM audit_logs WHERE entity_type = 'product' AND entity_id = "
                               f"{piece['product_id']} AND action IN ('create', 'non_tag_from_sale')")
        assert actions == 2
        # Abandoned bill: the piece stays in stock and can be sold later, like any Non-Tag Entry.
        again = await client.get("/api/sales/sellable", headers=seller, params={"tag": piece["tag_number"]})
        assert again.status_code == 200 and again.json()["product_id"] == piece["product_id"]
        sale = await saved(client, h, bill(await customer(client, h), [piece["product_id"]]))
        assert sale["items"][0]["product_id"] == piece["product_id"]
    finally:
        await config(client, h, False)


async def test_cost_is_hidden_without_view_cost(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        seller = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read"])
        r = await post(client, seller, await _body(client, h))
        assert r.status_code == 201, r.text
        assert r.json()["purchase_value"] is None and r.json()["cost_visible"] is False
    finally:
        await config(client, h, False)


async def test_retries_never_create_a_second_piece(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        seller = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read"])
        body = await _body(client, h)
        key = _key()
        before = await _products()
        first = await post(client, seller, body, key)
        assert first.status_code == 201, first.text
        retry = await post(client, seller, body, key)
        assert retry.status_code == 201 and retry.headers.get("Idempotent-Replayed") == "true"
        assert retry.json()["product_id"] == first.json()["product_id"] and await _products() == before + 1
        # Same key, other body or other user: refused, nothing created.
        other = await post(client, seller, {**body, "gross_wt": "5"}, key)
        assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"
        someone = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read"])
        assert (await post(client, someone, body, key)).json()["code"] == "idempotency_conflict"
        assert await _products() == before + 1
        # Two copies sent at once: one piece.
        key2 = _key()
        a, b = await asyncio.gather(post(client, seller, body, key2), post(client, seller, body, key2))
        assert {a.status_code, b.status_code} == {201} and a.json()["product_id"] == b.json()["product_id"]
        assert await _products() == before + 2
        # A key is required.
        assert (await client.post(URL, headers=seller, json=body)).status_code == 422
    finally:
        await config(client, h, False)


async def test_a_refused_form_creates_nothing_and_uses_no_tag_number(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        seller = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read"])
        before = await _products()
        counter = await _count("SELECT next_value FROM tag_number_counter WHERE id = 1")
        r = await post(client, seller, await _body(client, h, gross_wt="0"))
        assert r.status_code == 422 and "gross_wt" in r.json()["details"]["field_errors"]
        r = await post(client, seller, await _body(client, h, receipt_number="Y2627X0001"))
        assert r.status_code == 422
        assert await _products() == before
        assert await _count("SELECT next_value FROM tag_number_counter WHERE id = 1") == counter
        assert await _count("SELECT COUNT(*) FROM audit_logs WHERE action = 'non_tag_from_sale' AND actor_user_id = "
                            "(SELECT MAX(id) FROM users)") == 0
    finally:
        await config(client, h, False)


async def test_the_standalone_non_tag_entry_is_unchanged_by_the_setting(client, admin_token):
    h = _h(admin_token)
    for on in (False, True):
        await config(client, h, on)
        r = await client.post("/api/inventory", headers=h, json=await _body(client, h))
        assert r.status_code == 201, r.text
    await config(client, h, False)
