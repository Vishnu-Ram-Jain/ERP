"""Piece-based purchase -> receipt tagging -> inventory.

A purchase line with Transaction Type "piece" (Qty x Piece Rate) is tagged by
QUANTITY: one inventory asset per physical piece, each with its own Tag Number, the
line's Piece Rate and Transaction Type, and no weight or purity. Tagging never
changes the purchase value. gm lines keep the per-piece weight workflow.
"""
import asyncio
from decimal import Decimal

import pytest

from app.modules.inventory import tagging
from app.modules.inventory.numbering import is_valid_tag_number
from tests.test_purchase_transaction_type import (
    _create, _ctx, _h, _post, _resubmit, gm_line, payload, piece_line,
)
from tests._idem import tag_headers

pytestmark = pytest.mark.asyncio

D = Decimal
VALUE_FIELDS = ("bill_value", "tax_amount", "total_with_tax", "pay_amount", "tot_piece_rate",
                "gross_wt", "pure_wt", "total_pcs")


def bangles(c, **kw):
    """The acceptance example: 4 bangles at 250 each, no tax -> 1,000.00."""
    return piece_line(c, pcs=4, rate="250", tax_id=None, **kw)


async def _posted(client, h, c, lines, **hdr):
    return await _post(client, h, (await _create(client, h, payload(c, lines, **hdr)))["id"])


async def _receipt(client, h, receipt_no):
    return await client.get(f"/api/inventory/receipt/{receipt_no}", headers=h)


async def _tag_qty(client, h, p, line_idx, qty, **extra):
    return await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][line_idx]["id"],
        "quantity": qty, "sale_price": "500", **extra})


async def _tag_weights(client, h, p, line_idx, grams):
    return await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][line_idx]["id"],
        "items": [{"gross_wt": g, "sale_mc": "10"} for g in grams]})


async def _asset(client, h, tag):
    r = await client.get(f"/api/inventory/asset/{tag}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================ acceptance
async def test_four_bangles_become_four_assets_and_the_purchase_stays_1000(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    line = p["items"][0]
    assert (line["transaction_type"], line["pcs"], line["piece_rate"]) == ("piece", 4, "250.00")
    assert (line["tot_piece_rate"], line["sub_total"], line["total_with_tax"]) == ("1000.00", "1000.00", "1000.00")
    assert (D(line["gross_wt"]), D(line["purity"])) == (0, 0)
    assert p["total_with_tax"] == "1000.00"

    # Receipt No loads everything the employee needs; nothing is re-entered.
    r = await _receipt(client, h, p["receipt_no"])
    assert r.status_code == 200, r.text
    rs = r.json()
    assert (rs["purchase_id"], rs["invoice_no"], rs["dealer"]["id"]) == (p["id"], p["invoice_no"], c["dealer"])
    assert rs["product_type_id"] == c["silver"]
    rl = rs["lines"][0]
    assert rl["transaction_type"] == "piece"
    assert (rl["category_id"], rl["subcategory_id"], rl["line_no"]) == (c["cat"], c["sub"], 1)
    assert (rl["total_qty"], rl["tagged_qty"], rl["pending_qty"]) == (4, 0, 4)
    assert (rl["piece_rate"], rl["sub_total"]) == ("250.00", "1000.00")

    t = await _tag_qty(client, h, p, 0, 4)
    assert t.status_code == 201, t.text
    created = t.json()["created"]
    tags = [x["tag_number"] for x in created]
    assert len(created) == 4 and len(set(tags)) == 4
    # 8-digit Tag Numbers from the shop-wide counter, consecutive within one request.
    assert all(is_valid_tag_number(tag) for tag in tags)
    assert [int(t[:7]) for t in tags] == list(range(int(tags[0][:7]), int(tags[0][:7]) + 4))
    assert all((x["transaction_type"], x["pcs_rate"]) == ("piece", "250.00") for x in created)
    assert (t.json()["line"]["tagged_qty"], t.json()["line"]["pending_qty"]) == (4, 0)

    asset_values = []
    for tag in tags:
        a = await _asset(client, h, tag)
        asset_values.append(D(a["total_amount"]))
        assert (a["transaction_type"], a["pcs"], a["pcs_rate"], a["total_amount"]) == ("piece", 1, "250.00", "250.00")
        assert (D(a["gross_wt"]), D(a["net_wt"]), D(a["pure_wt"]), a["purity"]) == (0, 0, 0, None)
        assert (a["purchase_item_id"], a["purchase_id"], a["receipt_number"]) == (line["id"], p["id"], p["receipt_no"])
        assert (a["dealer"]["id"], a["purchase_order_number"], a["status"]) == (c["dealer"], p["invoice_no"], "in_stock")
        assert (a["category"]["id"], a["subcategory"]["id"]) == (c["cat"], c["sub"])
        assert a["mc_type"] == "/pcs"
    assert sum(asset_values) == D("1000.00")   # the pieces add up to the line value

    after = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    for f in VALUE_FIELDS:
        assert after[f] == p[f], f
    assert after["items"][0]["sub_total"] == "1000.00"
    assert (after["tagged_qty"], after["items"][0]["pending_qty"]) == (4, 0)


# ================================================================ partial / duplicate / over-tagging
async def test_partial_tagging_and_over_tagging(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    first = await _tag_qty(client, h, p, 0, 2)
    assert first.status_code == 201
    assert (first.json()["line"]["tagged_qty"], first.json()["line"]["pending_qty"]) == (2, 2)
    rl = (await _receipt(client, h, p["receipt_no"])).json()["lines"][0]
    assert (rl["tagged_qty"], rl["pending_qty"]) == (2, 2)

    over = await _tag_qty(client, h, p, 0, 3)
    assert over.status_code == 409
    assert "Only 2 piece(s) pending" in over.json()["message"]

    second = await _tag_qty(client, h, p, 0, 2)
    assert second.status_code == 201
    done = await _tag_qty(client, h, p, 0, 1)
    assert done.status_code == 409 and "Only 0 piece(s) pending" in done.json()["message"]

    tags = [x["tag_number"] for r in (first, second) for x in r.json()["created"]]
    assert len(set(tags)) == 4
    inv = (await client.get(f"/api/inventory?search={p['receipt_no']}&page_size=50", headers=h)).json()
    assert inv["total"] == 4 and {r["transaction_type"] for r in inv["items"]} == {"piece"}


async def test_repeating_a_full_request_cannot_duplicate_assets(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    assert (await _tag_qty(client, h, p, 0, 4)).status_code == 201
    again = await _tag_qty(client, h, p, 0, 4)
    assert again.status_code == 409
    inv = (await client.get(f"/api/inventory?search={p['receipt_no']}&page_size=50", headers=h)).json()
    assert inv["total"] == 4


async def test_concurrent_tagging_is_serialised_and_never_exceeds_the_quantity(
    client, admin_token, monkeypatch,
):
    """Request A holds the purchase lock (paused inside its transaction) while B is
    started; B must wait, then see A's pieces and be refused."""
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
    a = asyncio.create_task(_tag_qty(client, h, p, 0, 3))
    await asyncio.wait_for(holding.wait(), 10)
    b = asyncio.create_task(_tag_qty(client, h, p, 0, 3))
    await asyncio.sleep(0.6)
    assert not b.done(), "second request finished while the first held the purchase lock"
    release.set()
    ra, rb = await asyncio.wait_for(asyncio.gather(a, b), 20)
    assert (ra.status_code, rb.status_code) == (201, 409), (ra.text, rb.text)
    assert "Only 1 piece(s) pending" in rb.json()["message"]
    rl = (await _receipt(client, h, p["receipt_no"])).json()["lines"][0]
    assert (rl["tagged_qty"], rl["pending_qty"]) == (3, 1)


# ================================================================ input rules
async def test_piece_line_needs_a_quantity_and_no_weights(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    with_weights = await _tag_weights(client, h, p, 0, ["5"])
    assert with_weights.status_code == 422
    assert "priced per piece" in with_weights.json()["message"]
    missing = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"]})
    assert missing.status_code == 422 and "how many pieces" in missing.json()["message"]
    assert (await _tag_qty(client, h, p, 0, 0)).status_code == 422
    rl = (await _receipt(client, h, p["receipt_no"])).json()["lines"][0]
    assert rl["tagged_qty"] == 0


async def test_gm_line_keeps_the_weight_workflow(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c)])       # 2 pcs, 10 g @ 92.5
    by_qty = await _tag_qty(client, h, p, 0, 1)
    assert by_qty.status_code == 422 and "priced by weight" in by_qty.json()["message"]
    over = await _tag_weights(client, h, p, 0, ["4", "7"])  # 11 g > 10 g: refused (GM-012)
    assert over.status_code == 409 and over.json()["code"] == "tag_weight_exceeded", over.text
    t = await _tag_weights(client, h, p, 0, ["4", "6"])     # exactly 10 g: accepted
    assert t.status_code == 201, t.text
    body = t.json()
    assert body["warnings"] == []
    a = await _asset(client, h, body["created"][0]["tag_number"])
    assert (a["transaction_type"], a["gross_wt"], a["net_wt"], a["pure_wt"]) == ("gm", "4.000", "4.000", "3.700")
    assert a["purity"] is not None and is_valid_tag_number(a["tag_number"])
    assert (body["line"]["tagged_g_wt"], body["line"]["pending_g_wt"]) == ("10.000", "0.000")


async def test_mixed_receipt_tags_each_line_by_its_own_type(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c), gm_line(c), piece_line(c, pcs=3, rate="120")])
    rs = (await _receipt(client, h, p["receipt_no"])).json()
    assert [l["transaction_type"] for l in rs["lines"]] == ["piece", "gm", "piece"]
    assert (rs["total_qty"], rs["total_g_wt"]) == (9, "10.000")   # weight only from the gm line

    assert (await _tag_qty(client, h, p, 0, 4)).status_code == 201
    assert (await _tag_weights(client, h, p, 1, ["5", "5"])).status_code == 201
    assert (await _tag_qty(client, h, p, 2, 1)).status_code == 201
    # A gm request on a Piece line and vice versa are refused.
    assert (await _tag_weights(client, h, p, 2, ["5"])).status_code == 422
    assert (await _tag_qty(client, h, p, 1, 1)).status_code == 422

    rs = (await _receipt(client, h, p["receipt_no"])).json()
    assert [(l["tagged_qty"], l["pending_qty"]) for l in rs["lines"]] == [(4, 0), (2, 0), (1, 2)]
    assert (rs["tagged_qty"], rs["pending_qty"], rs["tagged_g_wt"]) == (7, 2, "10.000")
    inv = (await client.get(f"/api/inventory?search={p['receipt_no']}&page_size=50", headers=h)).json()
    by_type = {}
    for r in inv["items"]:
        by_type[r["transaction_type"]] = by_type.get(r["transaction_type"], 0) + 1
    assert by_type == {"piece": 5, "gm": 2}
    after = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    for f in VALUE_FIELDS:
        assert after[f] == p[f], f


# ================================================================ receipts
async def test_unknown_or_unavailable_receipt_numbers(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    assert (await _receipt(client, h, "NO-SUCH-RECEIPT")).status_code == 404
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": "NO-SUCH-RECEIPT", "purchase_item_id": 1, "quantity": 1, "sale_price": "500"})
    assert r.status_code == 404

    p = await _posted(client, h, c, [bangles(c)])
    other = await _posted(client, h, c, [bangles(c)])
    wrong_line = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": other["items"][0]["id"], "quantity": 1, "sale_price": "500"})
    assert wrong_line.status_code == 422 and "does not belong" in wrong_line.json()["message"]

    cancel = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h,
                               json={"reason": "Wrong dealer bill"})
    assert cancel.status_code == 200, cancel.text
    r = await _receipt(client, h, p["receipt_no"])
    assert r.status_code == 422 and "cancelled" in r.json()["message"]
    assert (await _tag_qty(client, h, p, 0, 1)).status_code == 422


# ================================================================ lifecycle after tagging
async def test_voiding_a_piece_asset_returns_it_to_pending(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    created = (await _tag_qty(client, h, p, 0, 4)).json()["created"]
    v = await client.delete(f"/api/inventory/{created[0]['id']}?reason=Broken piece", headers=h)
    assert v.status_code == 204
    rl = (await _receipt(client, h, p["receipt_no"])).json()["lines"][0]
    assert (rl["tagged_qty"], rl["pending_qty"]) == (3, 1)
    again = await _tag_qty(client, h, p, 0, 1)
    assert again.status_code == 201
    assert again.json()["created"][0]["tag_number"] not in {x["tag_number"] for x in created}


async def test_tagged_piece_line_keeps_its_type_and_rate_amendments_reach_the_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    tags = [x["tag_number"] for x in (await _tag_qty(client, h, p, 0, 2)).json()["created"]]

    to_gm = _resubmit(p, reason="Try to reprice by weight")
    to_gm["items"][0].update(transaction_type="gm", gross_wt="10", purity="92.5", piece_rate="0")
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=to_gm)
    assert r.status_code == 409 and "Transaction Type cannot change" in r.json()["message"]

    rerate = _resubmit(p, reason="Dealer corrected the piece rate")
    rerate["items"][0]["piece_rate"] = "275"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=rerate)
    assert r.status_code == 200, r.text
    assert (r.json()["items"][0]["sub_total"], r.json()["total_with_tax"]) == ("1100.00", "1100.00")
    for tag in tags:
        a = await _asset(client, h, tag)
        assert (a["transaction_type"], a["pcs_rate"], a["total_amount"]) == ("piece", "275.00", "275.00")
    nxt = await _tag_qty(client, h, p, 0, 2)
    assert {x["pcs_rate"] for x in nxt.json()["created"]} == {"275.00"}
    assert "locked_fields" in r.json()["items"][0]
    assert "transaction_type" in r.json()["items"][0]["locked_fields"]


async def test_cancelling_the_purchase_reverses_piece_assets(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [bangles(c)])
    tags = [x["tag_number"] for x in (await _tag_qty(client, h, p, 0, 3)).json()["created"]]
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200, r.text
    for tag in tags:
        a = await _asset(client, h, tag)
        assert (a["status"], a["transaction_type"]) == ("reversed", "piece")
