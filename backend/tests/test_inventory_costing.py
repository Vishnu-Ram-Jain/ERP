"""Inventory Purchase Value and selling price (Sales Stage 2, owner 2026-12-11).

A piece's Purchase Value is its share of its purchase line's stored Sub Total (no GST),
allocated in tagging order as round2(S x W<=i / L) - round2(S x W<i / L). Only pieces in
stock are recalculated (tagging, void, Gross Wt edit, purchase amendment); any other state
keeps its value. The Sale Rate (weight piece) / Sale Piece Price (Piece line) is entered and
never touched by an amendment. Purchase Value is only sent to users with sale:view_cost.
"""
from decimal import Decimal

import pytest
from sqlalchemy import update

from app.modules.inventory.costing import allocate
from tests._nontag import nontag_refs
from tests.test_inventory_edit import _edit, _history, _user
from tests.test_purchase_transaction_type import _ctx, _h, _resubmit, gm_line, piece_line
from tests.test_tagging_phase3 import _body, _posted, _stored, _tag

pytestmark = pytest.mark.asyncio

D = Decimal


def owner_line(c, **kw):
    """The owner's example: Purity 92.5, Calc Type Both, Touch 100, wastage 2 %, MC 20/g,
    Rate/Grm 161, Misc 50, Gross 10 g -> Sub Total 10.200 x 161 + 200 + 50 = 1,892.20."""
    return gm_line(c, pcs=2, gross="10", mc="20", mc_units="gm", calc_type="Both",
                   touch_pct="100", wastage="2", wst_type="%", rate_per_gram="161",
                   misc_cost="50", **kw)


async def _set(pid, **values):
    from app.core.database import AsyncSessionLocal
    from app.modules.inventory.models import Product
    async with AsyncSessionLocal() as s:
        await s.execute(update(Product).where(Product.id == pid).values(**values))
        await s.commit()


async def _tag_gm(client, h, p, items, idx=0):
    r = await _tag(client, h, _body(p, items, idx))
    assert r.status_code == 201, r.text
    return [x["id"] for x in r.json()["created"]]


def _piece(gross, **kw):
    return {"gross_wt": gross, "sale_mc": "10", **kw}


# --- the allocation rule -------------------------------------------------------------------

async def test_allocation_is_exact_to_the_paisa_in_tagging_order():
    assert allocate(D("100.00"), D("3"), [D("1"), D("1"), D("1")]) == [D("33.33"), D("33.34"), D("33.33")]
    assert sum(allocate(D("1892.20"), D("10"), [D("6"), D("4")])) == D("1892.20")
    # Partly tagged: the rest stays unallocated; a later piece continues where it stopped.
    assert allocate(D("100.00"), D("3"), [D("1")]) == [D("33.33")]
    assert allocate(D("100.00"), D("3"), [D("1")], before=D("1")) == [D("33.34")]


async def test_unknown_cost_is_never_zero():
    assert allocate(D("0"), D("10"), [D("1")]) == [None]
    assert allocate(D("500"), D("0"), [D("1")]) == [None]


# --- tagging --------------------------------------------------------------------------------

async def test_owner_example_1135_32_and_a_fully_tagged_line_adds_up(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [owner_line(c)])
    assert p["items"][0]["sub_total"] == "1892.20"
    first = (await _tag_gm(client, h, p, [_piece("6", sale_price="1500")]))[0]
    a = await _stored(first)
    assert (a.purchase_value, a.sale_price, a.total_amount, a.pcs_rate) == (
        D("1135.32"), D("1500.00"), D("1500.00"), D("0.00"))
    second = (await _tag_gm(client, h, p, [_piece("4")]))[0]
    b = await _stored(second)
    assert (b.purchase_value, b.sale_price) == (D("756.88"), D("0.00"))
    # 6.120 x 161 + 120 + 30 = 1,135.32 and 4.080 x 161 + 80 + 20 = 756.88: the Sub Total.
    assert a.purchase_value + b.purchase_value == D("1892.20")
    assert (await _stored(first)).purchase_value == D("1135.32")   # unchanged by the later tag


async def test_multi_tag_and_partial_tagging_leave_the_rest_unallocated(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="3")])   # Sub Total 975.00 (see gm_line)
    sub_total = D(p["items"][0]["sub_total"])
    ids = await _tag_gm(client, h, p, [_piece("1"), _piece("1")])     # one Multi-tag request
    values = [(await _stored(i)).purchase_value for i in ids]
    assert values == allocate(sub_total, D("3"), [D("1"), D("1")])
    assert sub_total - sum(values) == allocate(sub_total, D("3"), [D("1")], before=D("2"))[0]


async def test_piece_line_needs_a_sale_piece_price_and_costs_its_piece_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [piece_line(c, pcs=4, rate="350")])
    body = {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 2}
    for bad in ({}, {"sale_price": "0"}):
        r = await _tag(client, h, {**body, **bad})
        assert r.status_code == 422 and "sale_price" in r.json()["details"]["field_errors"], r.text
    r = await _tag(client, h, {**body, "sale_price": "500"})
    assert r.status_code == 201, r.text
    for x in r.json()["created"]:
        s = await _stored(x["id"])
        assert (s.pcs_rate, s.purchase_value, s.sale_price, s.total_amount) == (
            D("350.00"), D("350.00"), D("500.00"), D("350.00"))


async def test_historical_line_uses_its_stored_sub_total(client, admin_token):
    """A historical purchase (calc version empty) is never recalculated: its stored Sub
    Total is shared as it is."""
    from app.core.database import AsyncSessionLocal
    from app.modules.purchases.models import Purchase, PurchaseItem
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    async with AsyncSessionLocal() as s:
        await s.execute(update(Purchase).where(Purchase.id == p["id"]).values(calc_version=None))
        await s.execute(update(PurchaseItem).where(PurchaseItem.id == p["items"][0]["id"]).values(sub_total=D("1001.00")))
        await s.commit()
    pid = (await _tag_gm(client, h, p, [_piece("5")]))[0]
    assert (await _stored(pid)).purchase_value == D("500.50")


# --- recalculation ---------------------------------------------------------------------------

async def test_void_moves_later_pieces_by_the_rounding_paisa(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="3", mc="0.01")])
    s = D(p["items"][0]["sub_total"])
    ids = await _tag_gm(client, h, p, [_piece("1"), _piece("1"), _piece("1")])
    assert [(await _stored(i)).purchase_value for i in ids] == allocate(s, D("3"), [D("1")] * 3)
    r = await client.delete(f"/api/inventory/{ids[0]}", headers=h, params={"reason": "Tagged twice by mistake"})
    assert r.status_code == 204, r.text
    assert [(await _stored(i)).purchase_value for i in ids[1:]] == allocate(s, D("3"), [D("1")] * 2)


async def test_gross_weight_edit_recalculates_the_purchase_value(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [owner_line(c)])
    pid = (await _tag_gm(client, h, p, [_piece("6")]))[0]
    r = await _edit(client, h, pid, gross_wt="4")
    assert r.status_code == 200, r.text
    assert (await _stored(pid)).purchase_value == D("756.88")
    rec = [e for e in await _history(client, h, pid) if e["action"] == "purchase_value_recalc"]
    assert rec and (rec[0]["before"]["purchase_value"], rec[0]["after"]["purchase_value"]) == ("1135.32", "756.88")
    # Purchase Value is never typed.
    bad = await _edit(client, h, pid, purchase_value="1")
    assert bad.status_code == 422 and "purchase_value" in bad.json()["details"]["field_errors"], bad.text


async def test_amendment_recalculates_in_stock_pieces_only_and_never_the_sale_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [owner_line(c)])
    stock, frozen = await _tag_gm(client, h, p, [_piece("6", sale_price="1500"), _piece("4", sale_price="900")])
    # Any state other than in stock (a sale, from Stage 3) keeps its value: an allow-list.
    await _set(frozen, status="sold")
    detail = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    body = _resubmit(detail, reason="Dealer corrected the rate")
    body["items"][0]["rate_per_gram"] = "170"
    am = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert am.status_code == 200, am.text
    a, b = await _stored(stock), await _stored(frozen)
    # New Sub Total 10.200 x 170 + 200 + 50 = 1,984.00; 6 g share = 1,190.40.
    assert am.json()["items"][0]["sub_total"] == "1984.00"
    assert (a.purchase_value, a.sale_price, a.purchase_rate) == (D("1190.40"), D("1500.00"), D("170.00"))
    assert (b.purchase_value, b.sale_price) == (D("756.88"), D("900.00"))
    cost = [e for e in await _history(client, h, stock) if e["action"] == "purchase_value_amend"]
    assert cost and cost[0]["after"]["purchase_value"] == "1190.40"


async def test_a_purchase_with_a_piece_out_of_stock_cannot_be_cancelled(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    pid = (await _tag_gm(client, h, p, [_piece("4")]))[0]
    await _set(pid, status="sold")
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Wrong dealer bill"})
    assert r.status_code == 409, r.text
    assert (await _stored(pid)).status == "sold"


# --- selling price on edits and direct entries --------------------------------------------

async def test_weight_piece_sale_rate_is_edited_and_is_its_total_amount(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=2, gross="10")])
    pid = (await _tag_gm(client, h, p, [_piece("4")]))[0]
    for bad in ({"sale_price": "-1"}, {"pcs_rate": "50"}):
        r = await _edit(client, h, pid, **bad)
        assert r.status_code == 422, r.text
    r = await _edit(client, h, pid, sale_price="777")
    assert r.status_code == 200, r.text
    s = await _stored(pid)
    assert (s.sale_price, s.total_amount, s.pcs_rate) == (D("777.00"), D("777.00"), D("0.00"))


@pytest.mark.parametrize("mc,mc_type,pcs,expected_mc", [
    ("20", "/gm", 1, "200.00"),     # MC x Net Wt
    ("20", "/pcs", 3, "60.00"),     # MC x Pieces
    ("10", "%", 1, "90.73"),        # 10 % of the Metal Value 907.25 = 90.725 -> 90.73
])
async def test_non_tag_entry_purchase_value_is_calculated(client, admin_token, mc, mc_type, pcs, expected_mc):
    """Owner 2026-12-22 (item 9): Chargeable Wt = Net Wt x (Purity + Purchase Wastage) / 100;
    Metal Value = that x Purchase Silver Rate; + Purchase MC by its type. The owner's example:
    10 g, 92.5 + 3 %, Rs 95/g, MC Rs 20/g -> 9.550 g, Rs 907.25 + Rs 200.00 = Rs 1,107.25.
    The server calculates it; a value sent by the client is ignored."""
    h = _h(admin_token)
    refs = await nontag_refs(client, h)
    r = await client.post("/api/inventory", headers=h, json={
        **refs, "gross_wt": "10", "wastage": "3", "wastage_type": "%", "purchase_rate": "95", "mc": mc,
        "mc_type": mc_type, "pcs": pcs, "sale_price": "250", "purchase_value": "1", "net_mc": "999"})
    assert r.status_code == 201, r.text
    s = await _stored(r.json()["id"])
    assert (s.net_mc, s.purchase_value, s.sale_price, s.sale_mc_type) == (
        D(expected_mc), D("907.25") + D(expected_mc), D("250.00"), mc_type)
    assert r.json()["purchase_value"] == str(D("907.25") + D(expected_mc))


async def test_non_tag_entry_purchase_rules(client, admin_token):
    """A new entry needs a Purchase Silver Rate, a % Purchase Wastage and a purity of its own
    Product Type (never another type's purity with the same percentage)."""
    h = _h(admin_token)
    refs = await nontag_refs(client, h)
    groups = (await client.get("/api/metal-rates/groups", headers=h)).json()
    other = next((p["id"] for g in groups if g["name"] != "Silver" for p in g["purities"]), None)
    bad = [({"purchase_rate": "0"}, "purchase_rate"), ({"wastage_type": "/gm"}, "wastage_type"),
           ({"mc": "-1"}, "mc")]
    if other:
        bad.append(({"purity_id": other}, "purity_id"))
    for body, field in bad:
        r = await client.post("/api/inventory", headers=h, json={**refs, "gross_wt": "1", **body})
        assert r.status_code == 422, (body, r.text)
        assert field in r.json()["details"]["field_errors"], (body, r.json())


# --- cost visibility (sale:view_cost) --------------------------------------------------------

async def test_purchase_value_is_only_sent_to_holders_of_sale_view_cost(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [owner_line(c)])
    pid = (await _tag_gm(client, h, p, [_piece("6")]))[0]
    await _edit(client, h, pid, gross_wt="5")
    tag = (await client.get(f"/api/inventory/{pid}", headers=h)).json()["tag_number"]

    async def seen(hh):
        detail = (await client.get(f"/api/inventory/{pid}", headers=hh)).json()
        by_tag = (await client.get(f"/api/inventory/asset/{tag}", headers=hh)).json()
        rows = (await client.get("/api/inventory", headers=hh, params={"f_tag_number": tag})).json()["items"]
        hist = await _history(client, hh, pid)
        in_hist = any(e["action"].startswith("purchase_value_") for e in hist) or any("purchase_value" in (e["before"] or {}) or "purchase_value" in (e["after"] or {})
                      for e in hist)
        return detail["purchase_value"], by_tag["purchase_value"], rows[0]["purchase_value"], in_hist

    assert await seen(h) == ("946.10", "946.10", "946.10", True)          # Admin: every value
    reader = await _user(client, h, ["inventory:read"])
    assert await seen(reader) == (None, None, None, False)
    costs = await _user(client, h, ["inventory:read", "sale:view_cost"])
    assert await seen(costs) == ("946.10", "946.10", "946.10", True)
    # The selling price is not internal cost: every inventory reader sees it.
    assert (await client.get(f"/api/inventory/{pid}", headers=reader)).json()["sale_price"] == "0.00"
