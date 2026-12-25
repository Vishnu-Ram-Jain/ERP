"""DEF-02 / DEF-03 — money convention: two decimals, nearest paisa, ROUND_HALF_UP.

* every currency figure of a purchase (line tax, header tax, totals, hallmark tax,
  TCS, round-off, TDS, pay amount, amendment recalculations) rounds exact half-paisa
  values UP;
* money inputs with more than two decimals are normalised once (half-up) before they
  are calculated with or stored, so the stored value, the API answer, a later
  recalculation and the tagged assets all agree, and an unchanged re-save never drifts.
Weights keep their own 3-dp precision (not money).
"""
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.common.money import money
from app.core.database import engine
from tests._idem import tag_headers
from tests._nontag import nontag_refs
from tests.test_purchase_transaction_type import (
    _ctx, _create, _h, _post, _resubmit, cgst_sgst, gm_line, igst, payload, piece_line,
)

pytestmark = pytest.mark.asyncio
D = Decimal


# Purchase tax must be a Purchase-purpose row of the Tax master: IGST 3% (Purchase), or
# CGST 1.5% + SGST 1.5% (Purchase) -- see tests.test_purchase_transaction_type.igst/cgst_sgst.


# ------------------------------------------------------------------ the helper itself
@pytest.mark.parametrize("value, expected", [
    ("0.045", "0.05"), ("14.625", "14.63"), ("10.125", "10.13"), ("1.005", "1.01"), ("162.565", "162.57"),
    ("0.044", "0.04"), ("-0.125", "-0.13"), ("250", "250.00"), (0.045, "0.05"), (None, "0.00"),
])
async def test_money_rounds_half_up_to_the_paisa(value, expected):
    assert money(value) == D(expected)


# ------------------------------------------------------------------ DEF-02: exact half-paisa results
# Tax is purchase-level (calculated once, on the chosen basis); line tax no longer exists.
async def test_purchase_tax_half_paisa_rounds_up(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c, pcs=1, rate="1.50")], **igst(c)))
    it = p["items"][0]
    assert (it["tax_val"], it["total_with_tax"]) == ("0.00", "1.50")        # no line tax
    assert (p["tax_base"], p["tax_amount"], p["total_with_tax"]) == ("1.50", "0.05", "1.55")  # 3% = 0.045 -> 0.05


async def test_cgst_sgst_components_each_round_half_up(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c, pcs=1, rate="3.00")], **cgst_sgst(c)))
    # 1.5% of 3.00 = 0.045 per component -> 0.05 + 0.05
    assert [t["amount"] for t in p["tax_lines"]] == ["0.05", "0.05"]
    assert (p["tax_amount"], p["total_with_tax"]) == ("0.10", "3.10")


async def test_gm_purchase_tax_half_paisa_rounds_up_and_total_is_the_sum(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    # 10 g @ 92.5 x 100 + MC 50 = 975.00 gross; CGST 1.5% and SGST 1.5% of it = 14.625 -> 14.63 each
    line = gm_line(c, pcs=2, gross="10", touch_pct="0")
    p = await _create(client, h, payload(c, [line], **cgst_sgst(c)))
    it = p["items"][0]
    assert (it["sub_total"], it["tax_val"], it["total_with_tax"]) == ("975.00", "0.00", "975.00")
    assert (p["gross_value"], p["tax_base"], p["tax_amount"]) == ("975.00", "975.00", "29.26")
    assert [t["amount"] for t in p["tax_lines"]] == ["14.63", "14.63"]
    # Pure Wt With Mc(Value): MC 50.00 settles in money, plus the tax
    assert D(p["total_with_tax"]) == D(p["total_cost_value"]) + D(p["tax_amount"]) == D("79.26")


async def test_tds_tcs_round_off_and_net_payable(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c, pcs=10, rate="100")],
                                         tcs_collected="1.005", round_off="0.125",       # inputs -> 1.01 / 0.13
                                         tds_applicable_amt="4.50", tds_slab_pct="1"))  # 0.045 -> 0.05
    assert (p["hm_tax_value"], p["hm_tax_with_charge"]) == ("0.00", "0.00")            # Hallmark no longer used
    assert (p["tcs_collected"], p["round_off"]) == ("1.01", "0.13")
    # Total Cost 1000.00 (piece value settles in money) + 0 tax + 1.01 TCS - 0.13 round off (deducted)
    assert p["total_with_tax"] == "1000.88"
    assert (p["tds_amount"], p["pay_amount"]) == ("0.05", "1000.83")


# ------------------------------------------------------------------ DEF-03: normalised money inputs
async def test_piece_rate_with_three_decimals_is_normalised_and_never_drifts(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c, pcs=2, rate="10.125")]))
    it = p["items"][0]
    assert (it["piece_rate"], it["tot_piece_rate"], it["sub_total"]) == ("10.13", "20.26", "20.26")
    async with engine.connect() as conn:                  # stored value == answered value
        stored = (await conn.execute(text("SELECT piece_rate, tot_piece_rate FROM purchase_items WHERE id = :i"),
                                     {"i": it["id"]})).one()
    assert (money(stored[0]), money(stored[1])) == (D("10.13"), D("20.26"))
    again = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert again["items"][0]["tot_piece_rate"] == "20.26"
    for _ in range(2):                                    # unchanged re-saves never drift
        r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(again))
        assert r.status_code == 200, r.text
        again = r.json()
        assert (again["items"][0]["piece_rate"], again["items"][0]["tot_piece_rate"], again["total_with_tax"]) == \
            ("10.13", "20.26", "20.26")
    posted = await _post(client, h, p["id"])
    t = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": posted["receipt_no"], "purchase_item_id": it["id"], "quantity": 2, "sale_price": "500"})
    assert t.status_code == 201, t.text
    assets = t.json()["created"]
    assert [a["pcs_rate"] for a in assets] == ["10.13", "10.13"]
    assert sum(D(a["pcs_rate"]) for a in assets) == D("20.26")     # assets add up to the line value


async def test_every_purchase_money_input_is_normalised(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = gm_line(c, pcs=1, gross="10", mc="12.345", rate_per_gram="99.995", misc_cost="0.005")
    p = await _create(client, h, payload(c, [line], tcs_collected="0.005", tds_applicable_amt="100.005"))
    it = p["items"][0]
    assert (it["mc_value"], it["rate_per_gram"], it["misc_cost"]) == ("12.35", "100.00", "0.01")
    assert (p["tcs_collected"], p["tds_applicable_amt"]) == ("0.01", "100.01")
    assert (p["current_rate"], p["hallmark_charge"]) == ("0.00", "0.00")               # no longer used


async def test_amendment_recalculates_with_the_same_convention(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c, pcs=1, rate="2")], **igst(c))))["id"])
    body = _resubmit(p, reason="Rate per dealer bill")
    body["items"][0]["piece_rate"] = "1.504"                # -> 1.50; 3% tax 0.045 -> 0.05
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["items"][0]["piece_rate"] == "1.50"
    assert (after["tax_amount"], after["total_with_tax"]) == ("0.05", "1.55")


async def test_rate_amendment_propagates_the_normalised_rate_to_pieces(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c, pcs=2, rate="250")])))["id"])
    await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 2, "sale_price": "500"})
    body = _resubmit(p, reason="Rate per dealer bill")
    body["items"][0]["piece_rate"] = "260.555"             # -> 260.56
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assets = (await client.get(f"/api/inventory?search={p['receipt_no']}", headers=h)).json()["items"]
    assert sorted(a["pcs_rate"] for a in assets) == ["260.56", "260.56"]
    assert r.json()["items"][0]["tot_piece_rate"] == "521.12"


async def test_non_tag_money_inputs_are_normalised(client, admin_token):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={
        **await nontag_refs(client, h), "gross_wt": "2", "pcs": 2, "pcs_rate": "10.125",
        "purchase_rate": "99.995", "hm_charge": "0.25", "hm_tax_pct": "18"})
    assert r.status_code == 201, r.text
    a = r.json()
    # Pcs Rate is no longer entered (owner 2026-12-22): ignored; Total Amount = the Sale Value.
    assert (float(a["pcs_rate"]), a["purchase_rate"], float(a["total_amount"])) == (0, "100.00", 0)
    # H/M sent by an earlier client is ignored on a new direct entry (decision G)
    assert float(a["hm_with_tax"]) == 0


async def test_weights_keep_their_own_precision(client, admin_token):
    """Weights are not money: 4.5 g x 92.5% = 4.1625 g stays on the existing 3-dp rule
    (open decision CALC-016), untouched by the money fix."""
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "gross_wt": "4.5"})
    assert r.status_code == 201, r.text
    assert r.json()["pure_wt"] == "4.162"


async def test_gm_tagging_money_inputs_are_normalised_and_asset_values_consistent(client, admin_token):
    """gm receipt tagging: the Purchase MC share (from the line, owner 2026-12-12), Sale Rate
    (Sales Stage 2: what was the gm piece rate) and stone cost are taken to the nearest paisa
    (half-up), so the asset's stored values agree with each other; weights keep the 3-dp rule.
    H/M is no longer entered (decision G): values sent are ignored."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c, pcs=2, gross="20", mc="12.345")])))["id"])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "stone_cost": "1.005",
        "items": [
            {"gross_wt": "10.000", "mc": "99", "mc_type": "/gm", "sale_price": "99.995",
             "hm_charge": "10.005", "hm_tax_pct": "18", "sale_mc": "10"},
            {"gross_wt": "9.999", "mc": "5.555", "mc_type": "/pcs", "sale_price": "0.005",
             "hm_charge": "0.25", "hm_tax_pct": "18", "sale_mc": "10"},
        ]})
    assert r.status_code == 201, r.text
    a, b = [(await client.get(f"/api/inventory/{x['id']}", headers=h)).json() for x in r.json()["created"]]
    # The line's MC 12.345 flat is stored as 12.35. Piece 1: 12.35 x 10 / 20 = 6.175 -> 6.18 (half-up);
    # Sale Rate 99.995 -> 100.00 = total; no Piece Rate; no H/M.
    assert (a["mc"], a["mc_type"], a["net_mc"], a["hm_charge"], a["hm_with_tax"], a["sale_price"], a["total_amount"],
            a["stone_cost"], a["pcs_rate"]) == ("6.18", "/pcs", "6.18", "0.00", "0.00", "100.00", "100.00", "1.01", "0.00")
    # Piece 2: 12.35 x 9.999 / 20 = 6.17438 -> 6.17; rate 0.005 -> 0.01
    assert (b["mc"], b["net_mc"], b["hm_charge"], b["sale_price"], b["total_amount"]) == ("6.17", "6.17", "0.00", "0.01", "0.01")
    assert (b["gross_wt"], b["net_wt"], b["pure_wt"]) == ("9.999", "9.999", "9.249")   # 9.999 x 92.5% = 9.249075
    for x in (a, b):                                       # internal consistency
        assert D(x["total_amount"]) == D(x["sale_price"])
