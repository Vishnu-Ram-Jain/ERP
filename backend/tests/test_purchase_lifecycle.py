"""Purchase lifecycle: DRAFT -> POSTED (locked) and controlled, audited amendment.

Guards the core integrity rules: line ids are never recreated, tagged inventory
keeps pointing at the same purchase_item_id, Purchased Qty >= Tagged Qty, and
every change to a posted purchase is logged with old/new values and a reason.
"""
import uuid

import pytest

from tests._unique import uniq
from tests.test_purchase_transaction_type import credit_consistent

from tests._required import dealer_required, subcategory_by_category
from tests._idem import tag_headers

pytestmark = pytest.mark.asyncio


def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _refs(client, h):
    types = (await client.get("/api/product-types", headers=h)).json()
    silver = next(t["id"] for t in types if t["name"] == "Silver")
    dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    if len(dealers) < 2:
        for code in ("LCD1", "LCD2"):
            await client.post("/api/dealers", headers=h, json={
                "name": f"Lifecycle {code}", "short_code": code + uniq(4),
                "contact_number": "9000000001", **await dealer_required(client, h)})
        dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    cats = (await client.get("/api/product-categories", headers=h)).json()
    sections = (await client.get("/api/product-sections", headers=h)).json()
    # Every posted line needs a Category, its Subcategory and a Section: categories that
    # have a Subcategory come first, and _line() fills that Subcategory in.
    _SUBCATEGORY.update(await subcategory_by_category(client, h))
    cats.sort(key=lambda c: c["id"] not in _SUBCATEGORY)
    return silver, dealers, cats, sections


# Category id -> one of its Subcategory ids (filled by _refs from the seeded master data).
_SUBCATEGORY: dict[int, int] = {}


def _line(cat, section, pcs=10, gross="100", **kw):
    return {"category_id": cat, "subcategory_id": _SUBCATEGORY.get(cat), "section_id": section,
            "pcs": pcs, "gross_wt": gross,
            "net_wt": "0", "purity": "92.5", "calc_type": "Touch in %", "touch_pct": "92.5",
            "mc_value": "10", "mc_units": "flat", "rate_per_gram": "90", **kw}


async def _payload(client, h, lines=None):
    silver, dealers, cats, sections = await _refs(client, h)
    return {
        "invoice_no": f"INV-LC-{uuid.uuid4().hex[:8]}", "dealer_id": dealers[0]["id"], "product_type_id": silver,
        "received_type": "Direct Purchase", "txn_type": "Metal", "business_model": "Credit",
        "cr_days": 0, "transaction_date": "2026-06-10", "credit_date": "2026-06-10",
        "txn_adjust_type": "Pure Wt With Mc(Value)",
        "items": lines or [_line(cats[0]["id"], sections[0]["id"])],
    }


async def _posted(client, h, payload=None):
    draft = await client.post("/api/purchases", headers=h, json=payload or await _payload(client, h))
    assert draft.status_code == 201, draft.text
    r = await client.post(f"/api/purchases/{draft.json()['id']}/post", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _amend_body(detail, **header):
    """Re-submit a detail as an amendment payload (line ids included)."""
    keep = ["invoice_no", "dealer_id", "product_type_id", "received_type", "txn_type",
            "txn_adjust_type", "business_model", "cr_days", "credit_date", "transaction_date",
            "tax_basis", "tax_type", "tax_detail_id", "tax_detail_sgst_id",
            "round_off", "tcs_collected", "payment_mode", "remark", "tds_applicable_amt",
            "tds_slab_pct"]
    body = {k: detail[k] for k in keep}
    body["items"] = [{
        "id": it["id"], "hsn_id": it["hsn"]["id"] if it["hsn"] else None,
        "category_id": it["category"]["id"] if it["category"] else None,
        "subcategory_id": it["subcategory"]["id"] if it["subcategory"] else None,
        "section_id": it["section"]["id"] if it["section"] else None,
        **{k: it[k] for k in ["pcs", "gross_wt", "net_wt", "purity", "misc_cost", "stone_cost",
                              "calc_type", "wastage", "wst_type", "touch_pct", "mc_value",
                              "mc_units", "piece_rate", "piece_rate_units", "rate_per_gram",
                              "remark"]},
    } for it in detail["items"]]
    body.update(reason="Correction as per dealer bill")
    body.update(header)
    return credit_consistent(body, header)


async def _tag(client, h, detail, line_idx, n, gross="5"):
    it = detail["items"][line_idx]
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": detail["receipt_no"], "purchase_item_id": it["id"],
        "product_type_id": detail["product_type_id"], "category_id": it["category"]["id"],
        "section_id": it["section"]["id"] if it["section"] else None,
        "items": [{"gross_wt": gross, "sale_mc": "10"} for _ in range(n)]})
    assert r.status_code == 201, r.text
    return r.json()


async def _employee_token(client, h, perms):
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp_role = next(r["id"] for r in roles if r["name"] == "Employee")
    uname = "emp" + uuid.uuid4().hex[:8]
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "secret123", "role_id": emp_role, "permission_codes": perms})
    assert r.status_code == 201, r.text
    tok = await client.post("/api/auth/login", data={"username": uname, "password": "secret123"})
    return tok.json()["access_token"]


# ------------------------------------------------------------------ lifecycle
async def test_draft_has_no_receipt_and_edits_keep_line_ids(client, admin_token):
    h = _h(admin_token)
    d = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    assert d["status"] == "draft" and d["receipt_no"] is None
    line_id = d["items"][0]["id"]
    body = _amend_body(d, invoice_no="INV-DRAFT-2")
    body.pop("reason")
    body["items"][0]["pcs"] = 12
    upd = (await client.put(f"/api/purchases/{d['id']}", headers=h, json=body)).json()
    assert upd["items"][0]["id"] == line_id and upd["items"][0]["pcs"] == 12
    assert upd["receipt_no"] is None and upd["status"] == "draft"


async def test_post_requires_complete_purchase(client, admin_token):
    h = _h(admin_token)
    p = await _payload(client, h)
    p["items"][0]["pcs"] = 0
    d = (await client.post("/api/purchases", headers=h, json=p)).json()
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 422 and "Qty" in r.json()["message"]


async def test_existing_cash_and_carry_draft_needs_payments_to_post(client, admin_token):
    """A Cash and Carry draft stored without payments (e.g. saved before the rule) can
    still be opened and re-saved as a draft, but posts only once they are entered."""
    from sqlalchemy import text

    from app.core.database import engine

    h = _h(admin_token)
    d = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET business_model='Cash and Carry', payment_mode='' "
                                "WHERE id=:i"), {"i": d["id"]})
    d = (await client.get(f"/api/purchases/{d['id']}", headers=h)).json()
    assert (d["business_model"], d["payment_mode"]) == ("Cash and Carry", "")
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 422 and f"Payments total 0.00 but Net Payable is {d['pay_amount']}" in r.json()["message"]
    body = _amend_body(d, remark="re-saved")
    body.pop("reason")
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=body)
    assert r.status_code == 200 and r.json()["status"] == "draft", r.text
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 422, r.text
    body["payments"] = [{"mode": "Cheque", "amount": d["pay_amount"], "reference": "CHQ 001245"}]
    assert (await client.put(f"/api/purchases/{d['id']}", headers=h, json=body)).status_code == 200
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["payment_mode"]) == ("posted", "Cheque") and r.json()["receipt_no"]


async def test_posted_is_locked_for_regular_employee(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    emp = _h(await _employee_token(
        client, h, ["purchase:read", "purchase:create", "purchase:update", "purchase:delete"]))
    body = _amend_body(posted, invoice_no="HACK")
    # direct edit of a posted purchase -> locked
    r = await client.put(f"/api/purchases/{posted['id']}", headers=emp, json={k: v for k, v in body.items() if k != "reason"})
    assert r.status_code == 409 and "locked" in r.json()["message"]
    # amendment endpoint -> no permission
    assert (await client.put(f"/api/purchases/{posted['id']}/amend", headers=emp, json=body)).status_code == 403
    # delete -> a posted purchase is never deleted (it is cancelled instead)
    assert (await client.delete(f"/api/purchases/{posted['id']}", headers=emp)).status_code == 409
    # cancel -> needs purchase:cancel
    cancel = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=emp, json={"reason": "Wrong entry"})
    assert cancel.status_code == 403
    # an employee explicitly granted purchase:amend can amend
    amender = _h(await _employee_token(client, h, ["purchase:read", "purchase:amend"]))
    ok = await client.put(f"/api/purchases/{posted['id']}/amend", headers=amender, json=body)
    assert ok.status_code == 200, ok.text


# ------------------------------------------------------------------ in place
async def test_amend_preserves_ids_and_tagged_links(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    line_id = posted["items"][0]["id"]
    res = await _tag(client, h, posted, 0, 3)
    tagged_ids = [c["id"] for c in res["created"]]

    body = _amend_body(posted, tds_applicable_amt="95")
    body["items"][0]["mc_value"] = "12"
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["id"] == posted["id"] and after["items"][0]["id"] == line_id
    assert after["items"][0]["tagged_qty"] == 3 and after["items"][0]["pending_qty"] == 7
    for pid in tagged_ids:
        prod = (await client.get(f"/api/inventory/{pid}", headers=h)).json()
        assert prod["purchase_item_id"] == line_id
    st = (await client.get(f"/api/inventory/receipt/{posted['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 3 and st["pending_qty"] == 7


async def test_cannot_reduce_qty_below_tagged(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    await _tag(client, h, posted, 0, 6)
    body = _amend_body(posted)
    body["items"][0]["pcs"] = 5
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 409 and "Tagged Qty" in r.json()["message"]
    body["items"][0]["pcs"] = 6  # exactly the tagged count is allowed
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["pending_qty"] == 0


async def test_cannot_reduce_gross_below_tagged(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    await _tag(client, h, posted, 0, 2, gross="30")  # 60g tagged
    body = _amend_body(posted)
    body["items"][0]["gross_wt"] = "50"
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 409 and "Gross Wt" in r.json()["message"]


async def test_identity_fields_locked_once_tagged(client, admin_token):
    h = _h(admin_token)
    _, _, cats, sections = await _refs(client, h)
    lines = [_line(cats[0]["id"], sections[0]["id"]), _line(cats[0]["id"], sections[0]["id"])]
    posted = await _posted(client, h, await _payload(client, h, lines))
    await _tag(client, h, posted, 0, 1)
    other_cat = cats[1]["id"] if len(cats) > 1 else cats[0]["id"]
    body = _amend_body(posted)
    body["items"][0]["transaction_type"] = "piece"
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 409 and "Transaction Type" in r.json()["message"]
    # Purity is no longer locked (owner 2026-12-12: a purity correction, see
    # test_purchase_purity_correction.py).
    # the untagged line can still be reclassified
    body = _amend_body(posted)
    body["items"][1]["purity"] = "80"
    body["items"][1]["category_id"] = other_cat
    body["items"][1]["subcategory_id"] = _SUBCATEGORY.get(other_cat)  # must belong to the new Category
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["items"][0]["locked_fields"] == ["category_id", "subcategory_id",
                                                  "transaction_type"]
    assert detail["items"][1]["locked_fields"] == []


async def test_product_type_not_editable_after_posting(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    types = (await client.get("/api/product-types", headers=h)).json()
    other = next(t["id"] for t in types if t["id"] != posted["product_type_id"])
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h,
                         json=_amend_body(posted, product_type_id=other))
    assert r.status_code == 409 and "Product Type" in r.json()["message"]


async def test_transaction_date_must_stay_in_receipt_fy(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)  # 2026-06-10 -> FY 2627
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h,
                         json=_amend_body(posted, transaction_date="2026-03-31"))
    assert r.status_code == 409 and "financial year" in r.json()["message"]
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h,
                         json=_amend_body(posted, transaction_date="2027-03-31"))
    assert r.status_code == 200, r.text


async def test_line_removal_is_soft_and_blocked_when_tagged(client, admin_token):
    h = _h(admin_token)
    _, _, cats, sections = await _refs(client, h)
    lines = [_line(cats[0]["id"], sections[0]["id"]), _line(cats[0]["id"], sections[0]["id"], pcs=4)]
    posted = await _posted(client, h, await _payload(client, h, lines))
    await _tag(client, h, posted, 0, 1)
    body = _amend_body(posted)
    body["items"] = body["items"][1:]  # drop the tagged line
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 409 and "cannot be removed" in r.json()["message"]
    body = _amend_body(posted)
    removed_id = body["items"][1]["id"]
    body["items"] = body["items"][:1]  # drop the untagged line
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()["items"]] == [posted["items"][0]["id"]]
    hist = (await client.get(f"/api/purchases/{posted['id']}/history", headers=h)).json()
    assert any(x["change_type"] == "remove_line" and x["purchase_item_id"] == removed_id for x in hist)


async def test_new_line_appended_with_new_id(client, admin_token):
    h = _h(admin_token)
    _, _, cats, sections = await _refs(client, h)
    posted = await _posted(client, h)
    body = _amend_body(posted)
    body["items"].append(_line(cats[0]["id"], sections[0]["id"], pcs=2, gross="8"))
    r = (await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)).json()
    assert r["items"][0]["id"] == posted["items"][0]["id"]
    assert len(r["items"]) == 2 and r["items"][1]["line_no"] == 2 and r["total_pcs"] == 12


# ------------------------------------------------------------------ audit
async def test_amendment_is_field_audited_with_reason(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    fixed = f"INV-LC-FIXED-{uuid.uuid4().hex[:8]}"
    body = _amend_body(posted, invoice_no=fixed, reason="Dealer re-issued invoice")
    body["items"][0]["pcs"] = 11
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["amendment_count"] == 1
    hist = (await client.get(f"/api/purchases/{posted['id']}/history", headers=h)).json()
    inv = next(x for x in hist if x["field"] == "Invoice No")
    assert inv["old_value"] == posted["invoice_no"] and inv["new_value"] == fixed
    assert inv["reason"] == "Dealer re-issued invoice" and inv["changed_by_name"]
    qty = next(x for x in hist if x["field"] == "Qty (Pcs)")
    assert (qty["old_value"], qty["new_value"], qty["line_no"]) == ("10", "11", 1)
    assert any(x["change_type"] == "recompute" for x in hist)  # totals moved
    assert any(x["change_type"] == "post" for x in hist)


async def test_amend_requires_reason_and_a_change(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    body = _amend_body(posted)
    body.pop("reason")
    assert (await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)).status_code == 422
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=_amend_body(posted))
    assert r.status_code == 422 and "No changes" in r.json()["message"]


# ------------------------------------------------------------------ propagation
async def test_dealer_and_invoice_amendment_reach_tagged_items(client, admin_token):
    h = _h(admin_token)
    _, dealers, _, sections = await _refs(client, h)
    posted = await _posted(client, h)
    res = await _tag(client, h, posted, 0, 1)
    tag = res["created"][0]["tag_number"]
    new_dealer = dealers[1]["id"]
    body = _amend_body(posted, dealer_id=new_dealer, invoice_no="INV-NEW")
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    asset = (await client.get(f"/api/inventory/asset/{tag}", headers=h)).json()
    assert asset["dealer"]["id"] == new_dealer
    assert asset["purchase_order_number"] == "INV-NEW"
    assert asset["purchase_line_no"] == 1 and asset["purchase_id"] == posted["id"]
    # the list row (denormalised copy) is kept in sync too
    rows = (await client.get(f"/api/inventory?search={tag}", headers=h)).json()["items"]
    assert rows[0]["dealer"]["id"] == new_dealer


async def test_section_change_skips_transferred_pieces(client, admin_token):
    h = _h(admin_token)
    _, _, _, sections = await _refs(client, h)
    if len(sections) < 2:
        pytest.skip("needs two sections")
    posted = await _posted(client, h)
    res = await _tag(client, h, posted, 0, 2)
    moved, stays = res["created"][0]["id"], res["created"][1]["id"]
    s0, s1 = sections[0]["id"], sections[1]["id"]
    # simulate a later section transfer of one piece (item-specific data)
    other = next((s["id"] for s in sections if s["id"] not in (s0, s1)), None)
    if other is None:
        pytest.skip("needs three sections")
    await _set_product(moved, section_id=other)
    body = _amend_body(posted)
    body["items"][0]["section_id"] = s1
    assert (await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)).status_code == 200
    assert (await client.get(f"/api/inventory/{stays}", headers=h)).json()["section"]["id"] == s1
    assert (await client.get(f"/api/inventory/{moved}", headers=h)).json()["section"]["id"] == other


# ------------------------------------------------------------------ delete / cancel
async def _set_product(pid, **values):
    """Direct DB write — stands in for future modules (Section Transfer, Sales)."""
    from sqlalchemy import update

    from app.core.database import AsyncSessionLocal
    from app.modules.inventory.models import Product

    async with AsyncSessionLocal() as s:
        await s.execute(update(Product).where(Product.id == pid).values(**values))
        await s.commit()


async def test_posted_purchase_is_never_deleted(client, admin_token):
    h = _h(admin_token)
    tagged = await _posted(client, h)
    await _tag(client, h, tagged, 0, 1)
    clean = await _posted(client, h)
    for p in (tagged, clean):
        r = await client.delete(f"/api/purchases/{p['id']}", headers=h)
        assert r.status_code == 409 and "Cancel" in r.json()["message"]
    draft = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    assert (await client.delete(f"/api/purchases/{draft['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/api/purchases/{draft['id']}", headers=h)).status_code == 404


async def test_cancel_reverses_tagged_inventory(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    res = await _tag(client, h, posted, 0, 2)
    tags = [c["tag_number"] for c in res["created"]]
    line_id = posted["items"][0]["id"]
    too_short = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": "x"})
    assert too_short.status_code == 422
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h,
                          json={"reason": "Dealer took the goods back"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "cancelled" and d["receipt_no"] == posted["receipt_no"]
    assert d["cancel_reason"] == "Dealer took the goods back" and d["cancelled_by_name"]
    assert d["items"][0]["id"] == line_id  # nothing recreated
    for tag in tags:  # kept, same link, out of live stock
        a = (await client.get(f"/api/inventory/asset/{tag}", headers=h)).json()
        assert a["status"] == "reversed" and a["purchase_item_id"] == line_id
        assert (await client.get(f"/api/inventory?search={tag}", headers=h)).json()["items"] == []
    hist = (await client.get(f"/api/purchases/{posted['id']}/history", headers=h)).json()
    assert any(x["change_type"] == "cancel" for x in hist)
    assert {x["field"] for x in hist if x["change_type"] == "reverse"} == {f"Tag {t}" for t in tags}
    # a cancelled purchase is immutable
    body = _amend_body(posted, invoice_no="AFTER")
    assert (await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)).status_code == 409
    again = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": "again please"})
    assert again.status_code == 409
    assert (await client.delete(f"/api/purchases/{posted['id']}", headers=h)).status_code == 409
    st = await client.get(f"/api/inventory/receipt/{posted['receipt_no']}", headers=h)
    assert st.status_code == 422 and "cancelled" in st.json()["message"]
    # reversed pieces can't be voided either
    pid = res["created"][0]["id"]
    assert (await client.delete(f"/api/inventory/{pid}?reason=cleanup test", headers=h)).status_code == 409


async def test_cancel_blocked_when_stock_not_in_hand(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    res = await _tag(client, h, posted, 0, 1)
    await _set_product(res["created"][0]["id"], status="sold")
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h,
                          json={"reason": "Dealer took the goods back"})
    assert r.status_code == 409 and res["created"][0]["tag_number"] in r.json()["message"]
    assert (await client.get(f"/api/purchases/{posted['id']}", headers=h)).json()["status"] == "posted"


async def test_voiding_a_piece_returns_it_to_pending(client, admin_token):
    h = _h(admin_token)
    posted = await _posted(client, h)
    res = await _tag(client, h, posted, 0, 3)
    pid = res["created"][0]["id"]
    r = await client.delete(f"/api/inventory/{pid}?reason=Wrong weight entered", headers=h)
    assert r.status_code == 204
    st = (await client.get(f"/api/inventory/receipt/{posted['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 2 and st["pending_qty"] == 8
