"""Purchase and sale charges of a piece (owner 2026-12-12, decisions D, E and G).

D: a tagged piece takes its Purchase MC, MC Type, Wastage and Wst Type from its purchase line
   (a whole-line amount shared by weight); they are never typed and cannot be edited.
E: Sale MC has its own Sale MC Type (/gm, /pcs, %), and Sale Wastage its own type; they price
   the piece at sale.
G: H/M Charge and H/M Tax are no longer entered.
"""
from decimal import Decimal

import pytest

from app.modules.inventory import charges
from tests._hsn import code_id
from tests._nontag import nontag_refs
from tests._unique import uniq
from tests.test_inventory_edit import _edit
from tests.test_purchase_transaction_type import _ctx, _h, gm_line
from tests.test_tagging_phase3 import _body, _posted, _stored, _tag

pytestmark = pytest.mark.asyncio
D = Decimal


async def _tagged(client, h, line, items):
    c = line.pop("_c")
    p = await _posted(client, h, c, [line])
    r = await _tag(client, h, _body(p, items))
    assert r.status_code == 201, r.text
    return [x["id"] for x in r.json()["created"]]


async def test_flat_line_charges_are_shared_by_weight_and_typed_values_are_ignored(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=2, gross="10", mc="200", mc_units="flat", wastage="0.5", wst_type="flat"), "_c": c}
    ids = await _tagged(client, h, line, [
        {"gross_wt": "6", "mc": "999", "mc_type": "/gm", "wastage": "9", "wastage_type": "%", "sale_mc": "15"},
        {"gross_wt": "4", "sale_mc": "15"}])
    a, b = await _stored(ids[0]), await _stored(ids[1])
    assert (a.mc, a.mc_type, a.net_mc) == (D("120.00"), "/pcs", D("120.00"))
    assert (b.mc, b.mc_type, b.net_mc) == (D("80.00"), "/pcs", D("80.00"))
    assert (a.wastage, a.wastage_type) == (D("0.300"), "/pcs")
    assert (b.wastage, b.wastage_type) == (D("0.200"), "/pcs")


async def test_per_gram_and_percent_line_charges_are_copied(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=1, gross="6", mc="15", mc_units="gm", wastage="5", wst_type="%"), "_c": c}
    (pid,) = await _tagged(client, h, line, [{"gross_wt": "6", "sale_mc": "20", "sale_mc_type": "%",
                                             "sale_wastage": "0.25", "sale_wastage_type": "/pcs"}])
    s = await _stored(pid)
    assert (s.mc, s.mc_type, s.net_mc, s.wastage, s.wastage_type) == (D("15.00"), "/gm", D("90.00"), D("5.000"), "%")
    assert (s.sale_mc, s.sale_mc_type, s.sale_wastage, s.sale_wastage_type) == (D("20.00"), "%", D("0.250"), "/pcs")
    assert s.net_sale_mc == 0                   # % of the metal value at sale: unknown before it
    assert (s.hm_charge, s.hm_tax_pct, s.hm_with_tax) == (0, 0, 0)
    detail = (await client.get(f"/api/inventory/{pid}", headers=h)).json()
    assert (detail["sale_mc_type"], detail["sale_wastage"], detail["sale_wastage_type"]) == ("%", "0.250", "/pcs")


async def test_an_earlier_client_without_a_sale_mc_type_keeps_its_mc_type(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=1, gross="6"), "_c": c}
    (pid,) = await _tagged(client, h, line, [{"gross_wt": "6", "mc_type": "/pcs", "sale_mc": "40",
                                             "hm_charge": "50", "hm_tax_pct": "18"}])
    s = await _stored(pid)
    assert (s.sale_mc_type, s.net_sale_mc) == ("/pcs", D("40.00"))
    assert s.hm_charge == 0                     # no longer entered (decision G)


async def test_edit_purchase_charges_are_locked_sale_charges_are_not(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=2, gross="10", mc="200", mc_units="flat"), "_c": c}
    (pid,) = await _tagged(client, h, line, [{"gross_wt": "6", "sale_mc": "15"}])
    for field, value in (("mc", "50"), ("mc_type", "/gm"), ("wastage", "2"), ("wastage_type", "/gm"),
                         ("hm_charge", "30"), ("hm_tax_pct", "3")):
        r = await _edit(client, h, pid, **{field: value})
        assert r.status_code == 422 and field in r.json()["details"]["field_errors"], (field, r.text)
    # The same value is ignored.
    assert (await _edit(client, h, pid, mc="120", sale_mc="16")).status_code == 200
    r = await _edit(client, h, pid, sale_mc="10", sale_mc_type="%", sale_wastage="3", sale_wastage_type="/gm")
    assert r.status_code == 200, r.text
    s = await _stored(pid)
    assert (s.sale_mc, s.sale_mc_type, s.net_sale_mc, s.sale_wastage, s.sale_wastage_type) == (
        D("10.00"), "%", 0, D("3.000"), "/gm")
    # A new Gross Wt takes the purchase charges from the line again: 200 x 5 / 10 = 100.
    assert (await _edit(client, h, pid, gross_wt="5")).status_code == 200
    s = await _stored(pid)
    assert (s.mc, s.net_mc, s.mc_type) == (D("100.00"), D("100.00"), "/pcs")
    hist = (await client.get(f"/api/inventory/{pid}/history", headers=h)).json()
    last_edit = [e for e in hist if e["action"] == "edit"][-1]
    assert (last_edit["before"]["mc"], last_edit["after"]["mc"]) == ("120.00", "100.00")


async def test_sale_pricing_adds_a_percent_purchase_wastage_as_purity_points(client, admin_token):
    """ERP-DEV-068 (owner 2026-12-12; supersedes "the purchase wastage takes no part in the sale price"):
    a % purchase wastage adds purity points; it is never extra weight."""
    from tests.test_sales import bill, customer, saved
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=1, gross="6", mc="15", mc_units="gm", wastage="5", wst_type="%"), "_c": c}
    (pid,) = await _tagged(client, h, line, [{"gross_wt": "6", "sale_mc": "15", "sale_mc_type": "/gm"}])
    sold = await saved(client, h, bill(await customer(client, h), [pid],
                                       payments=[{"mode": "Cash", "amount": "1"}]))
    item = sold["items"][0]
    # Points 92.5 + purchase 5 % = 97.5; Silver 185 x 97.5 % = 180.38; no sale wastage, no weight
    # added: 6 x 180.38 = 1,082.28 + MC 90 = 1,172.28.
    assert (D(item["wastage_wt"]), D(item["line_rate"]), D(item["pricing_purity"]), D(item["metal_value"]),
            D(item["sale_value"])) == (D("0"), D("180.38"), D("97.5"), D("1082.28"), D("1172.28"))


async def test_a_direct_entry_has_its_own_sale_charges(client, admin_token):
    h = _h(admin_token)
    refs = await nontag_refs(client, h)
    r = await client.post("/api/inventory", headers=h, json={
        **refs, "name": "Direct", "gross_wt": "10", "mc_type": "/gm", "mc": "5", "sale_mc": "12",
        "sale_mc_type": "/pcs", "sale_wastage": "2", "sale_wastage_type": "%"})
    assert r.status_code == 201, r.text
    s = await _stored(r.json()["id"])
    # One MC Type for the purchase and the sale MC on a new Non-Tag Entry (owner 2026-12-22):
    # the Sale MC follows the MC Type /gm (12 x 10 g); a separate Sale MC Type is not kept.
    assert (s.sale_mc_type, s.net_sale_mc, s.sale_wastage, s.sale_wastage_type) == ("/gm", D("120.00"), D("2.000"), "%")
    bad = await client.post("/api/inventory", headers=h, json={
        **refs, "name": "Direct", "gross_wt": "10", "sale_mc": "12", "sale_mc_type": "/kg"})
    assert bad.status_code == 422 and "sale_mc_type" in bad.json()["details"]["field_errors"]


async def test_charge_rules():
    class L:
        gross_wt, mc_units, mc_value, mc_amt, wst_type, wastage, tot_wst = D("10"), "flat", D("0"), D("200"), "flat", D("0.5"), D("0.5")
    out = charges.purchase_charges(L, D("3.333"))
    assert (out["mc"], out["wastage"]) == (D("66.66"), D("0.167"))
    assert charges.wastage_grams(D("5"), "%", D("6")) == D("0.300")
    assert charges.wastage_grams(D("0.1"), "/gm", D("6")) == D("0.600")
    assert charges.sale_mc_amount(D("15"), "/gm", D("6")) == D("90.00")
    assert charges.sale_mc_amount(D("10"), "%", D("6")) == 0


# ------------------------------------------------------------------ ERP-DEV-066 automatic Sale Wastage
@pytest.mark.parametrize("ptype, purity, wst, wst_type, expected", [
    ("Silver Articles", "70", "10", "%", (D("20.000"), "%")),       # the owner's example
    ("silver articles", "80", "10", "%", (D("10.000"), "%")),
    ("Silver Articles", "92.5", "10", "%", (D("0.000"), "%")),      # purity + wastage >= 100: 0
    ("Silver Articles", "80", "0", "%", (D("0"), "%")),             # no purchase wastage: no default
    ("Silver Articles", "80", "0.5", "/gm", (D("0"), "/gm")),       # /gm: type only, no formula
    ("Silver Articles", "80", "2", "/pcs", (D("0"), "/pcs")),
    ("Silver", "80", "10", "%", (D("0"), "%")),                     # other Product Types unchanged
    (None, "80", "10", "%", (D("0"), "%")),
])
async def test_default_sale_wastage(ptype, purity, wst, wst_type, expected):
    assert charges.default_sale_wastage(ptype, D(purity), D(wst), wst_type) == expected


async def _articles_ctx(client, h):
    import uuid
    c = await _ctx(client, h)
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    run = uniq(5).upper()
    cat = (await client.post("/api/product-categories", headers=h,
                             json={"name": f"SA Cat {run}", "product_type_id": types["Silver Articles"], "hsn_id": await code_id(client, h)})).json()["id"]
    sub = (await client.post("/api/product-subcategories", headers=h, json={
        "name": f"SA Sub {run}", "category_id": cat, "product_type_id": types["Silver Articles"],
        "tag_prefix": "SAS"})).json()["id"]
    return {**c, "silver": types["Silver Articles"], "cat": cat, "sub": sub}


async def test_silver_articles_get_the_automatic_sale_wastage_unless_entered(client, admin_token):
    h = _h(admin_token)
    c = await _articles_ctx(client, h)
    line = {**gm_line(c, pcs=3, gross="15", purity="80", touch_pct="80", wastage="10", wst_type="%"), "_c": c}
    ids = await _tagged(client, h, line, [
        {"gross_wt": "5", "sale_mc": "10"},                                          # default
        {"gross_wt": "5", "sale_mc": "10", "sale_wastage": "4", "sale_wastage_type": "/pcs"},  # entered
        {"gross_wt": "5", "sale_mc": "10", "sale_wastage": "0"}])                    # entered 0 is kept
    a, b, z = [await _stored(i) for i in ids]
    assert (a.sale_wastage, a.sale_wastage_type) == (D("10.000"), "%")
    assert (b.sale_wastage, b.sale_wastage_type) == (D("4.000"), "/pcs")
    assert (z.sale_wastage, z.sale_wastage_type) == (D("0.000"), "%")
    # Purchase Value, purity and pure weight are not touched by the sale default.
    assert a.pure_wt == D("4.000") and a.wastage == D("10.000")


async def test_other_product_types_keep_zero_sale_wastage_by_default(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=1, gross="5", wastage="5", wst_type="%"), "_c": c}
    (pid,) = await _tagged(client, h, line, [{"gross_wt": "5", "sale_mc": "10"}])
    s = await _stored(pid)
    assert (s.sale_wastage, s.sale_wastage_type) == (D("0.000"), "%")
