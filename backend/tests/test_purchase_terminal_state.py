"""CANCELLED is a terminal purchase state (audit findings R1 / R2, 13-11-2026).

R1: PUT /purchases/{id} (draft edit) accepted a CANCELLED purchase and rewrote its
    header and lines with no change-log entry.
R2: POST /purchases/{id}/post re-posted a CANCELLED purchase and issued it a NEW
    Receipt No, while its tagged pieces stayed "reversed" under the old one.

Every rejected operation must leave the purchase, its lines, its tagged pieces, its
change history, the audit log and the Receipt No sequence exactly as they were.
"""
import pytest
from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.core.exceptions import ConflictError
from app.modules.purchases import lifecycle, service
from app.modules.purchases.models import STATUS_CANCELLED, STATUS_DRAFT, STATUS_POSTED
from app.modules.purchases.schemas import PurchaseUpdate
from tests.test_purchase_lifecycle import _amend_body, _h, _line, _payload, _posted, _refs, _tag

pytestmark = pytest.mark.asyncio


# ------------------------------------------------------------------ helpers
async def _snapshot(purchase_id: int) -> dict:
    """Every stored fact a rejected operation could disturb (read straight from the DB)."""
    async with AsyncSessionLocal() as s:
        async def rows(sql, **p):
            return [dict(r) for r in (await s.execute(text(sql), p)).mappings()]

        purchase = (await rows("SELECT * FROM purchases WHERE id = :i", i=purchase_id))[0]
        items = await rows("SELECT * FROM purchase_items WHERE purchase_id = :i ORDER BY id", i=purchase_id)
        ids = ",".join(str(it["id"]) for it in items) or "0"
        return {
            "purchase": purchase,
            "items": items,
            "products": await rows(f"SELECT * FROM products WHERE purchase_item_id IN ({ids}) ORDER BY id"),
            "change_log": await rows("SELECT * FROM purchase_change_logs WHERE purchase_id = :i ORDER BY id",
                                     i=purchase_id),
            "audit": await rows("SELECT * FROM audit_logs WHERE entity_type = 'purchase' AND entity_id = :i "
                                "ORDER BY id", i=purchase_id),
            "receipts": [r["receipt_no"] for r in await rows(
                "SELECT receipt_no FROM purchases WHERE receipt_no IS NOT NULL ORDER BY receipt_no")],
            "product_count": (await rows("SELECT COUNT(*) AS n FROM products"))[0]["n"],
        }


async def _cancelled_with_history(client, h) -> dict:
    """A posted purchase with 2 lines, 3 tagged pieces (one voided before cancelling),
    then cancelled -> 2 reversed + 1 voided piece."""
    _, _, cats, sections = await _refs(client, h)
    payload = await _payload(client, h, lines=[
        _line(cats[0]["id"], sections[0]["id"], pcs=10, gross="100"),
        _line(cats[0]["id"], sections[0]["id"], pcs=4, gross="40"),
    ])
    posted = await _posted(client, h, payload)
    tagged = (await _tag(client, h, posted, 0, 3))["created"]
    r = await client.delete(f"/api/inventory/{tagged[0]['id']}?reason=Wrong weight entered", headers=h)
    assert r.status_code == 204
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h,
                          json={"reason": "Goods returned to dealer"})
    assert r.status_code == 200 and r.json()["status"] == STATUS_CANCELLED, r.text
    detail = (await client.get(f"/api/purchases/{posted['id']}", headers=h)).json()
    return {"detail": detail, "voided": tagged[0], "reversed": tagged[1:]}


def _edit_body(detail) -> dict:
    """A draft-edit payload that tries to change everything: header, a line, a removal, a new line."""
    body = _amend_body(detail)
    body.pop("reason")
    body["invoice_no"] = "REWRITTEN-AFTER-CANCEL"
    body["remark"] = "should never be stored"
    body["items"][0]["pcs"] = 99
    body["items"][0]["gross_wt"] = "999"
    removed = body["items"].pop(1)  # drop the second line
    new_line = {k: v for k, v in removed.items() if k != "id"}
    body["items"].append(new_line)  # and add a brand-new one
    return body


# ------------------------------------------------------------------ R1: no edits
async def test_r1_editing_a_cancelled_purchase_is_rejected_and_changes_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _cancelled_with_history(client, h)
    pid = c["detail"]["id"]
    before = await _snapshot(pid)

    r = await client.put(f"/api/purchases/{pid}", headers=h, json=_edit_body(c["detail"]))
    assert r.status_code == 409, r.text
    assert "cancelled" in r.json()["message"].lower()

    after = await _snapshot(pid)
    assert after["purchase"] == before["purchase"]          # header incl. updated_at / status / receipt
    assert after["items"] == before["items"]                # no line changed, added or removed
    assert after["products"] == before["products"]          # pieces untouched
    assert after["change_log"] == before["change_log"]      # no history row for a rejected edit
    assert after["audit"] == before["audit"]
    assert after == before


async def test_r1_service_layer_refuses_cancelled_edits_too(client, admin_token):
    """The rule lives in the service layer, not just the HTTP route."""
    h = _h(admin_token)
    c = await _cancelled_with_history(client, h)
    pid = c["detail"]["id"]
    before = await _snapshot(pid)
    async with AsyncSessionLocal() as s:
        with pytest.raises(ConflictError, match="cancelled"):
            await service.update_draft(s, pid, PurchaseUpdate(**_edit_body(c["detail"])), actor_user_id=1)
        await s.rollback()
    assert await _snapshot(pid) == before


# ------------------------------------------------------------------ R2: no re-posting
async def test_r2_posting_a_cancelled_purchase_is_rejected_and_issues_no_receipt(client, admin_token):
    h = _h(admin_token)
    c = await _cancelled_with_history(client, h)
    pid, receipt = c["detail"]["id"], c["detail"]["receipt_no"]
    before = await _snapshot(pid)

    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 409, r.text
    assert "cancelled" in r.json()["message"].lower()

    after = await _snapshot(pid)
    assert after == before
    assert after["purchase"]["status"] == STATUS_CANCELLED
    assert after["purchase"]["receipt_no"] == receipt        # same Receipt No
    assert after["receipts"] == before["receipts"]           # no new Receipt No anywhere

    # The rejected attempt consumed nothing: the next real posting continues the sequence.
    nxt = await _posted(client, h)
    prefix = receipt[:-4]
    expected = max(int(x[-4:]) for x in before["receipts"] if x.startswith(prefix)) + 1
    assert nxt["receipt_no"] == f"{prefix}{expected:04d}"


async def test_r2_no_inventory_recreated_or_reactivated(client, admin_token):
    h = _h(admin_token)
    c = await _cancelled_with_history(client, h)
    pid, receipt = c["detail"]["id"], c["detail"]["receipt_no"]
    await client.post(f"/api/purchases/{pid}/post", headers=h)          # rejected
    await client.put(f"/api/purchases/{pid}", headers=h, json=_edit_body(c["detail"]))  # rejected

    # Reversed pieces stay reversed, the voided one stays voided, same tags & links.
    for piece in c["reversed"]:
        a = (await client.get(f"/api/inventory/asset/{piece['tag_number']}", headers=h)).json()
        assert (a["status"], a["receipt_number"], a["purchase_item_id"]) == (
            "reversed", receipt, c["detail"]["items"][0]["id"])
    v = (await client.get(f"/api/inventory/asset/{c['voided']['tag_number']}", headers=h)).json()
    assert v["status"] == "voided"
    # Nothing came back into live stock, and the receipt still can't be tagged.
    live = (await client.get(f"/api/inventory?search={receipt}", headers=h)).json()["items"]
    assert live == []
    r = await client.get(f"/api/inventory/receipt/{receipt}", headers=h)
    assert r.status_code == 422 and "cancelled" in r.json()["message"]


async def test_r2_lifecycle_post_itself_never_reassigns_a_receipt(client, admin_token):
    """Defence in depth: even if a future caller skipped the service guard,
    lifecycle.post refuses anything that is not a receipt-less draft."""
    h = _h(admin_token)
    c = await _cancelled_with_history(client, h)
    pid = c["detail"]["id"]
    posted = await _posted(client, h)  # a POSTED one too (set up before the snapshot)
    before = await _snapshot(pid)
    async with AsyncSessionLocal() as s:
        p = await lifecycle.load(s, pid)
        with pytest.raises(ConflictError):
            await lifecycle.post(s, p, actor=1, receipt_no="M2627RMO9999")
        assert (p.status, p.receipt_no) == (STATUS_CANCELLED, c["detail"]["receipt_no"])
        await s.rollback()
    async with AsyncSessionLocal() as s:
        p = await lifecycle.load(s, posted["id"])
        with pytest.raises(ConflictError):
            await lifecycle.post(s, p, actor=1, receipt_no="M2627RMO9998")
        await s.rollback()
    assert await _snapshot(pid) == before


# ------------------------------------------------------------------ terminal state
async def test_cancelled_is_terminal_for_every_operation(client, admin_token):
    h = _h(admin_token)
    c = await _cancelled_with_history(client, h)
    pid = c["detail"]["id"]
    before = await _snapshot(pid)
    attempts = {
        "edit": await client.put(f"/api/purchases/{pid}", headers=h, json=_edit_body(c["detail"])),
        "post": await client.post(f"/api/purchases/{pid}/post", headers=h),
        "amend": await client.put(f"/api/purchases/{pid}/amend", headers=h,
                                  json=_amend_body(c["detail"], invoice_no="AMEND-AFTER-CANCEL")),
        "cancel": await client.post(f"/api/purchases/{pid}/cancel", headers=h, json={"reason": "Cancel again"}),
        "delete": await client.delete(f"/api/purchases/{pid}", headers=h),
        "image": await client.post(f"/api/purchases/{pid}/image", headers=h, data={"reason": "New bill image"},
                                   files={"file": ("b.png", _png(), "image/png")}),
    }
    assert {k: v.status_code for k, v in attempts.items()} == {k: 409 for k in attempts}, \
        {k: v.text for k, v in attempts.items()}
    assert await _snapshot(pid) == before


def _png() -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (4, 4)).save(out, format="PNG")
    return out.getvalue()


async def test_transition_matrix(client, admin_token):
    """DRAFT -> POSTED -> CANCELLED; each operation only from its allowed state."""
    h = _h(admin_token)
    draft = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    posted = await _posted(client, h)
    c = (await _cancelled_with_history(client, h))["detail"]
    detail = {"draft": draft, "posted": (await client.get(f"/api/purchases/{posted['id']}", headers=h)).json(),
              "cancelled": c}
    expected = {  # status -> {operation: allowed?}
        "draft": {"amend": False, "cancel": False},
        "posted": {"edit": False, "post": False, "delete": False},
        "cancelled": {"edit": False, "post": False, "amend": False, "cancel": False, "delete": False},
    }
    for status, ops in expected.items():
        d = detail[status]
        for op in ops:
            if op == "edit":
                body = _amend_body(d)
                body.pop("reason")
                r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=body)
            elif op == "post":
                r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
            elif op == "amend":
                r = await client.put(f"/api/purchases/{d['id']}/amend", headers=h,
                                     json=_amend_body(d, invoice_no="X-AMEND"))
            elif op == "cancel":
                r = await client.post(f"/api/purchases/{d['id']}/cancel", headers=h, json={"reason": "Try cancel"})
            else:
                r = await client.delete(f"/api/purchases/{d['id']}", headers=h)
            assert r.status_code == 409, (status, op, r.text)

    # the transition table itself: CANCELLED allows nothing; unknown states are refused
    assert all(STATUS_CANCELLED not in allowed for allowed in lifecycle.ALLOWED_FROM.values())
    assert lifecycle.ALLOWED_FROM["post"] == {STATUS_DRAFT}
    assert lifecycle.ALLOWED_FROM["edit"] == {STATUS_DRAFT}
    assert lifecycle.ALLOWED_FROM["amend"] == {STATUS_POSTED}
    assert lifecycle.ALLOWED_FROM["cancel"] == {STATUS_POSTED}

    class _Weird:
        id, status, receipt_no = 0, "archived", None
    with pytest.raises(ConflictError):
        lifecycle.ensure_can(_Weird(), "edit")


# ------------------------------------------------------------------ valid paths still work
async def test_valid_lifecycle_still_works_end_to_end(client, admin_token):
    h = _h(admin_token)
    _, dealers, cats, sections = await _refs(client, h)

    # draft edit keeps line ids
    d = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    body = _amend_body(d)
    body.pop("reason")
    body["invoice_no"] = "EDITED-DRAFT"
    body["items"][0]["pcs"] = 12
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    edited = r.json()
    assert (edited["status"], edited["invoice_no"], edited["items"][0]["pcs"]) == ("draft", "EDITED-DRAFT", 12)
    assert edited["items"][0]["id"] == d["items"][0]["id"]

    # draft posting issues a receipt
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 200, r.text
    posted = r.json()
    assert posted["status"] == STATUS_POSTED and posted["receipt_no"]

    # amendment of a posted purchase (with a tagged piece) still works and is logged
    pieces = (await _tag(client, h, posted, 0, 2))["created"]
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h,
                         json=_amend_body(posted, invoice_no="AMENDED-INV", dealer_id=dealers[1]["id"]))
    assert r.status_code == 200, r.text
    amended = r.json()
    assert amended["receipt_no"] == posted["receipt_no"] and amended["invoice_no"] == "AMENDED-INV"
    a = (await client.get(f"/api/inventory/asset/{pieces[0]['tag_number']}", headers=h)).json()
    assert a["purchase_order_number"] == "AMENDED-INV"
    hist = (await client.get(f"/api/purchases/{posted['id']}/history", headers=h)).json()
    assert any(e["field"] == "Invoice No" for e in hist)

    # cancellation still reverses in-stock pieces and keeps the receipt
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": "Dealer took it back"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == STATUS_CANCELLED and r.json()["receipt_no"] == posted["receipt_no"]
    for p in pieces:
        a = (await client.get(f"/api/inventory/asset/{p['tag_number']}", headers=h)).json()
        assert a["status"] == "reversed"

    # a draft can still be deleted
    d2 = (await client.post("/api/purchases", headers=h, json=await _payload(client, h))).json()
    assert (await client.delete(f"/api/purchases/{d2['id']}", headers=h)).status_code == 204
