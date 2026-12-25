"""Imported records and the protection of imported tax documents (GST Phase 1A). No import exists yet: the tests mark
documents made here as imported."""
import asyncio

import pytest
from sqlalchemy import select

from app.core.exceptions import ConflictError, ValidationError
from tests._unique import uniq
from tests.test_gst_masters import _audit, _get
from tests.test_purchase_returns import _amend as amend_return
from tests.test_purchase_returns import _cancel as cancel_return
from tests.test_purchase_returns import _one, _purchase, _setup, untagged
from tests.test_purchase_transaction_type import _ctx, _h, _resubmit
from tests.test_sales import _db, bill, cancel, customer, saved, weight_pieces
from tests.test_sales_edit import edit, preview

pytestmark = pytest.mark.asyncio


async def _import(entity_type, entity_id, **kw):
    from app.modules.gst.imports import register
    ref = kw.pop("source_ref", uniq(10))
    return await _db(lambda s: register(s, source_system="zinger", entity_type=entity_type, entity_id=entity_id, source_ref=ref,
                                        batch=kw.pop("batch", "test-1"), **kw))


async def _classify(client, h, row, status, reason="Checked with the accountant"):
    r = await client.put(f"/api/gst/imports/{row.id}", headers=h, json={"gst_status": status, "reason": reason})
    assert r.status_code == 200, r.text
    return r.json()


async def test_a_bill_is_protected_until_it_is_classified_as_reportable(client, admin_token):
    h = _h(admin_token)
    s = await saved(client, h, bill(await customer(client, h), await weight_pieces(client, h, await _ctx(client, h))))
    row = await _import("sale", s["id"], source_doc_no="ZB/1")
    for status, text in ((None, "not yet decided"), ("reported_elsewhere", "already reported there")):
        if status:
            await _classify(client, h, row, status)
        p = await preview(client, h, s)
        assert p["can_edit"] is False and text in p["blocked"][0]
        cp = await _get(client, h, f"sales/{s['id']}/cancel-preview")
        assert cp["can_cancel"] is False and any(text in b for b in cp["blocked"])
        for r in (await edit(client, h, s, remark="changed"), await cancel(client, h, s["id"], items_returned=True)):
            assert r.status_code == 409 and text in r.json()["message"], r.text
        assert (await _get(client, h, f"sales/{s['id']}"))["status"] == s["status"]
    # Money received later is not a change of the bill.
    r = await client.post(f"/api/sales/{s['id']}/collect", headers={**h, "Idempotency-Key": f"pay-{uniq(12)}"},
                          json={"payments": [{"mode": "Cash", "amount": "100"}]})
    assert r.status_code in (200, 201), r.text
    await _classify(client, h, row, "reportable")
    log = await _audit("import_record", row.id, "update")
    assert (log.before["gst_status"], log.after["gst_status"], log.after["note"]) == (
        "reported_elsewhere", "reportable", "Checked with the accountant")
    assert (await edit(client, h, s, remark="changed")).status_code in (200, 201)


async def test_a_purchase_and_a_return_are_protected(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer["id"] if isinstance(dealer, dict) else dealer)
    ret = await _one(client, h, dealer["id"] if isinstance(dealer, dict) else dealer, [untagged(p["items"][0]["id"], 1, "2")])
    row = await _import("purchase_return", ret["id"])
    for r in (await amend_return(client, h, ret, status=409, remark="x"), await cancel_return(client, h, ret, status=409)):
        assert "not yet decided" in r["message"]
    await _classify(client, h, row, "reportable")
    await cancel_return(client, h, ret)

    row = await _import("purchase", p["id"], source_doc_no="ZP/9")
    p = await _get(client, h, f"purchases/{p['id']}")
    assert "as ZP/9" in p["import_blocked"]
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=_resubmit(p, remark="x", reason="Correction"))
    assert r.status_code == 409 and "not yet decided" in r.json()["message"]
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Correction"})
    assert r.status_code == 409 and "not yet decided" in r.json()["message"]
    # Goods may still go back to the dealer: a new document, not a change of the old one.
    await _one(client, h, dealer["id"] if isinstance(dealer, dict) else dealer, [untagged(p["items"][0]["id"], 1, "2")])
    assert any(x["id"] == row.id for x in (await _get(client, h, "gst/missing"))["imports"]["items"])


async def test_nothing_is_imported_twice(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    a, b = [await saved(client, h, bill(cust, [x])) for x in await weight_pieces(client, h, c, 2)]
    ref, no = uniq(10), f"ZB/{uniq(6)}"
    first = await _import("sale", a["id"], source_ref=ref, source_doc_no=no, gst_status="reported_elsewhere", note="Return of 03-2026")
    for eid, kw, text in ((b["id"], {"source_ref": ref}, "already imported in batch test-1"), (a["id"], {}, "already has an origin")):
        with pytest.raises(ConflictError, match=text):
            await _import("sale", eid, batch="test-2", **kw)
    # The same number under two ids: both wait for a decision, whatever they were given.
    second = await _import("sale", b["id"], source_doc_no=no, gst_status="reportable")
    assert second.gst_status == "review" and no in second.note
    from app.modules.gst.models import ImportRecord
    assert (await _db(lambda s: s.get(ImportRecord, first.id))).gst_status == "review"
    assert (await _audit("import_record", first.id, "update")).before["note"] == "Return of 03-2026"
    # A master record has no GST status and is never blocked; a missing or unknown record is refused.
    assert (await _import("customer", cust)).gst_status == "not_applicable"
    for kind, eid, kw in (("sale", 10**9, {}), ("gift", 1, {}), ("customer", cust, {"gst_status": "review"}),
                          ("sale", b["id"], {"gst_status": "reported_elsewhere"})):
        with pytest.raises(ValidationError):
            await _import(kind, eid, **kw)


async def test_the_status_needs_a_reason_and_the_gst_permission(client, admin_token):
    from tests.test_inventory_edit import _user
    h = _h(admin_token)
    s = await saved(client, h, bill(await customer(client, h), await weight_pieces(client, h, await _ctx(client, h))))
    row = await _import("sale", s["id"])
    url = f"/api/gst/imports/{row.id}"
    assert (await client.put(url, headers=h, json={"gst_status": "reportable", "reason": " "})).status_code == 422
    assert (await client.put(url, headers=h, json={"gst_status": "review", "reason": "No change"})).status_code == 422
    clerk = await _user(client, h, ["sale:read", "sale:edit"])
    assert (await client.put(url, headers=clerk, json={"gst_status": "reportable", "reason": "Reason"})).status_code == 403
    assert (await client.get("/api/gst/imports", headers=clerk)).status_code == 403


async def test_classifying_and_editing_at_once_never_edits_a_reported_bill(client, admin_token):
    """Both take the bill's lock: the edit either came first (before the bill was marked reported) or is refused."""
    h = _h(admin_token)
    s = await saved(client, h, bill(await customer(client, h), await weight_pieces(client, h, await _ctx(client, h))))
    row = await _import("sale", s["id"], gst_status="reportable")
    mark, changed = await asyncio.gather(
        client.put(f"/api/gst/imports/{row.id}", headers=h, json={"gst_status": "reported_elsewhere", "reason": "Already filed"}),
        edit(client, h, s, remark="changed"))
    assert mark.status_code == 200 and changed.status_code in (200, 201, 409), changed.text
    now = await _get(client, h, f"sales/{s['id']}")
    assert now["remark"] == ("" if changed.status_code == 409 else "changed")
    assert (await edit(client, h, s, remark="again")).status_code == 409
