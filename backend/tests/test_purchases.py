"""Tests for the Dealer Purchase module."""
import re
import uuid

import pytest

from tests._required import dealer_required, line_classification

pytestmark = pytest.mark.asyncio


async def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _ensure_dealer(client, h) -> int:
    dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    if dealers:
        return dealers[0]["id"]
    created = await client.post("/api/dealers", headers=h, json={
        "name": "Test Dealer", "short_code": "TSTDLR", "contact_number": "9999999999",
        **await dealer_required(client, h),
    })
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def _refs(client, h):
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    dealer = await _ensure_dealer(client, h)
    taxes = (await client.get("/api/taxes", headers=h)).json()
    igst3 = next(t["id"] for t in taxes if t["label"] == "IGST - 3 (Purchase)")
    return silver, dealer, igst3, await line_classification(client, h)


async def _payload(client, h):
    silver, dealer, igst3, classification = await _refs(client, h)
    return {
        "invoice_no": f"INV-900-{uuid.uuid4().hex[:8]}", "dealer_id": dealer, "product_type_id": silver,
        "received_type": "Direct Purchase", "txn_type": "Metal",
        "txn_adjust_type": "Pure Wt With Mc(Value)", "business_model": "Credit",
        "cr_days": 30, "transaction_date": "2026-02-02", "credit_date": "2026-03-04",
        "tax_basis": "Whole Purchase", "tax_type": "IGST", "tax_detail_id": igst3,
        "tds_applicable_amt": "0",
        "items": [{
            **classification, "pcs": 1,
            "gross_wt": "10", "net_wt": "0", "purity": "92.5",
            "calc_type": "Touch in %", "touch_pct": "92.5",
            "mc_value": "50", "mc_units": "flat", "rate_per_gram": "100",
        }],
    }


async def _create_posted(client, h, payload=None):
    draft = await client.post("/api/purchases", headers=h, json=payload or await _payload(client, h))
    assert draft.status_code == 201, draft.text
    posted = await client.post(f"/api/purchases/{draft.json()['id']}/post", headers=h)
    assert posted.status_code == 200, posted.text
    return posted.json()


async def test_create_purchase_computes(client, admin_token):
    h = await _h(admin_token)
    resp = await client.post("/api/purchases", headers=h, json=await _payload(client, h))
    assert resp.status_code == 201, resp.text
    assert resp.json()["status"] == "draft" and resp.json()["receipt_no"] is None
    b = (await client.post(f"/api/purchases/{resp.json()['id']}/post", headers=h)).json()
    assert b["status"] == "posted" and re.fullmatch(r"Y\d{4}[A-Z]{3}\d{4,}", b["receipt_no"])
    it = b["items"][0]
    assert it["net_wt"] == "10.000"        # blank net falls back to gross
    assert it["pure_wt"] == "9.250"        # 10 * 92.5% (touch)
    assert it["mc_amt"] == "50.00"         # flat
    assert it["sub_total"] == "975.00"     # 9.25*100 + 50
    assert it["tax_val"] == "0.00"         # no line tax: tax is purchase-level
    assert it["total_with_tax"] == "975.00"
    # header (settlement rules, Pure Wt With Mc(Value), IGST 3% on the whole purchase)
    assert (b["metal_value"], b["other_charges"], b["gross_value"]) == ("925.00", "50.00", "975.00")
    assert b["bill_value"] == "0.00"       # Bill Value is historical only
    assert b["tax_base"] == "975.00"
    assert b["tax_amount"] == "29.25"      # 975 * 3%, once
    assert b["total_cost_value"] == "50.00"            # MC settles in money
    assert b["total_with_tax"] == "79.25"              # 50 + 29.25
    assert b["pay_amount"] == "79.25"
    assert (b["pure_wt"], b["settle_pure_wt"]) == ("9.250", "9.250")
    assert b["cr_dr"]["curr_txn_value"] == "79.25"


async def test_receipt_no_is_the_reference(client, admin_token):
    h = await _h(admin_token)
    b = await _create_posted(client, h)
    assert re.fullmatch(r"Y2526[A-Z]{3}\d{4,}", b["receipt_no"])    # ERP-DEV-006 format (FY 2025-26)
    # No Lot linkage remains on the purchase.
    assert "lot_id" not in b and "lot_no" not in b
    # Receipt No is immutable across (authorised) amendments.
    payload = await _payload(client, h)
    payload["items"][0]["id"] = b["items"][0]["id"]
    # ERP-DEV-078: a unique number (an invoice number is unique per dealer, and the dealer is shared).
    payload.update(invoice_no=f"INV-CHANGED-{uuid.uuid4().hex[:8]}", reason="Invoice number typo")
    upd = await client.put(f"/api/purchases/{b['id']}/amend", headers=h, json=payload)
    assert upd.status_code == 200, upd.text
    assert upd.json()["receipt_no"] == b["receipt_no"]


async def test_purchase_list_and_summary(client, admin_token):
    h = await _h(admin_token)
    await _create_posted(client, h)
    listing = (await client.get("/api/purchases", headers=h)).json()
    cancelled = (await client.get("/api/purchases?f_status=cancelled", headers=h)).json()["total"]
    # cancelled purchases are listed but excluded from the totals
    assert listing["summary"]["count"] == listing["total"] - cancelled
    row = listing["items"][0]
    assert "category_display" in row and "lot_no" not in row
    assert row["dealer"]["short_code"]


async def test_dealer_balance_endpoint(client, admin_token):
    h = await _h(admin_token)
    dealer = await _ensure_dealer(client, h)
    bal = (await client.get(f"/api/purchases/dealer/{dealer}/balance", headers=h)).json()
    assert "credit_value" in bal and "debit_metal" in bal


async def test_update_and_delete_purchase(client, admin_token):
    h = await _h(admin_token)
    created = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    pid = created["id"]
    payload = await _payload(client, h)
    payload["items"][0]["id"] = created["items"][0]["id"]
    payload["invoice_no"] = "INV-901"
    upd = await client.put(f"/api/purchases/{pid}", headers=h, json=payload)
    assert upd.status_code == 200, upd.text
    assert upd.json()["invoice_no"] == "INV-901"
    assert upd.json()["items"][0]["id"] == created["items"][0]["id"]  # updated in place
    dele = await client.delete(f"/api/purchases/{pid}", headers=h)
    assert dele.status_code == 204
    assert (await client.get(f"/api/purchases/{pid}", headers=h)).status_code == 404


async def test_direct_api_post_of_cash_and_carry_needs_payments(client, admin_token):
    """The payment rule is enforced by the server, not only by the form: a Cash and Carry
    draft saved through the API without payments (a blank Payment Mode here) cannot be posted."""
    h = await _h(admin_token)
    payload = await _payload(client, h)
    payload.update(business_model="Cash and Carry", payment_mode="   ")
    draft = await client.post("/api/purchases", headers=h, json=payload)
    assert draft.status_code == 201, draft.text
    pid, net = draft.json()["id"], draft.json()["pay_amount"]
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "validation_error"
    assert f"Payments total 0.00 but Net Payable is {net}" in r.json()["message"]
    d = (await client.get(f"/api/purchases/{pid}", headers=h)).json()
    assert (d["status"], d["receipt_no"]) == ("draft", None)
    # With a payment of the full Net Payable the same draft posts.
    payload.update(payments=[{"mode": "Bank Transfer", "amount": net}])
    payload["items"][0]["id"] = draft.json()["items"][0]["id"]
    assert (await client.put(f"/api/purchases/{pid}", headers=h, json=payload)).status_code == 200
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["payment_mode"]) == ("posted", "Bank Transfer")
    assert r.json()["receipt_no"]
