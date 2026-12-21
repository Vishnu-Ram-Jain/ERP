"""Hardening of receipt tagging and of purchase amendments after tagging.

* Idempotency: one Idempotency-Key per tagging operation; a retry returns the original
  result and creates nothing, the same key with another request is refused, and
  concurrent requests with one key tag once.
* Piece Rate amendment reaches only pieces still in stock; finished records keep
  their historical rate and value.
* Purchased Qty can never be amended below the live (non-voided) tagged pieces, also
  when an amendment and a tagging run at the same time.
* Legacy (NULL Transaction Type) and Non-Tag inventory keep working.
"""
import asyncio
import json

import pytest
from sqlalchemy import text

from app.core.database import engine
from app.modules.inventory import tagging
from app.modules.inventory.numbering import is_valid_tag_number
from app.modules.purchases import lifecycle
from tests._idem import new_key, tag_headers
from tests._nontag import nontag_refs
from tests.test_purchase_transaction_type import (
    _create, _ctx, _h, _post, _resubmit, gm_line, payload, piece_line,
)

pytestmark = pytest.mark.asyncio


def bangles(c, pcs=4):
    return piece_line(c, pcs=pcs, rate="250", tax_id=None)


async def _posted(client, h, c, lines):
    return await _post(client, h, (await _create(client, h, payload(c, lines)))["id"])


def _piece_body(p, qty, line_idx=0):
    return {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][line_idx]["id"], "quantity": qty, "sale_price": "500"}


def _gm_body(p, grams, line_idx=0):
    return {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][line_idx]["id"],
            "items": [{"gross_wt": g, "sale_mc": "10"} for g in grams]}


async def _tag(client, h, body, key=None):
    return await client.post("/api/inventory/tag", headers=tag_headers(h, key), json=body)


async def _line_status(client, h, p, line_idx=0):
    return (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()["lines"][line_idx]


async def _count_assets(client, h, p):
    return (await client.get(f"/api/inventory?search={p['receipt_no']}&page_size=1", headers=h)).json()["total"]


async def _asset(client, h, tag):
    return (await client.get(f"/api/inventory/asset/{tag}", headers=h)).json()


async def _amend(client, h, detail, reason="Correction per dealer bill", **line0):
    body = _resubmit(detail, reason=reason)
    body["items"][0].update(line0)
    return await client.put(f"/api/purchases/{detail['id']}/amend", headers=h, json=body)


# ====================================================================== idempotency
@pytest.mark.parametrize("kind", ["piece", "gm"])
async def test_same_key_twice_returns_the_original_result_and_tags_once(client, admin_token, kind):
    h = _h(admin_token)
    c = await _ctx(client, h)
    if kind == "piece":
        p = await _posted(client, h, c, [bangles(c)])
        body = _piece_body(p, 2)
    else:
        p = await _posted(client, h, c, [gm_line(c, pcs=4)])
        body = _gm_body(p, ["2", "2"])
    key = new_key()
    first = await _tag(client, h, body, key)
    assert first.status_code == 201, first.text
    assert "Idempotent-Replayed" not in first.headers
    again = await _tag(client, h, body, key)
    assert again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true"
    assert again.json() == first.json()               # same tags, same line figures
    assert await _count_assets(client, h, p) == 2
    assert (await _line_status(client, h, p))["pending_qty"] == 2


async def test_retry_after_a_lost_response_never_tags_again(client, admin_token):
    """Contract: the client did not see the response of a committed request and retries
    it with the same key, even after other operations changed the line. It must get
    the original result back, not a new tagging and not an error."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    lost = await _tag(client, h, _piece_body(p, 2), key)      # committed; response "lost"
    assert lost.status_code == 201
    other = await _tag(client, h, _piece_body(p, 2))           # a genuinely new operation
    assert other.status_code == 201
    assert (await _line_status(client, h, p))["pending_qty"] == 0
    retry = await _tag(client, h, _piece_body(p, 2), key)
    assert retry.status_code == 201 and retry.headers.get("Idempotent-Replayed") == "true"
    assert [x["tag_number"] for x in retry.json()["created"]] == [x["tag_number"] for x in lost.json()["created"]]
    assert await _count_assets(client, h, p) == 4


async def test_same_key_with_a_different_request_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    assert (await _tag(client, h, _piece_body(p, 1), key)).status_code == 201
    r = await _tag(client, h, _piece_body(p, 2), key)
    assert r.status_code == 409 and "already used" in r.json()["message"]
    # A distinct code: clients must NOT read it as an ordinary refusal (see tagOperations.ts).
    assert r.json()["code"] == "idempotency_conflict"
    assert r.json()["details"]["resolution"] == "recorded_for_this_line"
    # Same key for another receipt line too.
    q = await _posted(client, h, c, [bangles(c)])
    r = await _tag(client, h, _piece_body(q, 1), key)
    assert r.status_code == 409
    assert await _count_assets(client, h, p) == 1 and await _count_assets(client, h, q) == 0


async def test_same_key_from_another_user_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    assert (await _tag(client, h, _piece_body(p, 1), key)).status_code == 201
    from tests.test_purchase_lifecycle import _employee_token
    other = _h(await _employee_token(client, h, ["inventory:create", "inventory:read"]))
    r = await _tag(client, other, _piece_body(p, 1), key)
    assert r.status_code == 409 and r.json()["code"] == "idempotency_conflict"
    assert await _count_assets(client, h, p) == 1


async def test_missing_or_malformed_key_is_rejected(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    r = await client.post("/api/inventory/tag", headers=h, json=_piece_body(p, 1))
    assert r.status_code == 422 and "Idempotency-Key header is required" in r.json()["message"]
    r = await client.post("/api/inventory/tag", headers={**h, "Idempotency-Key": "short"}, json=_piece_body(p, 1))
    assert r.status_code == 422 and "8-128 characters" in r.json()["message"]
    r = await client.post("/api/inventory/tag", headers={**h, "Idempotency-Key": "bad key with spaces"},
                          json=_piece_body(p, 1))
    assert r.status_code == 422
    assert await _count_assets(client, h, p) == 0


async def test_a_failed_request_does_not_consume_its_key(client, admin_token):
    """A key is stored only with the pieces it created: a refused request can be
    retried with the same key once the cause is gone."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    created = (await _tag(client, h, _piece_body(p, 4))).json()["created"]
    key = new_key()
    refused = await _tag(client, h, _piece_body(p, 1), key)
    assert refused.status_code == 409                          # nothing pending
    await client.delete(f"/api/inventory/{created[0]['id']}?reason=Damaged piece", headers=h)
    ok = await _tag(client, h, _piece_body(p, 1), key)
    assert ok.status_code == 201 and "Idempotent-Replayed" not in ok.headers
    assert await _count_assets(client, h, p) == 4


async def test_same_key_concurrently_tags_once(client, admin_token, monkeypatch):
    """A holds the purchase lock with the key's work in progress; B (same key, same
    request) must wait, then return A's result without tagging."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    orig = tagging.lock_row
    holding, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def gated(session, model, row_id, column="updated_by"):
        await orig(session, model, row_id, column)
        if not calls:
            calls.append("first")
            holding.set()
            await release.wait()
        else:
            calls.append("later")

    monkeypatch.setattr(tagging, "lock_row", gated)
    key = new_key()
    a = asyncio.create_task(_tag(client, h, _piece_body(p, 3), key))
    await asyncio.wait_for(holding.wait(), 10)
    b = asyncio.create_task(_tag(client, h, _piece_body(p, 3), key))
    await asyncio.sleep(0.6)
    assert not b.done(), "the duplicate finished while the first request held the lock"
    release.set()
    ra, rb = await asyncio.wait_for(asyncio.gather(a, b), 20)
    assert (ra.status_code, rb.status_code) == (201, 201), (ra.text, rb.text)
    assert rb.headers.get("Idempotent-Replayed") == "true"
    assert rb.json() == ra.json()
    assert await _count_assets(client, h, p) == 3


async def test_unique_key_index_is_the_final_guard(client, admin_token, monkeypatch):
    """If a duplicate ever missed both key checks (e.g. a race on another engine), the
    unique index rejects its insert, everything it did is rolled back and it replays."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    first = await _tag(client, h, _piece_body(p, 2), key)
    assert first.status_code == 201
    real = tagging._replay
    misses = {"n": 0}

    async def blind(session, k, req_hash, actor, req):
        if misses["n"] < 2:          # the pre-check and the under-lock check miss it
            misses["n"] += 1
            return None
        return await real(session, k, req_hash, actor, req)

    monkeypatch.setattr(tagging, "_replay", blind)
    dup = await _tag(client, h, _piece_body(p, 2), key)
    assert dup.status_code == 201 and dup.headers.get("Idempotent-Replayed") == "true"
    assert dup.json() == first.json()
    assert await _count_assets(client, h, p) == 2
    assert (await _line_status(client, h, p))["pending_qty"] == 2


# ====================================================================== Piece Rate amendment
async def _rate_audits(product_ids):
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT entity_id, before, after FROM audit_logs WHERE entity_type = 'product' "
            "AND action = 'purchase_rate_amend'"))).all()
    out = {}
    for eid, before, after in rows:
        if eid in product_ids:
            out[eid] = (before if isinstance(before, dict) else json.loads(before),
                        after if isinstance(after, dict) else json.loads(after))
    return out


async def test_rate_amendment_reaches_every_unsold_piece_of_the_line(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    created = (await _tag(client, h, _piece_body(p, 3))).json()["created"]
    r = await _amend(client, h, p, piece_rate="275")
    assert r.status_code == 200, r.text
    for x in created:
        a = await _asset(client, h, x["tag_number"])
        assert (a["pcs_rate"], a["total_amount"], a["status"]) == ("275.00", "275.00", "in_stock")
    audits = await _rate_audits({x["id"] for x in created})
    assert set(audits) == {x["id"] for x in created}
    assert all(b["pcs_rate"] == "250.00" and a["pcs_rate"] == "275.00" for b, a in audits.values())
    # The last pending piece is tagged at the corrected rate.
    last = (await _tag(client, h, _piece_body(p, 1))).json()["created"][0]
    assert last["pcs_rate"] == "275.00"


async def test_rate_amendment_never_rewrites_a_sold_piece(client, admin_token):
    """The ERP has no sales module yet, so a sale is simulated by moving one piece to a
    non-stock status directly. Re-rating is an allow-list (in stock only), so that
    piece keeps its historical rate and value, and gets no rate-change audit entry."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    created = (await _tag(client, h, _piece_body(p, 3))).json()["created"]
    sold = created[0]
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE products SET status = 'sold' WHERE id = :i"), {"i": sold["id"]})
        before_row = (await conn.execute(text(
            "SELECT pcs_rate, total_amount, updated_at, updated_by FROM products WHERE id = :i"),
            {"i": sold["id"]})).one()

    r = await _amend(client, h, p, piece_rate="300")
    assert r.status_code == 200, r.text
    async with engine.connect() as conn:
        after_row = (await conn.execute(text(
            "SELECT pcs_rate, total_amount, updated_at, updated_by, status FROM products WHERE id = :i"),
            {"i": sold["id"]})).one()
    assert tuple(after_row[:4]) == tuple(before_row) and after_row[4] == "sold"
    for x in created[1:]:
        assert (await _asset(client, h, x["tag_number"]))["pcs_rate"] == "300.00"
    audits = await _rate_audits({x["id"] for x in created})
    assert sold["id"] not in audits and set(audits) == {x["id"] for x in created[1:]}
    # The purchase itself is amended as authorised (its own history records the change).
    assert r.json()["items"][0]["sub_total"] == "1200.00"
    hist = (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json()
    assert any(e["field"] == "Piece Rate" and e["new_value"] == "300" for e in hist)


async def test_rate_amendment_leaves_voided_pieces_as_they_were(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    created = (await _tag(client, h, _piece_body(p, 2))).json()["created"]
    assert (await client.delete(f"/api/inventory/{created[0]['id']}?reason=Wrong piece",
                                headers=h)).status_code == 204
    assert (await _amend(client, h, p, piece_rate="260")).status_code == 200
    voided = (await _asset(client, h, created[0]["tag_number"]))
    assert (voided["status"], voided["pcs_rate"]) == ("voided", "250.00")
    assert (await _asset(client, h, created[1]["tag_number"]))["pcs_rate"] == "260.00"


async def test_gm_line_rate_amendments_do_not_touch_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2)])
    created = (await _tag(client, h, _gm_body(p, ["4"]))).json()["created"]
    before = await _asset(client, h, created[0]["tag_number"])
    assert (await _amend(client, h, p, rate_per_gram="120")).status_code == 200
    after = await _asset(client, h, created[0]["tag_number"])
    for f in ("pcs_rate", "total_amount", "gross_wt", "net_wt", "pure_wt", "transaction_type"):
        assert after[f] == before[f], f


# ====================================================================== Purchased Qty amendment
async def test_qty_cannot_drop_below_live_tagged_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    created = (await _tag(client, h, _piece_body(p, 3))).json()["created"]
    r = await _amend(client, h, p, pcs=2)
    assert r.status_code == 409 and "Purchased Qty 2 would be less than the 3 piece(s)" in r.json()["message"]
    now = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (now["items"][0]["pcs"], now["total_with_tax"]) == (4, "1000.00")

    ok = await _amend(client, h, p, pcs=3)                       # down to exactly the tagged pieces
    assert ok.status_code == 200, ok.text
    assert (ok.json()["items"][0]["pending_qty"], ok.json()["total_with_tax"]) == (0, "750.00")

    # A voided piece no longer counts: 2 live pieces -> Qty 2 is allowed.
    assert (await client.delete(f"/api/inventory/{created[0]['id']}?reason=Broken in transit",
                                headers=h)).status_code == 204
    two = await _amend(client, h, ok.json(), pcs=2)
    assert two.status_code == 200, two.text
    assert (two.json()["items"][0]["tagged_qty"], two.json()["items"][0]["pending_qty"]) == (2, 0)
    assert (await _tag(client, h, _piece_body(p, 1))).status_code == 409
    one = await _amend(client, h, two.json(), pcs=1)
    assert one.status_code == 409


async def test_qty_amendment_waits_for_a_running_tagging(client, admin_token, monkeypatch):
    """Tagging (3 pieces) holds the purchase lock; an amendment to Qty 2 must wait and
    then be judged against the 3 pieces it created."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    orig = tagging.lock_row
    holding, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def gated(session, model, row_id, column="updated_by"):
        await orig(session, model, row_id, column)
        if not calls:
            calls.append("tag")
            holding.set()
            await release.wait()

    monkeypatch.setattr(tagging, "lock_row", gated)
    t = asyncio.create_task(_tag(client, h, _piece_body(p, 3)))
    await asyncio.wait_for(holding.wait(), 10)
    a = asyncio.create_task(_amend(client, h, p, pcs=2))
    await asyncio.sleep(0.6)
    assert not a.done(), "the amendment ran while tagging held the purchase lock"
    release.set()
    rt, ra = await asyncio.wait_for(asyncio.gather(t, a), 20)
    assert rt.status_code == 201
    assert ra.status_code == 409 and "would be less than the 3 piece(s)" in ra.json()["message"]
    assert (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()["items"][0]["pcs"] == 4


async def test_tagging_waits_for_a_running_qty_amendment(client, admin_token, monkeypatch):
    """The amendment (Qty 4 -> 2) holds the purchase lock; tagging 3 must wait and then
    see only 2 pending."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    orig = lifecycle.lock_row
    holding, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def gated(session, model, row_id, column="updated_by"):
        await orig(session, model, row_id, column)
        if not calls:
            calls.append("amend")
            holding.set()
            await release.wait()

    monkeypatch.setattr(lifecycle, "lock_row", gated)
    a = asyncio.create_task(_amend(client, h, p, pcs=2))
    await asyncio.wait_for(holding.wait(), 10)
    t = asyncio.create_task(_tag(client, h, _piece_body(p, 3)))
    await asyncio.sleep(0.6)
    assert not t.done(), "tagging ran while the amendment held the purchase lock"
    release.set()
    ra, rt = await asyncio.wait_for(asyncio.gather(a, t), 20)
    assert ra.status_code == 200, ra.text
    assert rt.status_code == 409 and "Only 2 piece(s) pending" in rt.json()["message"]
    assert await _count_assets(client, h, p) == 0


# ====================================================================== legacy & Non-Tag
async def test_non_tag_entry_assets_keep_working_with_no_transaction_type(client, admin_token):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Non-tag ring", "gross_wt": "5", "pcs": 1})
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["transaction_type"] is None and float(a["gross_wt"]) == 5 and float(a["net_wt"]) == 5
    listed = (await client.get(f"/api/inventory?search={a['tag_number']}", headers=h)).json()["items"]
    assert [x["transaction_type"] for x in listed] == [None]
    assert (await _asset(client, h, a["tag_number"]))["transaction_type"] is None
    # Editable since ERP-DEV-033 (with a reason); the Tag Number never changes.
    e = await client.put(f"/api/inventory/{a['id']}", headers=h, json={"name": "x", "reason": "Name typo"})
    assert e.status_code == 200, e.text
    assert (e.json()["name"], e.json()["tag_number"]) == ("x", a["tag_number"])
    assert (await client.delete(f"/api/inventory/{a['id']}?reason=Entered twice", headers=h)).status_code == 204
    assert (await _asset(client, h, a["tag_number"]))["status"] == "voided"


async def test_legacy_line_is_tagged_by_weight_and_keeps_an_empty_type(client, admin_token):
    """A legacy line (NULL Transaction Type, pre-dates the field) is tagged with the
    original weight workflow; its pieces keep NULL and are never treated as Piece."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=3)])
    line_id = p["items"][0]["id"]
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchase_items SET transaction_type = NULL WHERE id = :i"), {"i": line_id})
    rl = await _line_status(client, h, p)
    assert rl["transaction_type"] is None
    by_qty = await _tag(client, h, _piece_body(p, 1))
    assert by_qty.status_code == 422 and "priced by weight" in by_qty.json()["message"]
    t = await _tag(client, h, _gm_body(p, ["3"]))
    assert t.status_code == 201, t.text
    a = await _asset(client, h, t.json()["created"][0]["tag_number"])
    assert a["transaction_type"] is None and a["gross_wt"] == "3.000" and a["purity"] is not None
    assert is_valid_tag_number(a["tag_number"])
    legacy = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    r = await _amend(client, h, legacy, remark="unrelated")
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["transaction_type"] is None
    assert (await _asset(client, h, a["tag_number"]))["gross_wt"] == "3.000"


# ====================================================================== error codes the client relies on
async def test_tagging_refusals_use_the_application_error_envelope(client, admin_token):
    """The frontend clears an unconfirmed operation only for these explicit refusals
    (status + application code), which the service raises before committing anything."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c, pcs=2)])
    over = await _tag(client, h, _piece_body(p, 3))
    assert (over.status_code, over.json()["code"]) == (409, "conflict")
    bad = await _tag(client, h, _gm_body(p, ["5"]))                    # weights on a Piece line
    assert (bad.status_code, bad.json()["code"]) == (422, "validation_error")
    missing = await client.post("/api/inventory/tag", headers=tag_headers(h),
                                json={"receipt_no": "NO-SUCH-RECEIPT", "purchase_item_id": 1, "quantity": 1, "sale_price": "500"})
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    for r in (over, bad, missing):
        assert isinstance(r.json()["message"], str) and r.json()["message"]
    assert await _count_assets(client, h, p) == 0


# ====================================================================== idempotency conflicts: safe resolution
async def _db_state(p):
    """Everything a tagging could change, read straight from the database."""
    async with engine.connect() as conn:
        q = lambda sql, **kw: conn.execute(text(sql), kw)
        return {
            "assets": (await q("SELECT COUNT(*) FROM products WHERE receipt_number = :r", r=p["receipt_no"])).scalar_one(),
            "keys": (await q("SELECT COUNT(*) FROM inventory_tag_requests")).scalar_one(),
            "tag_audits": (await q("SELECT COUNT(*) FROM audit_logs WHERE action = 'tag'")).scalar_one(),
            "purchase_row": tuple((await q("SELECT updated_at, updated_by FROM purchases WHERE id = :i", i=p["id"])).one()),
        }


async def test_conflict_on_the_same_line_returns_the_recorded_outcome_and_changes_nothing(client, admin_token):
    """Same user, same line, same key, different request (e.g. the request's canonical
    form changed between attempts): the key's record IS this operation's outcome."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    first = await _tag(client, h, _piece_body(p, 2), key)
    assert first.status_code == 201
    before = await _db_state(p)
    r = await _tag(client, h, _piece_body(p, 1), key)
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "idempotency_conflict"
    d = body["details"]
    assert (d["tagging_performed"], d["resolution"]) == (False, "recorded_for_this_line")
    assert d["recorded"] == first.json() and d["recorded_at"]
    assert await _db_state(p) == before                       # no mutation of any kind
    st = await _line_status(client, h, p)
    assert (st["tagged_qty"], st["pending_qty"]) == (2, 2)


async def test_conflict_with_another_users_key_reveals_nothing_and_changes_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    assert (await _tag(client, h, _piece_body(p, 2), key)).status_code == 201
    from tests.test_purchase_lifecycle import _employee_token
    other = _h(await _employee_token(client, h, ["inventory:create", "inventory:read"]))
    before = await _db_state(p)
    r = await _tag(client, other, _piece_body(p, 2), key)        # identical body, other user
    assert r.status_code == 409 and r.json()["code"] == "idempotency_conflict"
    d = r.json()["details"]
    assert d == {"tagging_performed": False, "resolution": "not_this_operation"}
    assert await _db_state(p) == before


async def test_conflict_with_a_key_used_on_another_line(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    q = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    assert (await _tag(client, h, _piece_body(p, 1), key)).status_code == 201
    before_q = await _db_state(q)
    r = await _tag(client, h, _piece_body(q, 1), key)
    assert r.status_code == 409
    assert r.json()["details"] == {"tagging_performed": False, "resolution": "not_this_operation"}
    assert await _db_state(q) == before_q
    assert (await _line_status(client, h, q))["tagged_qty"] == 0


async def test_conflict_found_under_the_lock_is_rolled_back(client, admin_token, monkeypatch):
    """A conflict detected only after the purchase lock was taken (the pre-check missed
    it) undoes the lock's row update and leaves the purchase free for the next request."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    key = new_key()
    assert (await _tag(client, h, _piece_body(p, 2), key)).status_code == 201
    real = tagging._replay
    calls = {"n": 0}

    async def miss_precheck(session, k, req_hash, actor, req):
        calls["n"] += 1
        if calls["n"] == 1:
            return None                                          # pre-check misses it
        return await real(session, k, req_hash, actor, req)     # under the lock: conflict

    monkeypatch.setattr(tagging, "_replay", miss_precheck)
    before = await _db_state(p)
    r = await _tag(client, h, _piece_body(p, 1), key)
    assert r.status_code == 409 and r.json()["details"]["resolution"] == "recorded_for_this_line"
    assert calls["n"] == 2
    assert await _db_state(p) == before                       # lock's row update undone too
    monkeypatch.setattr(tagging, "_replay", real)
    nxt = await _tag(client, h, _piece_body(p, 1))             # purchase is not left locked
    assert nxt.status_code == 201


# ====================================================================== M4: permission revoked after a lost response
async def _employee(client, h, perms):
    """A new employee user with these permission codes: (user id, auth headers)."""
    import uuid as _uuid
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp_role = next(r["id"] for r in roles if r["name"] == "Employee")
    uname = "emp" + _uuid.uuid4().hex[:8]
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "secret123", "role_id": emp_role, "permission_codes": perms})
    assert r.status_code == 201, r.text
    tok = await client.post("/api/auth/login", data={"username": uname, "password": "secret123"})
    return r.json()["id"], _h(tok.json()["access_token"])


async def _set_perms(client, h, user_id, perms):
    r = await client.put(f"/api/rbac/users/{user_id}", headers=h, json={"permission_codes": perms})
    assert r.status_code == 200, r.text


async def test_lost_response_then_permission_revoked_keeps_the_outcome_recoverable(client, admin_token):
    """Committed -> answer lost -> inventory:create revoked -> retry gets 403. The 403
    happens before the key is looked at, so it carries no 'idempotency_checked' marker
    and discloses nothing; the owner can recover the outcome with inventory:read, and the
    retry replays once permission is restored."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    emp_id, eh = await _employee(client, h, ["inventory:create", "inventory:read"])
    key = new_key()
    original = await _tag(client, eh, _piece_body(p, 2), key)    # committed; answer "lost"
    assert original.status_code == 201
    await _set_perms(client, h, emp_id, ["inventory:read"])       # create revoked
    before = await _db_state(p)

    retry = await _tag(client, eh, _piece_body(p, 2), key)
    assert retry.status_code == 403
    body = retry.json()
    assert "idempotency_checked" not in (body.get("details") or {})
    assert "created" not in body and "AGAR" not in retry.text and original.json()["created"][0]["tag_number"] not in retry.text
    assert await _db_state(p) == before

    st = await client.get(f"/api/inventory/tag-requests/{key}", headers=eh)   # owner, read only
    assert st.status_code == 200, st.text
    assert (st.json()["status"], st.json()["purchase_item_id"], st.json()["receipt_no"]) == \
        ("recorded", p["items"][0]["id"], p["receipt_no"])
    assert st.json()["result"] == original.json()

    other_id, oh = await _employee(client, h, ["inventory:read"])
    for who in (h, oh):                                            # admin and another employee
        r = await client.get(f"/api/inventory/tag-requests/{key}", headers=who)
        assert r.status_code == 404 and r.json()["details"] == {"recorded": False}
        assert "created" not in r.text

    await _set_perms(client, h, emp_id, [])                       # no read either
    assert (await client.get(f"/api/inventory/tag-requests/{key}", headers=eh)).status_code == 403

    await _set_perms(client, h, emp_id, ["inventory:create", "inventory:read"])   # restored
    again = await _tag(client, eh, _piece_body(p, 2), key)
    assert again.status_code == 201 and again.headers.get("Idempotent-Replayed") == "true"
    assert again.json() == original.json()
    assert await _count_assets(client, h, p) == 2


async def test_status_of_a_key_with_nothing_recorded(client, admin_token):
    h = _h(admin_token)
    r = await client.get(f"/api/inventory/tag-requests/{new_key()}", headers=h)
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert r.json()["details"] == {"recorded": False}
    assert (await client.get("/api/inventory/tag-requests/bad key", headers=h)).status_code == 422


async def test_only_refusals_after_the_key_check_carry_the_marker(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c, pcs=2)])
    over = await _tag(client, h, _piece_body(p, 3))                         # after the key check
    weights = await _tag(client, h, _gm_body(p, ["5"]))
    for r, code in ((over, "conflict"), (weights, "validation_error")):
        assert r.json()["code"] == code and r.json()["details"].get("idempotency_checked") is True
    missing = await client.post("/api/inventory/tag", headers=tag_headers(h), json={   # before it
        "receipt_no": "NO-SUCH-RECEIPT", "purchase_item_id": 1, "quantity": 1, "sale_price": "500"})
    assert missing.status_code == 404 and "idempotency_checked" not in missing.json()["details"]
    no_key = await client.post("/api/inventory/tag", headers=h, json=_piece_body(p, 1))
    assert no_key.status_code == 422 and "idempotency_checked" not in no_key.json()["details"]
    _, ro = await _employee(client, h, ["inventory:read"])
    forbidden = await _tag(client, ro, _piece_body(p, 1))
    assert forbidden.status_code == 403 and "idempotency_checked" not in (forbidden.json().get("details") or {})
