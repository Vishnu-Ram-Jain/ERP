"""Tagging, Phase 3 (owner decisions 2026-12-09).

* Item 9: Sale MC is required (> 0) on every newly tagged piece and follows the piece's MC
  Type (/gm: x weight, /pcs: flat), rounded to the paisa half-up like Purchase MC. Pieces
  tagged before have Sale MC 0 ("Not set").
* Item 10: each piece has its own Category / Subcategory / Section, defaulting to the
  purchase line's; the Subcategory must belong to the Category; the Tag Number follows the
  piece's own Subcategory; the purchase line is not changed. A line's Section amendment
  moves only pieces still in the old Section.
* Item 11: Multi-tag is one request with one item per piece: all pieces or none, within
  the pending count and weight, idempotent on retry.
"""
import uuid
from decimal import Decimal

import pytest

from app.modules.inventory.numbering import is_valid_tag_number
from tests._hsn import code_id
from tests._idem import tag_headers
from tests._unique import uniq
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, _resubmit, gm_line, payload, piece_line

pytestmark = pytest.mark.asyncio


async def _posted(client, h, c, lines):
    return await _post(client, h, (await _create(client, h, payload(c, lines)))["id"])


def _body(p, items, idx=0, **extra):
    return {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][idx]["id"], "items": items, **extra}


async def _tag(client, h, body, key=None):
    return await client.post("/api/inventory/tag", headers=tag_headers(h, key), json=body)


async def _asset(client, h, pid):
    r = await client.get(f"/api/inventory/{pid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _stored(pid):
    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.modules.inventory.models import Product
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(Product).where(Product.id == pid))).scalar_one()


async def _second_class(client, h, c, prefix):
    """Another Category with its own Subcategory (Tag Prefix ``prefix``) and another Section."""
    run = uniq(5).upper()
    cat = (await client.post("/api/product-categories", headers=h, json={
        "name": f"P3 Cat {run}", "product_type_id": c["silver"], "hsn_id": await code_id(client, h)})).json()["id"]
    sub = (await client.post("/api/product-subcategories", headers=h, json={
        "name": f"P3 Sub {run}", "category_id": cat, "product_type_id": c["silver"], "tag_prefix": prefix})).json()["id"]
    sec = await client.post("/api/product-sections", headers=h, json={"name": f"P3 Section {run}"})
    assert sec.status_code == 201, sec.text
    return cat, sub, sec.json()["id"]


# --- item 9: Sale MC --------------------------------------------------------------------

@pytest.mark.parametrize("sale", [None, "0", "-5", "abc"])
async def test_sale_mc_is_required_and_above_zero(client, admin_token, sale):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="20")])
    item = {"gross_wt": "5"} if sale is None else {"gross_wt": "5", "sale_mc": sale}
    r = await _tag(client, h, _body(p, [item]))
    assert r.status_code == 422, r.text
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 0


async def test_sale_mc_follows_the_mc_type_and_rounds_half_up(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="20")])
    r = await _tag(client, h, _body(p, [
        {"gross_wt": "10.000", "mc": "12.345", "mc_type": "/gm", "sale_mc": "20.005"},
        {"gross_wt": "9.999", "mc": "5.555", "mc_type": "/pcs", "sale_mc": "15.555"},
    ]))
    assert r.status_code == 201, r.text
    gm, pcs = [await _stored(x["id"]) for x in r.json()["created"]]
    # /gm: rate (20.01) x weight; /pcs: one flat amount (the Sale MC Type defaults to the MC
    # Type an earlier client sends). The Purchase MC sent is ignored: it comes from the line
    # (owner 2026-12-12), 50 flat on 20 g shared by weight: 25.00 and 24.9975 -> 25.00.
    assert (gm.sale_mc, gm.net_sale_mc) == (Decimal("20.01"), Decimal("200.10"))
    assert (gm.mc, gm.mc_type, gm.net_mc) == (Decimal("25.00"), "/pcs", Decimal("25.00"))
    assert (pcs.sale_mc, pcs.net_sale_mc) == (Decimal("15.56"), Decimal("15.56"))
    assert (pcs.mc, pcs.net_mc) == (Decimal("25.00"), Decimal("25.00"))
    # Shown as Sale MC on the asset; the internal amount is not an API field.
    shown = await _asset(client, h, gm.id)
    assert shown["sale_mc"] == "20.01" and "net_sale_mc" not in shown
    listed = (await client.get("/api/inventory", headers=h, params={"f_tag_number": gm.tag_number, "status": "all"})).json()
    assert listed["items"][0]["sale_mc"] == "20.01"


async def test_sale_mc_need_not_exceed_purchase_mc(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="10")])
    r = await _tag(client, h, _body(p, [{"gross_wt": "5", "mc": "50", "sale_mc": "1"}]))
    assert r.status_code == 201, r.text


async def _make_historical(pid):
    """What migration b8d4f0e2c6a3 gives every piece that existed before: Sale MC 0."""
    from sqlalchemy import update

    from app.core.database import AsyncSessionLocal
    from app.modules.inventory.models import Product
    async with AsyncSessionLocal() as s:
        await s.execute(update(Product).where(Product.id == pid).values(sale_mc=0, net_sale_mc=0))
        await s.commit()


async def test_pieces_without_sale_mc_show_zero(client, admin_token):
    """A piece from before Phase 3 keeps Sale MC 0 (shown "Not Set"); nothing is invented."""
    from tests._nontag import nontag_refs
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Old", "gross_wt": "2"})
    assert r.status_code == 201, r.text
    await _make_historical(r.json()["id"])
    assert (await _asset(client, h, r.json()["id"]))["sale_mc"] == "0.00"


# --- Sale MC on a direct (Non-Tag) entry (owner 2026-12-09, review) ----------------------

@pytest.mark.parametrize("sale", [None, "0", "-1"])
async def test_a_direct_entry_needs_a_sale_mc(client, admin_token, sale):
    from tests._nontag import nontag_refs
    h = _h(admin_token)
    body = {**await nontag_refs(client, h), "gross_wt": "2"}
    body.pop("sale_mc")
    if sale is not None:
        body["sale_mc"] = sale
    r = await client.post("/api/inventory", headers=h, json=body)
    assert r.status_code == 422 and "sale_mc" in r.json()["details"]["field_errors"], r.text


@pytest.mark.parametrize("mc_type, expected, net_mc", [("/gm", Decimal("45.05"), Decimal("31.50")),
                                                       ("/pcs", Decimal("10.01"), Decimal("7.00")),
                                                       ("%", Decimal("0.00"), Decimal("27.68"))])
async def test_a_direct_entry_sale_mc_follows_the_tagging_rule(client, admin_token, mc_type, expected, net_mc):
    """Net weight 4.5 g (Less Wt is no longer entered, owner 2026-12-22); Sale MC 10.005 -> 10.01;
    /gm: 10.01 x 4.5 = 45.045 -> 45.05 (to the paisa, half up, as in tagging); /pcs: flat.
    Total P.MC is calculated since 2026-12-22: /gm 7 x 4.5; /pcs 7 x 1 piece; % 7 % of the
    Metal Value (4.163 g x Rs 95 = 395.49 -> 27.68). MC Type "%" (direct entries only; owner
    2026-12-09): the Sale MC percentage is kept, its amount is unavailable before Sales (0)."""
    from tests._nontag import nontag_refs
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "gross_wt": "4.5", "less_wt": "0.004", "mc": "7", "mc_type": mc_type,
        "net_mc": "31.50", "sale_mc": "10.005"})
    assert r.status_code == 201, r.text
    s = await _stored(r.json()["id"])
    assert (s.sale_mc, s.net_sale_mc) == (Decimal("10.01"), expected)
    assert (s.mc, s.mc_type, s.net_mc) == (Decimal("7.00"), mc_type, net_mc)


# --- item 10: classification per piece --------------------------------------------------

async def test_each_piece_can_have_its_own_classification(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cat2, sub2, sec2 = await _second_class(client, h, c, "PHZ")
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="30")])
    r = await _tag(client, h, _body(p, [
        {"gross_wt": "5", "sale_mc": "10"},                                                # the line's
        {"gross_wt": "5", "sale_mc": "10", "category_id": cat2, "subcategory_id": sub2, "section_id": sec2},
    ]))
    assert r.status_code == 201, r.text
    first, second = [await _stored(x["id"]) for x in r.json()["created"]]
    assert (first.category_id, first.subcategory_id, first.section_id) == (c["cat"], c["sub"], c["section"])
    assert (second.category_id, second.subcategory_id, second.section_id) == (cat2, sub2, sec2)
    # The Tag Number does not depend on the classification: consecutive 8-digit numbers.
    assert is_valid_tag_number(first.tag_number) and is_valid_tag_number(second.tag_number)
    assert int(second.tag_number[:7]) == int(first.tag_number[:7]) + 1
    assert second.purchase_item_id == p["items"][0]["id"]                # still the same line
    # The purchase line keeps its own classification; counts reconcile against it.
    line = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()["items"][0]
    assert (line["category"]["id"], line["subcategory"]["id"], line["section"]["id"]) == (c["cat"], c["sub"], c["section"])
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 2 and st["pending_qty"] == 1 and st["pending_g_wt"] == "20.000"


async def test_a_subcategory_of_another_category_is_refused_and_nothing_is_tagged(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cat2, sub2, _ = await _second_class(client, h, c, "PHY")
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="20")])
    r = await _tag(client, h, _body(p, [
        {"gross_wt": "5", "sale_mc": "10"},
        {"gross_wt": "5", "sale_mc": "10", "category_id": c["cat"], "subcategory_id": sub2},
    ]))
    assert r.status_code == 422 and "Piece 2" in r.json()["message"] and "does not belong" in r.json()["message"]
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 0


async def test_an_unknown_section_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="10")])
    r = await _tag(client, h, _body(p, [{"gross_wt": "5", "sale_mc": "10", "section_id": 987654}]))
    assert r.status_code == 422 and "Section" in r.json()["message"]


async def test_a_piece_line_takes_one_classification_for_its_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    cat2, sub2, sec2 = await _second_class(client, h, c, "PHX")
    p = await _posted(client, h, c, [piece_line(c, pcs=3, rate="100")])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 2, "sale_price": "500",
        "category_id": cat2, "subcategory_id": sub2, "section_id": sec2})
    assert r.status_code == 201, r.text
    for x in r.json()["created"]:
        s = await _stored(x["id"])
        assert (s.category_id, s.subcategory_id, s.section_id) == (cat2, sub2, sec2)
        assert is_valid_tag_number(s.tag_number)


async def test_section_amendment_moves_only_pieces_still_in_the_old_section(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _, _, other = await _second_class(client, h, c, "PHW")
    _, _, target = await _second_class(client, h, c, "PHV")
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="20")])
    r = await _tag(client, h, _body(p, [
        {"gross_wt": "5", "sale_mc": "10"},
        {"gross_wt": "5", "sale_mc": "10", "section_id": other},
    ]))
    stays_with_line, own_section = [x["id"] for x in r.json()["created"]]
    tags_before = [x["tag_number"] for x in r.json()["created"]]
    body = _resubmit(p, reason="Section corrected")
    body["items"][0]["section_id"] = target
    a = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert a.status_code == 200, a.text
    assert (await _stored(stays_with_line)).section_id == target
    assert (await _stored(own_section)).section_id == other
    assert [(await _stored(i)).tag_number for i in (stays_with_line, own_section)] == tags_before


# --- item 11: Multi-tag (one request, N pieces) -----------------------------------------

async def test_multi_tag_creates_every_piece_in_one_request(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=10, gross="100")])
    same = {"gross_wt": "10.000", "mc": "5", "mc_type": "/gm", "sale_mc": "8", "wastage": "2", "wastage_type": "%"}
    r = await _tag(client, h, _body(p, [dict(same) for _ in range(10)]))
    assert r.status_code == 201, r.text
    created = r.json()["created"]
    assert len(created) == 10 and len({x["tag_number"] for x in created}) == 10
    assert r.json()["line"]["pending_qty"] == 0 and r.json()["line"]["pending_g_wt"] == "0.000"
    assert [(await _stored(x["id"])).net_sale_mc for x in created] == [Decimal("80.00")] * 10


async def test_multi_tag_over_the_pending_count_or_weight_tags_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=4, gross="40")])
    too_many = await _tag(client, h, _body(p, [{"gross_wt": "1", "sale_mc": "8"} for _ in range(5)]))
    assert too_many.status_code == 409, too_many.text
    too_heavy = await _tag(client, h, _body(p, [{"gross_wt": "10.001", "sale_mc": "8"} for _ in range(4)]))
    assert too_heavy.status_code == 409 and too_heavy.json()["code"] == "tag_weight_exceeded", too_heavy.text
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 0 and st["pending_g_wt"] == "40.000"


async def test_multi_tag_retry_with_the_same_key_creates_nothing_more(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=6, gross="60")])
    body = _body(p, [{"gross_wt": "10", "sale_mc": "8"} for _ in range(3)])
    key = f"test-{uuid.uuid4().hex}"
    first = await _tag(client, h, body, key)
    again = await _tag(client, h, body, key)
    # A retry returns the original result: same status and body, marked as a replay.
    assert first.status_code == 201 and again.status_code == 201, again.text
    assert again.headers.get("Idempotent-Replayed") == "true" and "Idempotent-Replayed" not in first.headers
    assert [x["id"] for x in again.json()["created"]] == [x["id"] for x in first.json()["created"]]
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 3


async def test_multi_tag_of_a_piece_line_is_one_request_with_the_piece_rate(client, admin_token):
    """Piece lines (owner 2026-12-09, review): Multi-tag sends the existing quantity request.
    Each piece gets its own Tag Number and the line's Piece Rate; no weight, MC or Sale MC."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cat2, sub2, sec2 = await _second_class(client, h, c, "PHU")
    p = await _posted(client, h, c, [piece_line(c, pcs=5, rate="120")])
    body = {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 3, "sale_price": "500",
            "category_id": cat2, "subcategory_id": sub2, "section_id": sec2}
    too_many = await client.post("/api/inventory/tag", headers=tag_headers(h), json={**body, "quantity": 6})
    assert too_many.status_code == 409, too_many.text
    key = f"test-{uuid.uuid4().hex}"
    first = await _tag(client, h, body, key)
    assert first.status_code == 201, first.text
    again = await _tag(client, h, body, key)
    assert [x["id"] for x in again.json()["created"]] == [x["id"] for x in first.json()["created"]]
    tags = [x["tag_number"] for x in first.json()["created"]]
    assert len(set(tags)) == 3 and all(is_valid_tag_number(t) for t in tags)
    for x in first.json()["created"]:
        s = await _stored(x["id"])
        assert (s.pcs_rate, s.total_amount, s.gross_wt) == (Decimal("120.00"), Decimal("120.00"), Decimal("0.000"))
        assert (s.mc, s.net_mc, s.sale_mc, s.net_sale_mc) == (0, 0, 0, 0)
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 3 and st["pending_qty"] == 2


async def test_tagging_keeps_its_two_mc_types(client, admin_token):
    """Purchase MC and Sale MC share the piece's one MC Type; tagging offers /gm and /pcs only,
    as before ("%" exists only on direct entries). Nothing is written on refusal."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"],
        "items": [{"gross_wt": "1.000", "mc": "2", "mc_type": "%", "sale_mc": "3"}]})
    assert r.status_code == 422, r.text
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 0


# --- Sale MC may be 0 when a Sale Value is set (owner 2026-12-17, item 6) -----------------

async def test_sale_mc_may_be_zero_only_with_a_sale_value_and_is_never_negative(client, admin_token):
    """A Sale Value > 0 is the piece's whole sale price, so its Sale MC may be 0 (tagging,
    multi-tag, Non-Tag Entry and asset edit alike). Without a Sale Value the Sale MC stays
    required and > 0; a negative Sale MC is always refused."""
    from tests._nontag import nontag_refs
    from tests.test_inventory_edit import _edit
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=4, gross="40")])
    # Tagging: 0 with a Sale Value (also through the earlier name piece_rate) and omitted.
    for item in ({"gross_wt": "5", "sale_mc": "-1", "sale_price": "900"}, {"gross_wt": "5", "sale_mc": "0"},
                 {"gross_wt": "5", "sale_mc": "0", "sale_price": "0"}):
        r = await _tag(client, h, _body(p, [item]))
        assert r.status_code == 422, (item, r.text)
    r = await _tag(client, h, _body(p, [{"gross_wt": "5", "sale_mc": "0", "sale_price": "900"},
                                        {"gross_wt": "5", "sale_price": "800"},
                                        {"gross_wt": "5", "sale_mc": "0", "piece_rate": "700"}]))
    assert r.status_code == 201, r.text
    pieces = r.json()["created"]
    for a, value in zip(pieces, ("900.00", "800.00", "700.00")):
        s = await _stored(a["id"])
        assert (s.sale_mc, s.net_sale_mc, s.sale_price) == (Decimal("0.00"), Decimal("0.00"), Decimal(value))
    # Asset edit: clearing the Sale Value of a piece with Sale MC 0 is refused; a Sale MC fixes it.
    pid = pieces[0]["id"]
    r = await _edit(client, h, pid, sale_price="0")
    assert r.status_code == 422 and "sale_mc" in r.json()["details"]["field_errors"], r.text
    assert (await _edit(client, h, pid, sale_mc="-2")).status_code == 422
    assert (await _edit(client, h, pid, sale_price="0", sale_mc="12")).status_code == 200
    assert (await _edit(client, h, pid, sale_price="950", sale_mc="0")).status_code == 200
    # Non-Tag Entry.
    refs = await nontag_refs(client, h)
    for body, status in (({"sale_mc": "0", "sale_price": "650"}, 201), ({"sale_mc": "0"}, 422),
                         ({"sale_mc": "-1", "sale_price": "650"}, 422)):
        r = await client.post("/api/inventory", headers=h, json={**refs, "gross_wt": "2", **body})
        assert r.status_code == status, (body, r.text)
        if status == 422:
            assert "sale_mc" in r.json()["details"]["field_errors"], r.text
