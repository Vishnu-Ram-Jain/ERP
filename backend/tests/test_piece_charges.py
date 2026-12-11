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
from tests._nontag import nontag_refs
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


async def test_sale_pricing_uses_the_sale_wastage_not_the_purchase_one(client, admin_token):
    from tests.test_sales import bill, customer, saved
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = {**gm_line(c, pcs=1, gross="6", mc="15", mc_units="gm", wastage="5", wst_type="%"), "_c": c}
    (pid,) = await _tagged(client, h, line, [{"gross_wt": "6", "sale_mc": "15", "sale_mc_type": "/gm"}])
    sold = await saved(client, h, bill(await customer(client, h), [pid],
                                       payments=[{"mode": "Cash", "amount": "1"}]))
    item = sold["items"][0]
    # Silver 185 x 92.5 % = 171.13; no sale wastage: 6 x 171.13 = 1,026.78 + MC 90 = 1,116.78.
    assert (D(item["wastage_wt"]), D(item["metal_value"]), D(item["sale_value"])) == (
        D("0"), D("1026.78"), D("1116.78"))


async def test_a_direct_entry_has_its_own_sale_charges(client, admin_token):
    h = _h(admin_token)
    refs = await nontag_refs(client, h)
    r = await client.post("/api/inventory", headers=h, json={
        **refs, "name": "Direct", "gross_wt": "10", "mc_type": "/gm", "mc": "5", "sale_mc": "12",
        "sale_mc_type": "/pcs", "sale_wastage": "2", "sale_wastage_type": "%"})
    assert r.status_code == 201, r.text
    s = await _stored(r.json()["id"])
    assert (s.sale_mc_type, s.net_sale_mc, s.sale_wastage, s.sale_wastage_type) == ("/pcs", D("12.00"), D("2.000"), "%")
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
