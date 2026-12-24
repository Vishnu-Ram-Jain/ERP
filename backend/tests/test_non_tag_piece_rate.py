"""Piece Rate Non-Tag Entry (owner 2026-12-24).

Weight stays the default. A Piece Rate entry (transaction_type "piece") has a typed Purchase Value and Sale Value, each
the total of the whole entry (all its Pcs), stored exactly; the Purchase Piece Price (Purchase Value / Pcs, to the
paisa) is derived for display only. Weight, purity, silver rate, wastage and MC are not used, as on a Piece item tagged
from a purchase. The entry keeps one Tag Number for all its pieces and is sold whole (no partial quantity).
Covered: single and multiple pieces, non-exact division, refusals, Non-Tag Entry from Add Sale, Asset Edit, the sale
(fixed price), Sale Edit, cancellation and Profit & Loss; a Weight entry is unchanged.
"""
from decimal import Decimal as D

import pytest

from tests._nontag import nontag_refs
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h
from tests.test_reports import dd, get
from tests.test_sales import bill, cancel, customer, saved
from tests.test_sales_edit import edit
from tests.test_sales_non_tag import config, post

pytestmark = pytest.mark.asyncio


async def _piece_body(client, h, **over) -> dict:
    refs = await nontag_refs(client, h)
    for f in ("purity_id", "sale_mc", "purchase_rate"):
        refs.pop(f)
    return {**refs, "name": "Piece NT", "transaction_type": "piece", "pcs": 1, "purchase_value": "450",
            "sale_price": "700", **over}


async def _create(client, h, **over) -> dict:
    r = await client.post("/api/inventory", headers=h, json=await _piece_body(client, h, **over))
    assert r.status_code == 201, r.text
    return r.json()


def _no_weight(p: dict) -> None:
    assert p["purity"] is None
    for f in ("gross_wt", "less_wt", "net_wt", "pure_wt", "avail_wt", "purchase_rate", "mc", "net_mc", "wastage",
              "sale_mc", "sale_wastage"):
        assert D(p[f]) == 0, f
    assert (p["mc_type"], p["wastage_type"], p["sale_mc_type"], p["sale_wastage_type"]) == ("/pcs",) * 4


@pytest.mark.parametrize("pcs, pv, sv, rate", [
    (1, "450", "700", "450.00"),
    (4, "1000", "1600", "250.00"),
    (3, "1000", "1500", "333.33"),        # 1,000 / 3 = 333.333...: the piece price rounds, the total does not
    (7, "100.01", "250", "14.29"),        # 100.01 / 7 = 14.287 (half up)
])
async def test_the_entered_totals_are_stored_exactly(client, admin_token, pcs, pv, sv, rate):
    h = _h(admin_token)
    p = await _create(client, h, pcs=pcs, purchase_value=pv, sale_price=sv,
                      # Weight fields sent by an older form are ignored, not stored.
                      gross_wt="5", purity_id=(await nontag_refs(client, h))["purity_id"], mc="10", wastage="3",
                      purchase_rate="95", sale_mc="12")
    assert p["transaction_type"] == "piece" and p["pcs"] == pcs and len(p["tag_number"]) == 8
    assert (D(p["purchase_value"]), D(p["sale_price"]), D(p["total_amount"])) == (D(pv), D(sv), D(sv))
    assert D(p["pcs_rate"]) == D(rate)
    _no_weight(p)


@pytest.mark.parametrize("over, field, words", [
    ({"purchase_value": None}, "purchase_value", "Purchase Value is required"),
    ({"purchase_value": "0"}, "purchase_value", "greater than 0"),
    ({"purchase_value": "-5"}, "purchase_value", "greater than 0"),
    ({"sale_price": "0"}, "sale_price", "Sale Value is required"),
    ({"pcs": 0}, "pcs", "at least 1"),
    ({"category_id": None}, "category_id", "Category is required"),
])
async def test_refusals(client, admin_token, over, field, words):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json=await _piece_body(client, h, **over))
    assert r.status_code == 422, r.text
    assert words in r.json()["details"]["field_errors"][field]


async def test_only_piece_is_accepted_and_weight_stays_the_default(client, admin_token):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json=await _piece_body(client, h, transaction_type="gm"))
    assert r.status_code == 422
    # A Weight entry (no transaction_type) still needs its weight and purity, and ignores a typed Purchase Value.
    weight = {**await nontag_refs(client, h), "name": "Weight NT", "gross_wt": "4.250", "mc": "12", "mc_type": "/gm",
              "wastage": "5"}
    r = await client.post("/api/inventory", headers=h, json={k: v for k, v in weight.items() if k != "purity_id"})
    assert r.status_code == 422 and "purity_id" in r.json()["details"]["field_errors"]
    r = await client.post("/api/inventory", headers=h, json={**weight, "purchase_value": "1"})
    assert r.status_code == 201, r.text
    w = r.json()
    # 4.25 g x (92.5 + 5) % = 4.144 g x 95 = 393.68; MC 12 /gm x 4.25 = 51.00.
    assert (w["transaction_type"], w["purchase_value"], w["net_mc"]) == (None, "444.68", "51.00")


async def test_add_sale_creates_the_same_piece_rate_entry(client, admin_token):
    h = _h(admin_token)
    await config(client, h, True)
    try:
        seller = await _user(client, h, ["sale:create", "inventory:create", "product_meta:read", "sale:view_cost"])
        r = await post(client, seller, await _piece_body(client, h, pcs=3, purchase_value="1000", sale_price="1500"))
        assert r.status_code == 201, r.text
        piece = r.json()
        p = (await client.get(f"/api/inventory/{piece['product_id']}", headers=h)).json()
        assert (p["transaction_type"], p["pcs"], p["purchase_value"], p["pcs_rate"], p["sale_price"]) == (
            "piece", 3, "1000.00", "333.33", "1500.00")
        _no_weight(p)
        assert piece["purchase_value"] == "1000.00"
        # Refused on the same rules.
        r = await post(client, seller, await _piece_body(client, h, purchase_value="0"))
        assert r.status_code == 422 and "purchase_value" in r.json()["details"]["field_errors"]
    finally:
        await config(client, h, False)


async def test_asset_edit(client, admin_token):
    h = _h(admin_token)
    p = await _create(client, h, pcs=3, purchase_value="1000", sale_price="1500")
    url = f"/api/inventory/{p['id']}"
    r = await client.patch(url, headers=h, json={"reason": "Recount", "pcs": 4, "purchase_value": "1001",
                                                  "sale_price": "1600"})
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["pcs"], e["purchase_value"], e["pcs_rate"], e["sale_price"], e["total_amount"]) == (
        4, "1001.00", "250.25", "1600.00", "1600.00")
    _no_weight(e)
    hist = (await client.get(f"{url}/history", headers=h)).json()
    last = next(x for x in hist if x["action"] == "edit")
    assert (last["before"]["purchase_value"], last["after"]["purchase_value"]) == ("1000.00", "1001.00")
    assert (last["before"]["pcs_rate"], last["after"]["pcs_rate"]) == ("333.33", "250.25")
    # Refused: no positive values, weight fields, a typed piece price; no change without sale:view_cost.
    for body, field in (({"purchase_value": "0"}, "purchase_value"), ({"sale_price": "0"}, "sale_price"),
                        ({"gross_wt": "5"}, "gross_wt"), ({"purity_id": (await nontag_refs(client, h))["purity_id"]},
                                                          "purity_id"),
                        ({"pcs_rate": "10"}, "pcs_rate"), ({"total_amount": "5"}, "total_amount"),
                        ({"sale_mc": "5"}, "sale_mc")):
        r = await client.patch(url, headers=h, json={"reason": "Bad edit", **body})
        assert r.status_code == 422 and field in r.json()["details"]["field_errors"], (body, r.text)
    clerk = await _user(client, h, ["inventory:read", "inventory:update"])
    r = await client.patch(url, headers=clerk, json={"reason": "Clerk edit", "purchase_value": "900"})
    assert r.status_code == 422 and "sale:view_cost" in r.json()["details"]["field_errors"]["purchase_value"]
    r = await client.patch(url, headers=clerk, json={"reason": "Clerk edit", "sale_price": "1700"})
    assert r.status_code == 200 and r.json()["purchase_value"] is None
    # A Weight direct entry still never takes a typed Purchase Value.
    weight = {**await nontag_refs(client, h), "name": "Weight NT", "gross_wt": "2", "mc": "0", "wastage": "0"}
    w = (await client.post("/api/inventory", headers=h, json=weight)).json()
    r = await client.patch(f"/api/inventory/{w['id']}", headers=h, json={"reason": "Typed cost", "purchase_value": "1"})
    assert r.status_code == 422 and "cannot be changed" in r.json()["details"]["field_errors"]["purchase_value"]


async def test_sale_edit_cancel_and_profit(client, admin_token):
    h = _h(admin_token)
    p = await _create(client, h, pcs=3, purchase_value="1000", sale_price="1500")
    buyer = await customer(client, h)
    before = await get(client, h, "profit-loss")
    s = await saved(client, h, bill(buyer, [p["id"]], silver_rate=None))
    line = s["items"][0]
    # Sold whole, at its fixed Sale Value; its cost is the exact entered total.
    assert (line["pricing"], line["sale_value"], line["purchase_value"], line["markup"]) == (
        "fixed", "1500.00", "1000.00", "500.00")
    assert (await client.get(f"/api/inventory/{p['id']}", headers=h)).json()["status"] == "sold"
    after = await get(client, h, "profit-loss")
    assert dd(after, before, "known_bills", "known_cost") == (1, D("1000"))
    assert dd(after, before, "gross_profit")[0] == D(s["taxable_value"]) - D("1000")
    # Sale Edit: a new Sale Value for this sale only; the asset keeps its own.
    r = await edit(client, h, s, reprice=[{"product_id": p["id"], "sale_value": "1450"}], settlement="credit")
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["items"][0]["sale_value"], e["items"][0]["purchase_value"], e["items"][0]["markup"]) == (
        "1450.00", "1000.00", "450.00")
    a = (await client.get(f"/api/inventory/{p['id']}", headers=h)).json()
    assert (a["sale_price"], a["purchase_value"], a["pcs"]) == ("1500.00", "1000.00", 3)
    # Cancelled: back in stock with the same figures; out of Profit & Loss.
    r = await cancel(client, h, s["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    a = (await client.get(f"/api/inventory/{p['id']}", headers=h)).json()
    assert (a["status"], a["sale_price"], a["purchase_value"], a["pcs"], a["pcs_rate"]) == (
        "in_stock", "1500.00", "1000.00", 3, "333.33")
    later = await get(client, h, "profit-loss")
    assert dd(later, before, "known_bills", "known_cost") == (0, D("0"))
