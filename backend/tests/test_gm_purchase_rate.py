"""INV-015 — every asset carries its purchase line's rate (owner-confirmed 2026-12-01).

* Piece assets: the line's Piece Rate (per piece) — unchanged behaviour.
* gm and legacy assets: the line's Rate/Grm (per gram of pure weight), stored in
  ``purchase_rate`` at tagging; a later Rate/Grm amendment updates it on assets still in
  stock (one ``purchase_rate_amend`` audit entry each); voided and reversed assets keep
  their historical rate.
* The gm tagging dialog's own per-piece rate still sets Pcs Rate and Total Amount; no
  purchase or asset calculation changes.
* Non-Tag entries keep the Purchase Rate typed on their form.
* The Inventory List and Asset Details return the same rate (and the purchase line link
  the frontend uses for the unit).
"""
import uuid

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests._idem import tag_headers
from tests._nontag import nontag_refs
from tests.test_purchase_transaction_type import (
    _create, _ctx, _h, _post, _resubmit, gm_line, payload, piece_line,
)

pytestmark = pytest.mark.asyncio


async def _posted(client, h, c, lines):
    return await _post(client, h, (await _create(client, h, payload(
        c, lines, invoice_no=f"INV015-{uuid.uuid4().hex[:8]}")))["id"])


async def _tag_gm(client, h, p, idx, pieces):
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][idx]["id"], "items": pieces})
    assert r.status_code == 201, r.text
    return r.json()["created"]


async def _asset(client, h, tag):
    r = await client.get(f"/api/inventory/asset/{tag}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _list_row(client, h, tag, status="in_stock"):
    r = await client.get("/api/inventory", headers=h, params={"search": tag, "status": status, "page_size": 50})
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["items"] if x["tag_number"] == tag)


async def _amend_rate(client, h, p, idx, rate):
    detail = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    body = _resubmit(detail, reason="Rate per gram corrected on the bill")
    body["items"][idx]["rate_per_gram"] = rate
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def _rate_audits(product_id):
    async with engine.connect() as conn:
        return (await conn.execute(text(
            "SELECT COUNT(*) FROM audit_logs WHERE action = 'purchase_rate_amend' "
            "AND entity_type = 'product' AND entity_id = :i"), {"i": product_id})).scalar()


# ------------------------------------------------------------------ tagging
async def test_gm_asset_inherits_the_line_rate_per_gram_and_keeps_its_own_values(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10", rate_per_gram="800")])
    created = await _tag_gm(client, h, p, 0, [{"gross_wt": "4", "piece_rate": "40", "sale_mc": "10"}, {"gross_wt": "6", "sale_mc": "10"}])
    a, b = [await _asset(client, h, x["tag_number"]) for x in created]
    # Sales Stage 2: the per-piece value entered at tagging is the Sale Rate (the earlier
    # field name piece_rate still works); the purchase-side Piece Rate stays 0.
    assert (a["transaction_type"], a["purchase_rate"], a["pcs_rate"], a["sale_price"], a["total_amount"]) == (
        "gm", "800.00", "0.00", "40.00", "40.00")
    assert (b["purchase_rate"], b["pcs_rate"], b["sale_price"], b["total_amount"]) == ("800.00", "0.00", "0.00", "0.00")
    row = await _list_row(client, h, a["tag_number"])
    assert (row["purchase_rate"], row["transaction_type"], row["purchase_item_id"]) == ("800.00", "gm", p["items"][0]["id"])
    assert a["purchase_item_id"] == row["purchase_item_id"]


async def test_piece_asset_is_unchanged(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [piece_line(c, pcs=1, rate="250")])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 1, "sale_price": "500"})
    assert r.status_code == 201, r.text
    a = await _asset(client, h, r.json()["created"][0]["tag_number"])
    assert (a["transaction_type"], a["pcs_rate"], a["purchase_rate"], a["total_amount"]) == ("piece", "250.00", "0.00", "250.00")
    row = await _list_row(client, h, a["tag_number"])
    assert (row["pcs_rate"], row["purchase_rate"], row["purchase_item_id"]) == ("250.00", "0.00", p["items"][0]["id"])


async def test_non_tag_entry_keeps_its_own_purchase_rate(client, admin_token):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "gross_wt": "4.5", "purchase_rate": "125.50"})
    assert r.status_code == 201, r.text
    row = await _list_row(client, h, r.json()["tag_number"])
    assert (row["purchase_rate"], row["purchase_item_id"], row["transaction_type"]) == ("125.50", None, None)


# ------------------------------------------------------------------ amendment
async def test_rate_amendment_updates_only_in_stock_gm_assets_with_an_audit_entry(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="12", rate_per_gram="800")])
    keep, void = await _tag_gm(client, h, p, 0, [{"gross_wt": "4", "piece_rate": "40", "sale_mc": "10"}, {"gross_wt": "4", "sale_mc": "10"}])
    r = await client.delete(f"/api/inventory/{void['id']}?reason=Tagged by mistake", headers=h)
    assert r.status_code == 204
    before = await _asset(client, h, keep["tag_number"])

    amended = await _amend_rate(client, h, p, 0, "820")
    a = await _asset(client, h, keep["tag_number"])
    v = await _asset(client, h, void["tag_number"])
    assert a["purchase_rate"] == "820.00"
    assert (a["pcs_rate"], a["total_amount"], a["mc"], a["net_mc"], a["hm_with_tax"]) == (
        before["pcs_rate"], before["total_amount"], before["mc"], before["net_mc"], before["hm_with_tax"])
    assert (v["status"], v["purchase_rate"]) == ("voided", "800.00")
    assert await _rate_audits(keep["id"]) == 1 and await _rate_audits(void["id"]) == 0
    assert (await _list_row(client, h, keep["tag_number"]))["purchase_rate"] == "820.00"
    # The purchase itself is recomputed exactly as before: pure 11.100 g x 820 + MC 50 flat.
    assert amended["items"][0]["sub_total"] == "9152.00"


async def test_cancelled_purchase_reversed_assets_keep_their_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10", rate_per_gram="800")])
    (asset,) = await _tag_gm(client, h, p, 0, [{"gross_wt": "4", "sale_mc": "10"}])
    await _amend_rate(client, h, p, 0, "810")
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Goods returned"})
    assert r.status_code == 200, r.text
    a = await _asset(client, h, asset["tag_number"])
    assert (a["status"], a["purchase_rate"]) == ("reversed", "810.00")
    assert await _rate_audits(asset["id"]) == 1


async def test_piece_rate_amendment_does_not_touch_gm_assets_and_vice_versa(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10", rate_per_gram="800"),
                                     piece_line(c, pcs=2, rate="250")])
    (g,) = await _tag_gm(client, h, p, 0, [{"gross_wt": "4", "sale_mc": "10"}])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][1]["id"], "quantity": 1, "sale_price": "500"})
    piece = r.json()["created"][0]
    await _amend_rate(client, h, p, 0, "805")
    pa = await _asset(client, h, piece["tag_number"])
    assert (pa["pcs_rate"], pa["purchase_rate"], pa["total_amount"]) == ("250.00", "0.00", "250.00")
    assert (await _asset(client, h, g["tag_number"]))["purchase_rate"] == "805.00"


async def test_legacy_line_assets_are_treated_as_gm(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10", rate_per_gram="700")])
    async with engine.begin() as conn:  # legacy lines can no longer be created via the API
        await conn.execute(text("UPDATE purchase_items SET transaction_type = NULL WHERE id = :i"),
                           {"i": p["items"][0]["id"]})
    (asset,) = await _tag_gm(client, h, p, 0, [{"gross_wt": "4", "sale_mc": "10"}])
    a = await _asset(client, h, asset["tag_number"])
    assert (a["transaction_type"], a["purchase_rate"], a["purchase_item_id"]) == (None, "700.00", p["items"][0]["id"])
