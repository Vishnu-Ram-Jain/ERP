"""R6: an amendment can never leave a POSTED purchase in a state posting would refuse.

Audit finding (13-11-2026): PUT /purchases/{id}/amend skipped the posting validation, so
a posted purchase could be amended to 0 pieces, 0 g or 0 % purity. The amended purchase (lines reconciled, figures recomputed) is now checked
against the same rules as posting (lifecycle.posted_state_problems) before any change
history, audit entry or inventory update is written. A rejected amendment changes
nothing: purchase, lines, tagged pieces, history, audit log and Receipt Nos are compared
row-for-row before and after.
"""
import uuid
from decimal import Decimal

import pytest

from tests._hsn import code_id
from tests._unique import uniq
from tests.test_purchase_lifecycle import _amend_body, _h, _line, _payload, _posted, _refs, _tag
from tests.test_purchase_terminal_state import _snapshot

pytestmark = pytest.mark.asyncio


# ------------------------------------------------------------------ helpers
async def _two_line_posted(client, h, tag_first=0):
    """Posted purchase: line 1 (10 pcs / 100 g) and line 2 (4 pcs / 40 g);
    ``tag_first`` pieces tagged from line 1."""
    _, _, cats, sections = await _refs(client, h)
    payload = await _payload(client, h, lines=[
        _line(cats[0]["id"], sections[0]["id"], pcs=10, gross="100"),
        _line(cats[0]["id"], sections[0]["id"], pcs=4, gross="40"),
    ])
    posted = await _posted(client, h, payload)
    created = (await _tag(client, h, posted, 0, tag_first))["created"] if tag_first else []
    return posted, created


async def _amend(client, h, pid, body):
    return await client.put(f"/api/purchases/{pid}/amend", headers=h, json=body)


async def _assert_rejected(client, h, posted, body, *, status=422, needle=""):
    """The amendment is refused and every stored fact is exactly as before."""
    before = await _snapshot(posted["id"])
    r = await _amend(client, h, posted["id"], body)
    assert r.status_code == status, r.text
    if needle:
        assert needle in r.text, r.text
    assert await _snapshot(posted["id"]) == before
    return r


# ------------------------------------------------------------------ 1. pieces
async def test_zero_piece_amendment_is_rejected(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    body["items"][1]["pcs"] = 0
    await _assert_rejected(client, h, posted, body, needle="Line 2: Qty (Pcs) must be greater than 0")


async def test_new_line_with_zero_pieces_is_rejected(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    body["items"].append({**{k: v for k, v in body["items"][1].items() if k != "id"}, "pcs": 0})
    await _assert_rejected(client, h, posted, body, needle="Line 3: Qty (Pcs) must be greater than 0")


# ------------------------------------------------------------------ 2. weights
@pytest.mark.parametrize("gross,net,status,needle", [
    ("0", "0", 422, "Gross Wt must be greater than 0"),
    ("40", "41", 422, "Net Wt cannot be more than Gross Wt"),
    ("-1", "0", 422, "greater_than_equal"),   # refused by the request schema
    ("40", "-5", 422, "greater_than_equal"),
])
async def test_zero_negative_or_inconsistent_weight_is_rejected(client, admin_token, gross, net, status, needle):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    body["items"][1].update(gross_wt=gross, net_wt=net)
    await _assert_rejected(client, h, posted, body, status=status, needle=needle)


# ------------------------------------------------------------------ 3. purity
@pytest.mark.parametrize("purity,needle", [
    ("0", "Line 2: Purity % is required"),
    ("100.5", "less_than_equal"),  # refused by the request schema
    ("-1", "greater_than_equal"),
])
async def test_invalid_purity_is_rejected(client, admin_token, purity, needle):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    body["items"][1]["purity"] = purity
    await _assert_rejected(client, h, posted, body, needle=needle)


# ------------------------------------------------------------------ 4. HSN: always the code of the category
async def test_hsn_of_another_product_type_is_rejected(client, admin_token):
    """It is not taken: the line has the code of its category, whatever was sent (owner 2026-12-27). A posted line keeps its code; Change code corrects it."""
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    body["items"][0]["hsn_id"] = await code_id(client, h, "7114")
    body["remark"] = "Another remark"
    r = await _amend(client, h, posted["id"], body)
    assert r.status_code == 200, r.text
    cats = {c["id"]: c["hsn_code"] for c in (await client.get("/api/product-categories", headers=h)).json()}
    assert [i["hsn"]["label"] for i in r.json()["items"]] == [cats[i["category"]["id"]] for i in posted["items"]] != ["7114"] * 2


async def test_hsn_of_the_same_product_type_is_accepted(client, admin_token):
    """By moving the line to another category, whose code it takes."""
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    cat = (await client.post("/api/product-categories", headers=h, json={
        "name": f"Frames {uniq(5)}", "product_type_id": posted["product_type_id"], "hsn_id": await code_id(client, h, "7114")})).json()["id"]
    sub = (await client.post("/api/product-subcategories", headers=h, json={
        "name": f"Frame {uniq(5)}", "category_id": cat, "product_type_id": posted["product_type_id"]})).json()["id"]
    body = _amend_body(posted)
    body["items"][0].update(category_id=cat, subcategory_id=sub)
    r = await _amend(client, h, posted["id"], body)
    assert r.status_code == 200, r.text
    assert [i["hsn"]["label"] for i in sorted(r.json()["items"], key=lambda i: i["id"])] == ["7114", posted["items"][1]["hsn"]["label"]]


# ------------------------------------------------------------------ mandatory header fields
@pytest.mark.parametrize("field,value,needle", [
    ("invoice_no", "  ", "Purchase Invoice No is required"),
    ("dealer_id", None, "Dealer is required"),
    ("credit_date", None, "Credit Date is required"),
])
async def test_mandatory_fields_cannot_be_cleared(client, admin_token, field, value, needle):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    await _assert_rejected(client, h, posted, _amend_body(posted, **{field: value}), needle=needle)


# ------------------------------------------------------------------ Cash and Carry: payments
def _pm_refused(net, paid="0.00"):
    return f"Cannot amend this purchase: Payments total {paid} but Net Payable is {net}"


async def _cash_and_carry_posted(client, h):
    """A posted Cash and Carry purchase paid in full in Cash."""
    payload = await _payload(client, h)
    payload.update(business_model="Cash and Carry")
    d = (await client.post("/api/purchases", headers=h, json=payload)).json()
    body = _amend_body(d, payments=[{"mode": "Cash", "amount": d["pay_amount"]}])
    body.pop("reason")
    assert (await client.put(f"/api/purchases/{d['id']}", headers=h, json=body)).status_code == 200
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _ledger(pid):
    from tests.test_dealer_ledger import _entries
    return await _entries(pid)


async def test_amendment_to_cash_and_carry_needs_payments(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)                 # Credit, no Payment Mode
    assert posted["payment_mode"] == ""
    entries = await _ledger(posted["id"])
    r = await _assert_rejected(client, h, posted, _amend_body(posted, business_model="Cash and Carry",
                                                              payment_mode="Cash"),
                               needle=_pm_refused(posted["pay_amount"]))
    assert r.json()["code"] == "validation_error"
    assert await _ledger(posted["id"]) == entries                 # no reversal written


@pytest.mark.parametrize("change", ["removed", "short", "over"])
async def test_payments_of_a_cash_and_carry_purchase_must_still_match(client, admin_token, change):
    h = _h(admin_token)
    posted = await _cash_and_carry_posted(client, h)
    net = Decimal(posted["pay_amount"])
    amount = {"removed": None, "short": net - 1, "over": net + 1}[change]
    payments = [] if amount is None else [{"mode": "Cash", "amount": str(amount)}]
    await _assert_rejected(client, h, posted, _amend_body(posted, payments=payments),
                           needle=_pm_refused(posted["pay_amount"], "0.00" if amount is None else f"{amount:.2f}"))


async def test_amendment_to_cash_and_carry_with_payments_is_accepted(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    r = await _amend(client, h, posted["id"], _amend_body(
        posted, business_model="Cash and Carry", payment_mode="Cash",      # a sent Payment Mode is ignored
        payments=[{"mode": "UPI", "amount": posted["pay_amount"]}]))
    assert r.status_code == 200, r.text
    assert (r.json()["business_model"], r.json()["payment_mode"]) == ("Cash and Carry", "UPI")


async def test_category_cannot_be_cleared_on_an_untagged_line(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    body["items"][1]["category_id"] = None
    body["items"][1]["subcategory_id"] = None
    await _assert_rejected(client, h, posted, body, needle="Line 2: Category is required")


# ------------------------------------------------------------------ 5. financial configuration
@pytest.mark.parametrize("where,field,value,needle", [
    # MC charges with a metal-only settlement (Bill Value By is no longer a purchase input)
    ("header", "txn_adjust_type", "Pure Wt", "Pure Wt settles metal only, but this purchase has non-metal values"),
    ("line", "calc_type", "Magic", "Line 2: Calc Type 'Magic' is not supported"),
    ("line", "wst_type", "kg", "Line 2: Wst Type 'kg' is not supported"),
    ("line", "mc_units", "per piece", "Line 2: MC Units 'per piece' is not supported"),
    ("line", "piece_rate_units", "", "Line 2: PR Units '' is not supported"),
])
async def test_unsupported_calculation_values_are_rejected(client, admin_token, where, field, value, needle):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted)
    if where == "header":
        body[field] = value
    else:
        body["items"][1][field] = value
    await _assert_rejected(client, h, posted, body, needle=needle)


async def test_amendment_that_makes_the_payable_negative_is_rejected(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted, tds_applicable_amt="1000000", tds_slab_pct="100")
    await _assert_rejected(client, h, posted, body, needle="is more than the available monetary settlement")


async def test_all_problems_are_reported_together(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    body = _amend_body(posted, invoice_no="")
    body["items"][0]["purity"] = "0"
    body["items"][1].update(pcs=0, gross_wt="0")
    r = await _assert_rejected(client, h, posted, body)
    msg = r.json()["message"]
    assert msg.startswith("Cannot amend this purchase:")
    for part in ("Purchase Invoice No is required", "Line 1: Purity % is required",
                 "Line 2: Qty (Pcs) must be greater than 0", "Line 2: Gross Wt must be greater than 0"):
        assert part in msg


# ------------------------------------------------------------------ 6/7. tagged purchase, nothing partial
async def test_invalid_amendment_of_a_tagged_purchase_changes_nothing(client, admin_token):
    """A valid header change bundled with an invalid line must not be half-applied:
    the tagged pieces keep the old invoice, no history row, no audit row."""
    h = _h(admin_token)
    posted, created = await _two_line_posted(client, h, tag_first=3)
    body = _amend_body(posted, invoice_no="SHOULD-NOT-STICK")
    body["items"][0]["pcs"] = 12                    # valid on its own
    body["items"][1].update(pcs=0, gross_wt="0")    # invalid
    await _assert_rejected(client, h, posted, body, needle="Line 2: Qty (Pcs) must be greater than 0")
    for c in created:
        a = (await client.get(f"/api/inventory/asset/{c['tag_number']}", headers=h)).json()
        assert a["status"] == "in_stock" and a["purchase_order_number"] == posted["invoice_no"]
    d = (await client.get(f"/api/purchases/{posted['id']}", headers=h)).json()
    assert d["amendment_count"] == 0 and d["items"][0]["pending_qty"] == 7


async def test_tagged_line_rules_still_apply_first(client, admin_token):
    """The existing tagged-line locks (R1/R2-era) are unchanged: 409, nothing applied."""
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h, tag_first=3)
    body = _amend_body(posted)
    body["items"][0]["pcs"] = 2  # below the 3 tagged
    await _assert_rejected(client, h, posted, body, status=409, needle="Purchased Qty must be >= Tagged Qty")


# ------------------------------------------------------------------ 8. valid, untagged
async def test_valid_amendment_without_tagged_pieces(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    line_ids = [it["id"] for it in posted["items"]]
    body = _amend_body(posted)
    body["items"][1].update(pcs=5, gross_wt="50", net_wt="48", purity="91.6")
    r = await _amend(client, h, posted["id"], body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [it["id"] for it in d["items"]] == line_ids          # updated in place
    l2 = d["items"][1]
    assert (l2["pcs"], l2["gross_wt"], l2["net_wt"], l2["purity"]) == (5, "50.000", "48.000", "91.600")
    assert d["total_pcs"] == 15 and d["gross_wt"] == "150.000" and d["net_wt"] == "148.000"
    assert d["receipt_no"] == posted["receipt_no"] and d["status"] == "posted"
    assert d["gross_value"] != posted["gross_value"]             # recomputed
    assert d["settle_pure_wt"] != posted["settle_pure_wt"]


# ------------------------------------------------------------------ 9. valid, tagged (incl. voided piece)
async def test_valid_amendment_with_tagged_pieces(client, admin_token):
    h = _h(admin_token)
    posted, created = await _two_line_posted(client, h, tag_first=3)
    voided = created[0]
    r = await client.delete(f"/api/inventory/{voided['id']}?reason=Wrong weight entered", headers=h)
    assert r.status_code == 204
    before = await _snapshot(posted["id"])
    body = _amend_body(posted, invoice_no="INV-AMENDED")
    body["items"][0]["pcs"] = 12
    body["items"].append({**{k: v for k, v in body["items"][1].items() if k != "id"},
                          "pcs": 2, "gross_wt": "20", "net_wt": "0"})
    r = await _amend(client, h, posted["id"], body)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [it["id"] for it in d["items"][:2]] == [it["id"] for it in posted["items"]]
    assert d["items"][2]["line_no"] == 3 and d["items"][2]["id"] not in {it["id"] for it in posted["items"]}
    assert (d["items"][0]["tagged_qty"], d["items"][0]["pending_qty"]) == (2, 10)  # voided piece not counted

    after = await _snapshot(posted["id"])
    old = {p["id"]: p for p in before["products"]}
    new = {p["id"]: p for p in after["products"]}
    assert set(new) == set(old)                                  # no piece created or removed
    for pid, p in new.items():
        assert p["purchase_item_id"] == old[pid]["purchase_item_id"] and p["tag_number"] == old[pid]["tag_number"]
        if pid == voided["id"]:                                  # voided piece untouched
            assert p == old[pid]
        else:
            assert p["status"] == "in_stock" and p["purchase_order_number"] == "INV-AMENDED"


# ------------------------------------------------------------------ 10. history
async def test_history_records_only_accepted_amendments(client, admin_token):
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h)
    bad = _amend_body(posted, invoice_no="BAD")
    bad["items"][1]["pcs"] = 0
    assert (await _amend(client, h, posted["id"], bad)).status_code == 422

    fixed = f"INV-FIXED-{uuid.uuid4().hex[:8]}"
    good = _amend_body(posted, invoice_no=fixed, reason="Dealer re-issued invoice")
    r = await _amend(client, h, posted["id"], good)
    assert r.status_code == 200 and r.json()["amendment_count"] == 1, r.text
    hist = (await client.get(f"/api/purchases/{posted['id']}/history", headers=h)).json()
    amend_rows = [x for x in hist if x["amendment_no"] > 0]
    assert {x["amendment_no"] for x in amend_rows} == {1}        # the rejected attempt used no number
    inv = next(x for x in amend_rows if x["field"] == "Invoice No")
    assert (inv["old_value"], inv["new_value"], inv["reason"]) == (posted["invoice_no"], fixed, "Dealer re-issued invoice")
    assert not any("BAD" in (x["new_value"] or "") for x in hist)


# ------------------------------------------------------------------ 11. cancellation interplay
async def test_cancelled_purchase_refuses_amendment_before_validation(client, admin_token):
    """Lifecycle first: a cancelled purchase answers 409 'cancelled' whether or not the
    amendment would be valid — R1/R2 protection is not weakened."""
    h = _h(admin_token)
    posted, _ = await _two_line_posted(client, h, tag_first=1)
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200, r.text
    detail = (await client.get(f"/api/purchases/{posted['id']}", headers=h)).json()
    invalid = _amend_body(detail)
    invalid["items"][1]["pcs"] = 0
    for body in (invalid, _amend_body(detail, invoice_no="VALID-BUT-CANCELLED")):
        r = await _assert_rejected(client, h, detail, body, status=409)
        assert "cancelled" in r.json()["message"].lower()


async def test_rejected_amendment_does_not_block_cancellation(client, admin_token):
    h = _h(admin_token)
    posted, created = await _two_line_posted(client, h, tag_first=2)
    bad = _amend_body(posted)
    bad["items"][1]["purity"] = "0"
    assert (await _amend(client, h, posted["id"], bad)).status_code == 422
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text
    for c in created:
        a = (await client.get(f"/api/inventory/asset/{c['tag_number']}", headers=h)).json()
        assert a["status"] == "reversed"


# ------------------------------------------------------------------ 12. posting uses the same rules
async def test_posting_and_amendment_share_the_same_rules(client, admin_token):
    """Drafts may be incomplete; posting refuses what an amendment refuses."""
    h = _h(admin_token)
    payload = await _payload(client, h)
    payload["txn_adjust_type"] = "Pure Wt"                        # but the lines carry MC
    payload["items"][0]["pcs"] = 0
    draft = await client.post("/api/purchases", headers=h, json=payload)
    assert draft.status_code == 201, draft.text                  # a draft can be saved incomplete
    r = await client.post(f"/api/purchases/{draft.json()['id']}/post", headers=h)
    assert r.status_code == 422, r.text
    msg = r.json()["message"]
    assert msg.startswith("Cannot post this purchase:")
    assert "Line 1: Qty (Pcs) must be greater than 0" in msg and "Pure Wt settles metal only" in msg
    d = (await client.get(f"/api/purchases/{draft.json()['id']}", headers=h)).json()
    assert d["status"] == "draft" and d["receipt_no"] is None
