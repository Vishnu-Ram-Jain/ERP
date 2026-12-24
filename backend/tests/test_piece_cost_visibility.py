"""A Piece item's purchase price is its cost (owner 2026-12-24).

Without sale:view_cost the Purchase Piece Price of a Piece item, tagged or a Piece Rate Non-Tag Entry, is never sent:
not on the Inventory List (rows, exports, summary, sort order), the asset details, nor the Change History (re-rates,
edits, the Add Sale request fingerprint). A tagged Piece item's Total Amount equals that price and is hidden too. Such a
user may still enter the Purchase Value of a new Non-Tag Entry, but cannot read or change it afterwards.
"""
import pytest
from sqlalchemy import update

from app.core.database import AsyncSessionLocal
from app.modules.inventory.models import Product
from tests.test_inventory_edit import _history, _posted, _resubmit, _tag, _user
from tests.test_non_tag_piece_rate import _create, _piece_body
from tests.test_purchase_transaction_type import _ctx, _h, piece_line
from tests.test_sales import _db
from tests.test_sales_non_tag import config, post

pytestmark = pytest.mark.asyncio
LIST = "/api/inventory"
VIEWER = ["inventory:read"]


async def _tagged_piece(client, h) -> dict:
    """A Piece-line piece tagged at 250, then re-rated to 275 by a purchase amendment (history with the price)."""
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [piece_line(c, pcs=1, rate="250")])
    r = await _tag(client, h, {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 1,
                               "sale_price": "500"})
    assert r.status_code == 201, r.text
    body = _resubmit(p, reason="Dealer corrected the piece rate")
    body["items"][0]["piece_rate"] = "275"
    am = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert am.status_code == 200, am.text
    return r.json()["created"][0]


async def _row(client, h, tag) -> tuple[dict, dict]:
    r = await client.get(LIST, headers=h, params={"f_tag_number": tag, "status": "all"})
    assert r.status_code == 200, r.text
    (row,) = r.json()["items"]
    return row, r.json()["summary"]


def _no_cost_keys(entries) -> None:
    for e in entries:
        for side in (e["before"] or {}, e["after"] or {}):
            assert not {"pcs_rate", "total_amount", "purchase_value", "purchase_values", "request_hash"} & set(side), e


async def test_a_tagged_piece_hides_its_price_total_and_history(client, admin_token):
    h = _h(admin_token)
    viewer = await _user(client, h, VIEWER)
    piece = await _tagged_piece(client, h)
    tag, pid = piece["tag_number"], piece["id"]

    mine, mine_sum = await _row(client, h, tag)
    assert (mine["pcs_rate"], mine["total_amount"], mine["purchase_value"], mine_sum["total_amount"]) == (
        "275.00", "275.00", "275.00", "275.00")
    row, summary = await _row(client, viewer, tag)
    assert (row["pcs_rate"], row["total_amount"], row["purchase_value"]) == (None, None, None)
    assert row["sale_price"] == "500.00"                       # the selling price stays visible
    assert summary["total_amount"] == "0.00" and summary["count"] == 1
    for url in (f"{LIST}/{pid}", f"{LIST}/asset/{tag}"):
        d = (await client.get(url, headers=viewer)).json()
        assert (d["pcs_rate"], d["total_amount"], d["purchase_value"], d["sale_price"]) == (None, None, None, "500.00")
    full = await _history(client, h, pid)
    assert any(e["action"] == "purchase_rate_amend" for e in full)
    seen = await _history(client, viewer, pid)
    assert not any(e["action"] in ("purchase_rate_amend", "purchase_value_amend") for e in seen)
    _no_cost_keys(seen)
    assert "275" not in str(seen) and "250" not in str(seen)


async def test_a_piece_rate_entry_hides_its_price_and_never_orders_the_list(client, admin_token):
    h = _h(admin_token)
    viewer = await _user(client, h, VIEWER)
    name = f"Sort {id(h)}"
    dear = await _create(client, h, name=name, pcs=1, purchase_value="900", sale_price="1000")
    cheap = await _create(client, h, name=name, pcs=1, purchase_value="100", sale_price="1000")
    assert (dear["pcs_rate"], cheap["pcs_rate"]) == ("900.00", "100.00")
    row, _ = await _row(client, viewer, dear["tag_number"])
    # Its Total Amount is its Sale Value (not a cost): still shown.
    assert (row["pcs_rate"], row["purchase_value"], row["total_amount"]) == (None, None, "1000.00")

    async def order(headers, key, direction):
        r = await client.get(LIST, headers=headers, params={"f_name": name, "sort_by": key, "sort_dir": direction})
        assert r.status_code == 200, r.text
        return [x["id"] for x in r.json()["items"]]

    assert await order(h, "pcs_rate", "asc") == [cheap["id"], dear["id"]]
    for direction in ("asc", "desc"):
        ids = await order(viewer, "pcs_rate", direction)
        # Sorted as blanks: only the tiebreak (id) decides, never the price.
        assert ids == sorted(ids, reverse=direction == "desc")


async def test_tagged_piece_total_never_orders_the_list(client, admin_token):
    h = _h(admin_token)
    viewer = await _user(client, h, VIEWER)
    a = await _tagged_piece(client, h)                 # 275
    b = await _tagged_piece(client, h)                 # 275 too: re-rate b's price down to tell them apart
    async with AsyncSessionLocal() as s:
        await s.execute(update(Product).where(Product.id == b["id"]).values(pcs_rate=100, total_amount=100))
        name = f"Tagged sort {a['id']}"
        await s.execute(update(Product).where(Product.id.in_([a["id"], b["id"]])).values(name=name))
        await s.commit()
    for direction in ("asc", "desc"):
        r = await client.get(LIST, headers=viewer, params={"f_name": name, "sort_by": "total_amount",
                                                           "sort_dir": direction})
        assert r.status_code == 200, r.text
        ids = [x["id"] for x in r.json()["items"]]
        assert len(ids) == 2 and ids == sorted(ids, reverse=direction == "desc")


async def test_a_viewer_may_enter_but_never_read_or_change_the_purchase_value(client, admin_token):
    h = _h(admin_token)
    clerk = await _user(client, h, ["inventory:create", "inventory:read", "inventory:update", "product_meta:read"])
    r = await client.post(LIST, headers=clerk, json=await _piece_body(client, h, pcs=3, purchase_value="1000",
                                                                       sale_price="1500"))
    assert r.status_code == 201, r.text
    made = r.json()
    assert (made["purchase_value"], made["pcs_rate"], made["sale_price"]) == (None, None, "1500.00")
    stored = await _db(lambda s: s.get(Product, made["id"]))
    assert (str(stored.purchase_value), str(stored.pcs_rate)) == ("1000.00", "333.33")
    r = await client.patch(f"{LIST}/{made['id']}", headers=clerk, json={"reason": "Clerk edit", "purchase_value": "900"})
    assert r.status_code == 422 and "purchase_value" in r.json()["details"]["field_errors"]
    r = await client.patch(f"{LIST}/{made['id']}", headers=clerk, json={"reason": "Recount", "pcs": 4})
    assert r.status_code == 200 and (r.json()["pcs_rate"], r.json()["purchase_value"]) == (None, None)
    _no_cost_keys(await _history(client, clerk, made["id"]))
    full = await _history(client, h, made["id"])
    edit = next(e for e in full if e["action"] == "edit")
    assert (edit["before"]["pcs_rate"], edit["after"]["pcs_rate"]) == ("333.33", "250.00")


async def test_add_sale_entry_by_a_seller_without_cost(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        seller = await _user(client, h, ["sale:create", "inventory:create", "inventory:read", "product_meta:read"])
        r = await post(client, seller, await _piece_body(client, h, pcs=2, purchase_value="801", sale_price="1200"))
        assert r.status_code == 201, r.text
        piece = r.json()
        assert piece["purchase_value"] is None and piece["cost_visible"] is False
        d = (await client.get(f"{LIST}/{piece['product_id']}", headers=seller)).json()
        assert (d["pcs_rate"], d["purchase_value"], d["sale_price"]) == (None, None, "1200.00")
        seen = await _history(client, seller, piece["product_id"])
        assert any(e["action"] == "non_tag_from_sale" for e in seen)
        _no_cost_keys(seen)
        full = await _history(client, h, piece["product_id"])
        assert any("request_hash" in (e["after"] or {}) for e in full)
    finally:
        await config(client, h, False)
