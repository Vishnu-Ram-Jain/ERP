"""Tests for receipt-based inventory tagging."""
import uuid

import pytest

from app.modules.inventory.numbering import is_valid_tag_number
from tests._required import dealer_required, line_classification
from tests._idem import tag_headers

pytestmark = pytest.mark.asyncio


async def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _ensure_dealer(client, h) -> int:
    dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    if dealers:
        return dealers[0]["id"]
    r = await client.post("/api/dealers", headers=h, json={
        "name": "Tag Dealer", "short_code": "TAGDLR", "contact_number": "9000000000",
        **await dealer_required(client, h)})
    return r.json()["id"]


async def _make_purchase(client, h, *, pcs=10, gross="100.000"):
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    dealer = await _ensure_dealer(client, h)
    payload = {
        "invoice_no": f"INV-TAG-{uuid.uuid4().hex[:8]}", "dealer_id": dealer, "product_type_id": silver,
        "received_type": "Direct Purchase", "txn_type": "Metal", "business_model": "Credit",
        "cr_days": 0, "transaction_date": "2026-02-02", "credit_date": "2026-02-02",
        "txn_adjust_type": "Pure Wt With Mc(Value)", "tds_applicable_amt": "0",
        "items": [{
            # Category, its Subcategory and a Section: required to post
            **await line_classification(client, h),
            "pcs": pcs, "gross_wt": gross, "net_wt": "0", "purity": "92.5",
            "calc_type": "Touch in %", "touch_pct": "92.5", "rate_per_gram": "90",
        }],
    }
    draft = (await client.post("/api/purchases", headers=h, json=payload)).json()
    posted = await client.post(f"/api/purchases/{draft['id']}/post", headers=h)
    assert posted.status_code == 200, posted.text
    return posted.json()


async def test_receipt_status_shows_pending(client, admin_token):
    h = await _h(admin_token)
    p = await _make_purchase(client, h, pcs=10)
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["total_qty"] == 10 and st["tagged_qty"] == 0 and st["pending_qty"] == 10
    line = st["lines"][0]
    assert line["pending_qty"] == 10
    assert line["category_id"] is not None


async def test_tag_creates_individual_items(client, admin_token):
    h = await _h(admin_token)
    p = await _make_purchase(client, h, pcs=10)
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    line = st["lines"][0]
    body = {
        "receipt_no": p["receipt_no"], "purchase_item_id": line["purchase_item_id"],
        "product_type_id": st["product_type_id"], "category_id": line["category_id"],
        "subcategory_id": line["subcategory_id"],
        "items": [{"gross_wt": "10.000", "sale_mc": "10"}, {"gross_wt": "9.500", "sale_mc": "10"}, {"gross_wt": "10.200", "sale_mc": "10"}],
    }
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json=body)
    assert r.status_code == 201, r.text
    res = r.json()
    assert len(res["created"]) == 3
    tags = [c["tag_number"] for c in res["created"]]
    assert len(set(tags)) == 3 and all(is_valid_tag_number(t) for t in tags)  # unique, 8-digit + check digit
    assert res["line"]["tagged_qty"] == 3 and res["line"]["pending_qty"] == 7
    # each created product is pcs=1 and carries the receipt
    prod = (await client.get(f"/api/inventory/{res['created'][0]['id']}", headers=h)).json()
    assert prod["pcs"] == 1 and prod["receipt_number"] == p["receipt_no"]


async def test_cannot_over_tag(client, admin_token):
    h = await _h(admin_token)
    p = await _make_purchase(client, h, pcs=5)
    line = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()["lines"][0]
    base = {"receipt_no": p["receipt_no"], "purchase_item_id": line["purchase_item_id"],
            "category_id": line["category_id"], "subcategory_id": line["subcategory_id"]}
    # tag 4 of 5
    r1 = await client.post("/api/inventory/tag", headers=tag_headers(h),
                           json={**base, "items": [{"gross_wt": "1", "sale_mc": "10"} for _ in range(4)]})
    assert r1.status_code == 201
    # try 2 more -> only 1 pending -> 409
    r2 = await client.post("/api/inventory/tag", headers=tag_headers(h),
                           json={**base, "items": [{"gross_wt": "1", "sale_mc": "10"}, {"gross_wt": "1", "sale_mc": "10"}]})
    assert r2.status_code == 409, r2.text
    # exactly 1 more is allowed -> pending 0
    r3 = await client.post("/api/inventory/tag", headers=tag_headers(h),
                           json={**base, "items": [{"gross_wt": "1", "sale_mc": "10"}]})
    assert r3.status_code == 201
    assert r3.json()["line"]["pending_qty"] == 0


async def test_weight_overage_is_rejected(client, admin_token):
    """GM-012: tagging more gross weight than the line has left is refused outright
    (it used to be allowed with a warning); nothing is tagged."""
    h = await _h(admin_token)
    p = await _make_purchase(client, h, pcs=2, gross="10.000")
    line = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()["lines"][0]
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": line["purchase_item_id"],
        "category_id": line["category_id"], "subcategory_id": line["subcategory_id"],
        "items": [{"gross_wt": "20.000", "sale_mc": "10"}, {"gross_wt": "20.000", "sale_mc": "10"}],
    })
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "tag_weight_exceeded"
    assert r.json()["message"] == (
        "Cannot tag 40.000 g. Only 10.000 g is available for tagging against this purchase.")
    after = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()["lines"][0]
    assert (after["tagged_qty"], after["pending_g_wt"]) == (0, "10.000")


async def test_unknown_receipt_404(client, admin_token):
    h = await _h(admin_token)
    assert (await client.get("/api/inventory/receipt/NOPE123", headers=h)).status_code == 404


async def test_asset_lookup_by_tag(client, admin_token):
    h = await _h(admin_token)
    p = await _make_purchase(client, h, pcs=3)
    line = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()["lines"][0]
    res = (await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": line["purchase_item_id"],
        "category_id": line["category_id"], "subcategory_id": line["subcategory_id"],
        "items": [{"gross_wt": "5.0", "sale_mc": "10"}]})).json()
    tag = res["created"][0]["tag_number"]
    asset = await client.get(f"/api/inventory/asset/{tag}", headers=h)
    assert asset.status_code == 200, asset.text
    body = asset.json()
    assert body["tag_number"] == tag
    assert body["receipt_number"] == p["receipt_no"]
    assert body["pcs"] == 1 and body["added_by_name"]
    # unknown tag -> 404
    assert (await client.get("/api/inventory/asset/NOSUCHTAG", headers=h)).status_code == 404
