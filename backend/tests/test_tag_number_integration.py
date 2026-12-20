"""Tag Printing P1: receipt tagging, Non-Tag Entry and lookups with the 8-digit Tag Numbers.

Both creation paths take their numbers from inventory/numbering.py (purchase lock, then counter
lock); a client can never choose a number; a failed or refused creation consumes no number; a
replay issues none. Historical Tag Numbers keep working everywhere: the exact match comes first
and the Luhn check is only used to explain a miss.

The test database is shared by the whole session, so every test reads the counter first and
asserts relative to it; anything a test moves out of the normal range is put back.
"""
import asyncio
import uuid

import pytest
from sqlalchemy import func, select, update

from app.core.database import AsyncSessionLocal
from app.core.exceptions import ValidationError
from app.modules.inventory import costing, numbering
from app.modules.inventory import service as inventory_service
from app.modules.inventory.models import TAG_SERIAL_FIRST, TAG_SERIAL_LAST, Product, TagNumberCounter
from app.modules.inventory.numbering import tag_number_for
from tests._idem import new_key
from tests._nontag import nontag_refs
from tests.test_purchase_transaction_type import _ctx, _h, gm_line, piece_line
from tests.test_sales import _set, bill, customer, saved, weight_pieces
from tests.test_tag_numbering import _counter, _expected
from tests.test_tagging_phase3 import _body, _posted, _tag

pytestmark = pytest.mark.asyncio

PIECE = {"gross_wt": "5", "sale_mc": "10"}


# ------------------------------------------------------------------ helpers
async def _set_counter(value: int) -> None:
    async with AsyncSessionLocal() as s:
        await s.execute(update(TagNumberCounter).where(TagNumberCounter.id == 1).values(next_value=value))
        await s.commit()


async def _pieces_of_line(line_id: int) -> list[Product]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(Product).where(Product.purchase_item_id == line_id)
                                     .order_by(Product.id))).scalars())


def _invalid_variant(tag: str) -> str:
    """``tag`` with its check digit changed: 8 digits that fail the Luhn check."""
    return tag[:7] + str((int(tag[7]) + 1) % 10)


async def _unused_tag(valid: bool) -> str:
    """An 8-digit number (valid or with a wrong check digit) that no product carries."""
    async with AsyncSessionLocal() as s:
        while True:
            serial = TAG_SERIAL_FIRST + 4_000_000 + uuid.uuid4().int % 4_000_000
            tag = tag_number_for(serial) if valid else _invalid_variant(tag_number_for(serial))
            if (await s.execute(select(Product.id).where(Product.tag_number == tag))).first() is None:
                return tag


async def _tagged_piece(client, h, c) -> dict:
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="5")])
    r = await _tag(client, h, _body(p, [PIECE]))
    assert r.status_code == 201, r.text
    return r.json()["created"][0]


async def test_lock_order_is_purchase_then_counter(client, admin_token, monkeypatch):
    """Receipt tagging takes the purchase lock first and the counter lock after it."""
    from app.modules.inventory import tagging

    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="5")])
    order: list[str] = []
    orig_tagging, orig_numbering = tagging.lock_row, numbering.lock_row

    async def via_tagging(session, model, row_id, column="updated_by"):
        order.append(model.__name__)
        await orig_tagging(session, model, row_id, column)

    async def via_numbering(session, model, row_id, column="updated_by"):
        order.append(model.__name__)
        await orig_numbering(session, model, row_id, column)

    monkeypatch.setattr(tagging, "lock_row", via_tagging)
    monkeypatch.setattr(numbering, "lock_row", via_numbering)
    assert (await _tag(client, h, _body(p, [PIECE]))).status_code == 201
    assert order == ["Purchase", "TagNumberCounter"]


# ------------------------------------------------------------------ receipt tagging
async def test_single_piece_gets_the_next_number(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="5")])
    start = await _counter()
    r = await _tag(client, h, _body(p, [PIECE]))
    assert r.status_code == 201, r.text
    (piece,) = r.json()["created"]
    assert piece["tag_number"] == tag_number_for(start)
    assert await _counter() == start + 1
    stored = await _pieces_of_line(p["items"][0]["id"])
    assert [x.tag_number for x in stored] == [piece["tag_number"]]      # stored directly, no placeholder
    assert inventory_service.is_tagged(stored[0])


async def test_several_pieces_get_consecutive_numbers_weight_and_piece_lines(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="15"), piece_line(c, pcs=4, rate="250")])
    start = await _counter()
    r = await _tag(client, h, _body(p, [PIECE, PIECE, PIECE]))
    assert r.status_code == 201, r.text
    assert [x["tag_number"] for x in r.json()["created"]] == _expected(start, 3)
    r = await _tag(client, h, {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][1]["id"],
                               "quantity": 4, "sale_price": "500"})
    assert r.status_code == 201, r.text
    assert [x["tag_number"] for x in r.json()["created"]] == _expected(start + 3, 4)
    assert await _counter() == start + 7


async def test_partial_tagging_continues_the_sequence_and_the_line_counts(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=4, gross="20")])
    start = await _counter()
    first = await _tag(client, h, _body(p, [PIECE]))
    second = await _tag(client, h, _body(p, [PIECE, PIECE]))
    assert (first.status_code, second.status_code) == (201, 201), (first.text, second.text)
    assert [x["tag_number"] for x in first.json()["created"] + second.json()["created"]] == _expected(start, 3)
    line = second.json()["line"]
    assert (line["tagged_qty"], line["pending_qty"], line["tagged_g_wt"], line["pending_g_wt"]) == (
        3, 1, "15.000", "5.000")


async def test_different_purchases_tagged_concurrently(client, admin_token, monkeypatch):
    """A holds the counter lock (after its purchase lock); B, on another purchase, must wait,
    then continue after A's numbers. No number is shared or skipped."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p1 = await _posted(client, h, c, [gm_line(c, pcs=3, gross="15")])
    p2 = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    orig = numbering.lock_row
    holding, release = asyncio.Event(), asyncio.Event()

    async def gated(session, model, row_id, column="updated_by"):
        await orig(session, model, row_id, column)
        if not holding.is_set():
            holding.set()
            await release.wait()

    monkeypatch.setattr(numbering, "lock_row", gated)
    start = await _counter()
    a = asyncio.create_task(_tag(client, h, _body(p1, [PIECE] * 3)))
    await asyncio.wait_for(holding.wait(), 10)
    b = asyncio.create_task(_tag(client, h, _body(p2, [PIECE] * 2)))
    await asyncio.sleep(0.6)
    assert not b.done(), "the second tagging finished while the first held the counter"
    release.set()
    ra, rb = await asyncio.wait_for(asyncio.gather(a, b), 20)
    assert (ra.status_code, rb.status_code) == (201, 201), (ra.text, rb.text)
    assert [x["tag_number"] for x in ra.json()["created"]] == _expected(start, 3)
    assert [x["tag_number"] for x in rb.json()["created"]] == _expected(start + 3, 2)
    assert await _counter() == start + 5


async def test_replay_returns_the_same_pieces_and_issues_no_number(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    key = new_key()
    first = await _tag(client, h, _body(p, [PIECE, PIECE]), key)
    assert first.status_code == 201, first.text
    after_first = await _counter()
    again = await _tag(client, h, _body(p, [PIECE, PIECE]), key)
    assert again.status_code == 201 and again.headers.get("Idempotent-Replayed") == "true"
    assert again.json()["created"] == first.json()["created"]
    assert await _counter() == after_first
    status = await client.get(f"/api/inventory/tag-requests/{key}", headers=h)
    assert [x["tag_number"] for x in status.json()["result"]["created"]] == [
        x["tag_number"] for x in first.json()["created"]]
    assert len(await _pieces_of_line(p["items"][0]["id"])) == 2


async def test_failed_tagging_leaves_nothing_and_consumes_no_number(client, admin_token, monkeypatch):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    start = await _counter()

    async def boom(*args, **kwargs):  # fails AFTER the numbers were issued and the pieces flushed
        raise ValidationError("Simulated failure after the pieces were written.")

    monkeypatch.setattr(costing, "recalc_line", boom)
    key = new_key()
    failed = await _tag(client, h, _body(p, [PIECE, PIECE]), key)
    assert failed.status_code == 422 and "Simulated" in failed.text
    assert await _pieces_of_line(p["items"][0]["id"]) == []
    assert await _counter() == start
    assert (await client.get(f"/api/inventory/tag-requests/{key}", headers=h)).status_code == 404
    monkeypatch.undo()
    ok = await _tag(client, h, _body(p, [PIECE, PIECE]), key)                # the same operation, retried
    assert ok.status_code == 201, ok.text
    assert [x["tag_number"] for x in ok.json()["created"]] == _expected(start, 2)


async def test_a_refused_request_consumes_no_number(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="5")])
    start = await _counter()
    over = await _tag(client, h, _body(p, [PIECE, PIECE]))                    # 2 > 1 pending
    assert over.status_code == 409
    assert await _counter() == start


async def test_range_exhaustion_through_the_api(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    start = await _counter()
    try:
        await _set_counter(TAG_SERIAL_LAST)        # one number left: a request for two is refused whole
        r = await _tag(client, h, _body(p, [PIECE, PIECE]))
        assert r.status_code == 409 and r.json()["code"] == "tag_numbers_exhausted", r.text
        assert "used up" in r.json()["message"]
        assert await _pieces_of_line(p["items"][0]["id"]) == []
        assert await _counter() == TAG_SERIAL_LAST
        await _set_counter(TAG_SERIAL_LAST + 1)    # every number issued
        nt = await client.post("/api/inventory", headers=h, json={
            **await nontag_refs(client, h), "name": "Exhausted", "gross_wt": "1"})
        assert nt.status_code == 409 and nt.json()["code"] == "tag_numbers_exhausted", nt.text
        assert await _counter() == TAG_SERIAL_LAST + 1
    finally:
        await _set_counter(start)                  # test database only: back to the normal range


async def test_void_keeps_the_number_and_it_is_never_issued_again(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    piece = (await _tag(client, h, _body(p, [PIECE]))).json()["created"][0]
    r = await client.delete(f"/api/inventory/{piece['id']}?reason=Wrong piece weighed", headers=h)
    assert r.status_code in (200, 204), r.text
    a = (await client.get(f"/api/inventory/asset/{piece['tag_number']}", headers=h)).json()
    assert (a["id"], a["tag_number"], a["status"]) == (piece["id"], piece["tag_number"], "voided")
    start = await _counter()
    retag = (await _tag(client, h, _body(p, [PIECE]))).json()["created"][0]
    assert retag["tag_number"] == tag_number_for(start) != piece["tag_number"]


# ------------------------------------------------------------------ Non-Tag Entry
async def test_non_tag_entry_generates_the_number(client, admin_token):
    h = _h(admin_token)
    start = await _counter()
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "name": "Direct", "gross_wt": "2", "tag_number": "   "})  # blank = not given
    assert r.status_code == 201, r.text
    assert r.json()["tag_number"] == tag_number_for(start)
    assert await _counter() == start + 1


@pytest.mark.parametrize("typed", ["MY-TAG-1", "10000008", "99999997"])
async def test_non_tag_entry_refuses_a_typed_tag_number(client, admin_token, typed):
    h = _h(admin_token)
    start = await _counter()
    async with AsyncSessionLocal() as s:
        before = (await s.execute(select(func.count()).select_from(Product))).scalar_one()
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "name": "Typed", "gross_wt": "2", "tag_number": typed})
    assert r.status_code == 422, r.text
    assert "generated automatically" in r.json()["message"]
    assert "tag_number" in r.json()["details"]["field_errors"]
    async with AsyncSessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(Product))).scalar_one() == before
    assert await _counter() == start


async def test_non_tag_entry_skips_an_occupied_number_and_never_duplicates(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    holder = await _tagged_piece(client, h, c)
    start = await _counter()
    await _set(holder["id"], tag_number=tag_number_for(start))   # a historical record already holds it
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "name": "Direct", "gross_wt": "2"})
    assert r.status_code == 201, r.text
    assert r.json()["tag_number"] == tag_number_for(start + 1)
    async with AsyncSessionLocal() as s:
        holders = (await s.execute(select(Product.id).where(Product.tag_number == tag_number_for(start)))).all()
    assert [x.id for x in holders] == [holder["id"]]                # the existing record is untouched


async def test_a_failed_non_tag_entry_consumes_no_number(client, admin_token, monkeypatch):
    h = _h(admin_token)
    start = await _counter()
    refused = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "name": "No weight", "gross_wt": "0"})
    assert refused.status_code == 422

    async def boom(*args, **kwargs):  # after the number was issued and the row flushed
        raise ValidationError("Simulated failure while recording the audit entry.")

    monkeypatch.setattr(inventory_service, "record_audit", boom)
    failed = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "name": "Rolled back", "gross_wt": "1"})
    assert failed.status_code == 422 and "Simulated" in failed.text
    monkeypatch.undo()
    assert await _counter() == start
    ok = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "name": "After failure", "gross_wt": "1"})
    assert ok.status_code == 201 and ok.json()["tag_number"] == tag_number_for(start)


# ------------------------------------------------------------------ backward compatibility
async def test_find_the_asset_with_historical_and_new_numbers(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    run = uuid.uuid4().hex[:6].upper()
    legacy, bad8, zero8 = (await _tagged_piece(client, h, c), await _tagged_piece(client, h, c),
                           await _tagged_piece(client, h, c))
    new = await _tagged_piece(client, h, c)
    legacy_tag = f"SBB-925-{run}"
    bad8_tag = await _unused_tag(valid=False)              # historical 8 digits, fails Luhn
    zero8_tag = "0" + str(uuid.uuid4().int)[:7]             # historical 8 digits, leading zero
    for piece, tag in ((legacy, legacy_tag), (bad8, bad8_tag), (zero8, zero8_tag)):
        await _set(piece["id"], tag_number=tag)

    async def find(tag):
        return await client.get(f"/api/inventory/asset/{tag}", headers=h)

    # Exact matches first, whatever the format (and never Luhn-checked).
    for piece, tag in ((legacy, legacy_tag.lower()), (bad8, bad8_tag), (zero8, zero8_tag),
                       (new, new["tag_number"]), (new, f"  {new['tag_number']}  ")):
        r = await find(tag)
        assert r.status_code == 200 and r.json()["id"] == piece["id"], (tag, r.text)
    # No record: an 8-digit number failing the check digit is reported as probably mistyped.
    typo = await _unused_tag(valid=False)
    r = await find(f" {typo} ")
    assert r.status_code == 404 and "check digit" in r.json()["message"] and typo in r.json()["message"]
    # A record that carries the number but is hidden from Find the Asset (soft-deleted, not voided)
    # still exists: the answer is the normal not-found one, never a check-digit claim.
    hidden = await _tagged_piece(client, h, c)
    hidden_tag = await _unused_tag(valid=False)
    await _set(hidden["id"], tag_number=hidden_tag, is_deleted=True)
    r = await find(hidden_tag)
    assert r.status_code == 404 and "check digit" not in r.json()["message"], r.text
    # Otherwise the normal not-found answer.
    for missing in (await _unused_tag(valid=True), f"NOPE-{run}", "1234567"):
        r = await find(missing)
        assert r.status_code == 404 and "No inventory item found" in r.json()["message"], missing
        assert "check digit" not in r.json()["message"]


async def test_inventory_search_and_history_with_a_historical_number(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    piece = await _tagged_piece(client, h, c)
    legacy_tag = f"RNG-925-{uuid.uuid4().hex[:6].upper()}"
    await _set(piece["id"], tag_number=legacy_tag)
    rows = (await client.get("/api/inventory", headers=h, params={"search": legacy_tag})).json()["items"]
    assert [r["tag_number"] for r in rows] == [legacy_tag]
    # An edit of a historical piece is recorded in its history; the Tag Number never changes.
    from tests.test_inventory_edit import _edit
    r = await _edit(client, h, piece["id"], name="Historical ring")
    assert r.status_code == 200 and r.json()["tag_number"] == legacy_tag, r.text
    hist = await client.get(f"/api/inventory/{piece['id']}/history", headers=h)
    assert hist.status_code == 200 and hist.json(), hist.text
    assert (await client.get(f"/api/inventory/asset/{legacy_tag}", headers=h)).json()["name"] == "Historical ring"


async def test_add_sale_and_own_product_exchange_with_historical_numbers(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    w, x = await weight_pieces(client, h, c, n=2)
    legacy_w = f"SBB-925-{uuid.uuid4().hex[:6].upper()}"
    legacy_x = await _unused_tag(valid=False)                    # historical 8 digits failing Luhn
    await _set(w, tag_number=legacy_w)
    await _set(x, tag_number=legacy_x)

    for tag, pid in ((legacy_w.lower(), w), (f" {legacy_x} ", x)):
        r = await client.get("/api/sales/sellable", headers=h, params={"tag": tag})
        assert r.status_code == 200 and r.json()["product_id"] == pid, r.text
    typo = await _unused_tag(valid=False)
    r = await client.get("/api/sales/sellable", headers=h, params={"tag": typo})
    assert r.status_code == 404 and "check digit" in r.json()["message"]
    r = await client.get("/api/sales/sellable", headers=h, params={"tag": f"NOPE-{uuid.uuid4().hex[:6]}"})
    assert r.status_code == 404 and "No asset has the Tag Number" in r.json()["message"]

    sale = await saved(client, h, bill(await customer(client, h), [w, x]))
    assert sorted(i["tag_number"] for i in sale["items"]) == sorted([legacy_w, legacy_x])   # snapshots
    for tag, pid in ((legacy_w, w), (legacy_x, x)):
        look = await client.get("/api/sales/own-product", headers=h, params={"tag": tag})
        assert look.status_code == 200 and look.json()["product_id"] == pid, look.text
    r = await client.get("/api/sales/own-product", headers=h, params={"tag": typo})
    assert r.status_code == 404 and "check digit" in r.json()["message"]
    sold = (await client.get("/api/sales/items", headers=h, params={"tag_number": legacy_w})).json()["items"]
    assert [s["bill_no"] for s in sold] == [sale["bill_no"]]
