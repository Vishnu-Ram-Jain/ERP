"""Purchase settlement rules (owner decisions, 2026-12-04).

* Tax is purchase-level only (Tax Details): basis "Whole Purchase" (metal value + other
  charges) or "Other Charges Only" (metal value excluded); type IGST (one IGST row) or
  CGST + SGST (one CGST and one SGST row, each rounded to the paisa). Calculated once;
  line-level tax is refused.
* Txn Adjust Type settlement: Pure Wt (refuses other charges), Pure Wt With Mc(Value)
  (charges in money), Pure Wt With Charges As Wt (charges / that line's Rate/Grm, 3 dp
  ROUND_HALF_UP; refuses Piece lines), Bill Value (full value, no tax), Bill Value With
  Tax (full value + mandatory purchase tax). Blank cannot post.
* Hallmark Charge, H/M Tax and Current Rate take no part; Round Off only with a
  monetary settlement; every Summary figure is separate and nothing is counted twice.
* Weights: 3 dp ROUND_HALF_UP, identical on screen, in the database and in the ledger.
* Historical purchases (calc_version NULL) keep their original calculation.
"""
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests.test_purchase_transaction_type import (
    _create, _ctx, _h, _post, _resubmit, cgst_sgst, gm_line, igst, payload, piece_line,
)

pytestmark = pytest.mark.asyncio
D = Decimal
MCV, CAW, PW = "Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt", "Pure Wt"
BV, BVT = "Bill Value", "Bill Value With Tax"


async def _post_err(client, h, pid):
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 422, r.text
    return r.json()["message"]


async def _ledger_rows(pid):
    async with engine.connect() as conn:
        return (await conn.execute(text(
            "SELECT COUNT(*) FROM dealer_ledger_entries WHERE source_type='purchase' AND source_id=:i"),
            {"i": pid})).scalar_one()


def _line_for(c, *, gross="100", rate="161", mc="300", misc="100", **kw):
    """The owner's example: 100 g @ 92.5 -> pure 92.500; charges 300 + 100 = 400."""
    return gm_line(c, pcs=1, gross=gross, mc=mc, rate_per_gram=rate, misc_cost=misc, **kw)


# ====================================================================== purchase-level tax
async def test_tax_on_whole_purchase_igst(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c), piece_line(c)], txn_adjust_type=BVT, **igst(c)))
    assert [it["tax_val"] for it in p["items"]] == ["0.00", "0.00"]        # no line tax
    assert (p["gross_value"], p["tax_base"]) == ("1975.00", "1975.00")     # metal 925 + charges 1050
    assert p["tax_amount"] == "59.25"                                       # 3% once
    assert [(t["tax_type"], t["amount"]) for t in p["tax_lines"]] == [("IGST", "59.25")]
    assert (p["total_cost_value"], p["total_with_tax"], p["pay_amount"]) == ("1975.00", "2034.25", "2034.25")
    await _post(client, h, p["id"])


async def test_tax_only_on_other_charges_excludes_metal_and_piece_value(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c), piece_line(c)], txn_adjust_type=BVT,
                                         **igst(c, "Other Charges Only")))
    # Metal 925 + Piece Value 1000 + Other Charges (MC) 50 = Gross 1975
    assert (p["metal_value"], p["tot_piece_rate"], p["other_charges"], p["gross_value"]) == \
        ("925.00", "1000.00", "50.00", "1975.00")
    assert (p["tax_base"], p["tax_amount"]) == ("50.00", "1.50")           # 3% of the charges only
    assert p["total_with_tax"] == "1976.50"                                 # 1975.00 + 1.50
    whole = await _create(client, h, payload(c, [gm_line(c), piece_line(c)], txn_adjust_type=BVT, **igst(c)))
    assert (whole["tax_base"], whole["tax_amount"]) == ("1975.00", "59.25")  # everything is taxed


async def test_cgst_plus_sgst_rounds_each_component_once(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c), piece_line(c)], txn_adjust_type=BVT, **cgst_sgst(c)))
    # 1.5% of 1975.00 = 29.625 -> 29.63 each (ROUND_HALF_UP), so 59.26 in all.
    assert [(t["tax_type"], t["rate"], t["amount"]) for t in p["tax_lines"]] == [
        ("CGST", "1.500", "29.63"), ("SGST", "1.500", "29.63")]
    assert (p["tax_amount"], p["total_with_tax"]) == ("59.26", "2034.26")
    assert sum(D(t["amount"]) for t in p["tax_lines"]) == D(p["tax_amount"])


@pytest.mark.parametrize("hdr,needle", [
    (lambda c: {"tax_basis": "Whole Purchase", "tax_type": "IGST", "tax_detail_id": c["cgst"]},
     "Tax Details must be a IGST tax"),
    (lambda c: {"tax_basis": "Whole Purchase", "tax_type": "CGST + SGST", "tax_detail_id": c["sgst"],
                "tax_detail_sgst_id": c["sgst"]}, "Tax Details must be a CGST tax"),
    (lambda c: {"tax_basis": "Whole Purchase", "tax_type": "CGST + SGST", "tax_detail_id": c["cgst"],
                "tax_detail_sgst_id": c["tax"]}, "Tax Details (SGST) must be an SGST tax"),
    (lambda c: {"tax_basis": "Whole Purchase", "tax_type": "IGST", "tax_detail_id": c["tax"],
                "tax_detail_sgst_id": c["sgst"]}, "An SGST tax applies only to CGST + SGST"),
    (lambda c: {"tax_detail_id": c["tax"]}, "Choose the Tax Type"),
])
async def test_tax_rows_must_match_the_tax_type(client, admin_token, hdr, needle):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **hdr(c)))
    assert r.status_code == 422 and needle in r.json()["message"], r.text


async def test_unknown_tax_basis_or_type_is_rejected(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    for hdr in ({"tax_basis": "Metal Only"}, {"tax_type": "VAT"}):
        r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **hdr))
        assert r.status_code == 422, r.text


async def test_incomplete_tax_is_a_draft_only(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], tax_basis="Whole Purchase"))
    assert (p["tax_base"], p["tax_amount"]) == ("975.00", "0.00")          # nothing taxed until complete
    assert "Tax Details are incomplete" in await _post_err(client, h, p["id"])


async def test_line_level_tax_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c, tax_id=c["tax"])]))
    assert r.status_code == 422
    assert "Row 1: line Tax is no longer used" in r.json()["message"]


async def test_bill_value_with_tax_requires_tax_details(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], txn_adjust_type=BVT))
    assert "Bill Value With Tax requires Tax Details" in await _post_err(client, h, p["id"])
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, **igst(c)))
    assert r.status_code == 200, r.text
    posted = await _post(client, h, p["id"])
    assert (posted["tax_amount"], posted["total_with_tax"]) == ("29.25", "1004.25")


async def test_bill_value_does_not_carry_purchase_tax(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], txn_adjust_type=BV, **igst(c)))
    assert "Bill Value does not carry purchase tax" in await _post_err(client, h, p["id"])


# ====================================================================== adjust types
async def test_pure_wt_refuses_other_charges(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c, misc_cost="12.50")], txn_adjust_type=PW))
    msg = await _post_err(client, h, p["id"])
    assert "Pure Wt settles metal only" in msg and "MC Value 50.00" in msg and "Misc Cost 12.50" in msg
    assert MCV in msg and CAW in msg
    # Piece Value is named as such (not a charge) and never silently dropped; Charges as Wt
    # is not suggested because it cannot take a Piece line.
    piece = await _create(client, h, payload(c, [gm_line(c, mc="0"), piece_line(c)], txn_adjust_type=PW))
    msg = await _post_err(client, h, piece["id"])
    assert "Piece Value 1000.00" in msg and "MC Value" not in msg and MCV in msg and CAW not in msg
    ok = await _create(client, h, payload(c, [gm_line(c, mc="0")], txn_adjust_type=PW))
    posted = await _post(client, h, ok["id"])
    assert (posted["settle_pure_wt"], posted["total_cost_value"], posted["total_with_tax"]) == \
        ("9.250", "0.00", "0.00")


async def test_pure_wt_with_mc_value_keeps_charges_as_money(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c, misc_cost="20")], txn_adjust_type=MCV))
    # Charges: MC 50 + Misc 20 = 70, kept in money; never converted.
    assert (p["other_charges"], p["total_cost_value"], p["charges_wt"]) == ("70.00", "70.00", "0.000")
    assert p["items"][0]["charges_wt"] == "0.000"
    assert (p["settle_pure_wt"], p["pure_wt"]) == ("9.250", "9.250")
    assert p["total_with_tax"] == "70.00"
    await _post(client, h, p["id"])


async def test_pure_wt_with_mc_value_settles_piece_value_in_money_separately(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c, misc_cost="20"), piece_line(c)], txn_adjust_type=MCV))
    # Piece Value 1000 is identified on its own (not MC, not Other Charges) and paid in money
    # together with the charges (MC 50 + Misc 20).
    assert (p["mc_amt"], p["misc_cost"], p["tot_piece_rate"], p["other_charges"]) == \
        ("50.00", "20.00", "1000.00", "70.00")
    assert (p["total_cost_value"], p["settle_pure_wt"]) == ("1070.00", "9.250")
    assert p["gross_value"] == "1995.00"                                    # 925 + 1000 + 70
    await _post(client, h, p["id"])


async def test_stone_cost_is_refused_on_new_purchases(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    for line in (gm_line(c, stone_cost="12.50"), piece_line(c, stone_cost="5")):
        r = await client.post("/api/purchases", headers=h, json=payload(c, [line]))
        assert r.status_code == 422 and "Row 1: Stone Cost is no longer used for new purchases" in r.text, r.text
    p = await _create(client, h, payload(c, [gm_line(c)]))
    body = _resubmit(p)
    body["items"][0]["stone_cost"] = "1"
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 422 and "Stone Cost is no longer used" in r.text
    assert (p["stone_cost"], p["items"][0]["stone_cost"]) == ("0.00", "0.00")


async def test_charges_as_weight_owner_example(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [_line_for(c)], txn_adjust_type=CAW))
    it = p["items"][0]
    assert (it["pure_wt"], it["rate_per_gram"], it["charges_wt"]) == ("92.500", "161.00", "2.484")  # 400 / 161
    assert (p["charges_wt"], p["settle_pure_wt"]) == ("2.484", "94.984")
    assert (p["total_cost_value"], p["total_with_tax"], p["pay_amount"]) == ("0.00", "0.00", "0.00")
    await _post(client, h, p["id"])


async def test_charges_as_weight_uses_each_lines_own_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [
        _line_for(c),                                              # 400 / 161 = 2.48447 -> 2.484
        _line_for(c, gross="10", rate="150", mc="100", misc="0"),  # 100 / 150 = 0.66667 -> 0.667
    ], txn_adjust_type=CAW))
    assert [it["charges_wt"] for it in p["items"]] == ["2.484", "0.667"]
    assert p["charges_wt"] == "3.151"                       # per line then summed, never an average rate
    assert p["settle_pure_wt"] == "104.901"                 # 92.500 + 9.250 + 3.151


@pytest.mark.parametrize("mc,expected", [("1", "0.001"), ("5", "0.003"), ("3", "0.002")])
async def test_charges_weight_rounds_half_up_to_three_decimals(client, admin_token, mc, expected):
    """1/2000 = 0.0005 -> 0.001 and 5/2000 = 0.0025 -> 0.003 (ROUND_HALF_UP, not half-even);
    3/2000 = 0.0015 -> 0.002."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [_line_for(c, gross="1", rate="2000", mc=mc, misc="0")],
                                         txn_adjust_type=CAW))
    assert p["items"][0]["charges_wt"] == expected


async def test_charges_as_weight_refuses_piece_lines_before_anything_is_created(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [_line_for(c), piece_line(c)], txn_adjust_type=CAW))
    assert p["items"][1]["charges_wt"] == "0.000"            # a Piece line is never converted
    msg = await _post_err(client, h, p["id"])
    assert "cannot include Piece lines (line 2)" in msg and "no Rate/Grm" in msg
    now = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (now["status"], now["receipt_no"]) == ("draft", None)
    assert await _ledger_rows(p["id"]) == 0


async def test_charges_as_weight_needs_a_positive_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [_line_for(c, rate="0")], txn_adjust_type=CAW))
    assert "Line 1: Rate/Grm is required on a weight line" in await _post_err(client, h, p["id"])
    # Since ERP-DEV-009 every weight line needs a Rate/Grm, even with no charges to convert.
    no_charges = await _create(client, h, payload(c, [_line_for(c, rate="0", mc="0", misc="0")],
                                                  txn_adjust_type=CAW))
    assert "Line 1: Rate/Grm is required on a weight line" in await _post_err(client, h, no_charges["id"])


async def test_charges_as_weight_keeps_tax_separate_in_money(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [_line_for(c)], txn_adjust_type=CAW, **igst(c, "Other Charges Only")))
    assert (p["charges_wt"], p["settle_pure_wt"]) == ("2.484", "94.984")   # tax is not converted
    assert (p["tax_base"], p["tax_amount"], p["total_with_tax"]) == ("400.00", "12.00", "12.00")


@pytest.mark.parametrize("txn,adj,metal,money", [
    ("Metal", PW, "9.250", "0.00"), ("Metal", MCV, "9.250", "50.00"), ("Metal", CAW, "9.750", "0.00"),
    ("Metal", BV, "0.000", "975.00"), ("Value", BV, "0.000", "975.00"),
])
async def test_settlement_by_adjust_type(client, admin_token, txn, adj, metal, money):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = gm_line(c, mc="0") if adj == PW else gm_line(c)
    p = await _create(client, h, payload(c, [line], txn_type=txn, txn_adjust_type=adj))
    assert (p["settle_pure_wt"], p["total_cost_value"]) == (metal, money)
    await _post(client, h, p["id"])


async def test_blank_adjust_type_is_draft_only(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], txn_adjust_type=""))
    assert (p["settle_pure_wt"], p["total_cost_value"]) == ("0.000", "0.00")
    assert "Txn Adjust Type is required to post" in await _post_err(client, h, p["id"])


# ====================================================================== removed inputs, round off
@pytest.mark.parametrize("field,label", [
    ("hallmark_charge", "Hallmark Charge"), ("hm_tax_pct", "H/M Tax (%)"), ("current_rate", "Current Rate"),
])
async def test_hallmark_and_current_rate_are_refused(client, admin_token, field, label):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **{field: "10"}))
    assert r.status_code == 422 and f"{label} is no longer used" in r.json()["message"]


async def test_all_four_hallmark_fields_take_no_part_in_new_purchases(client, admin_token):
    """Hallmark Charge, H/M Tax (%), H/M Tax Value and H/M Tax with Charge: refused or
    ignored on create, draft edit and amendment; always 0 in the answer and in the
    database; never part of any settlement figure."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    # The two derived fields are not inputs: sending them changes nothing.
    p = await _create(client, h, payload(c, [gm_line(c)], hm_tax_value="99", hm_tax_with_charge="199"))
    assert [D(p[f]) for f in ("hallmark_charge", "hm_tax_pct", "hm_tax_value", "hm_tax_with_charge")] == [0, 0, 0, 0]
    assert p["total_with_tax"] == "50.00"                      # MC only: nothing from Hallmark
    for f in ("hallmark_charge", "hm_tax_pct"):                # the two inputs are refused ...
        r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, **{f: "5"}))
        assert r.status_code == 422 and "is no longer used" in r.text, r.text
    posted = await _post(client, h, p["id"])
    for f in ("hallmark_charge", "hm_tax_pct"):                # ... on amendment too
        r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                             json=_resubmit(posted, reason="Add hallmark", **{f: "5"}))
        assert r.status_code == 422 and "is no longer used" in r.text, r.text
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=_resubmit(
        posted, reason="Derived hallmark", hm_tax_value="7", hm_tax_with_charge="17", remark="x"))
    assert r.status_code == 200, r.text
    assert (r.json()["hm_tax_value"], r.json()["hm_tax_with_charge"], r.json()["total_with_tax"]) ==         ("0.00", "0.00", "50.00")
    async with engine.connect() as conn:
        row = (await conn.execute(text(
            "SELECT hallmark_charge, hm_tax_pct, hm_tax_value, hm_tax_with_charge FROM purchases WHERE id=:i"),
            {"i": p["id"]})).one()
    assert [D(str(v)) for v in row] == [0, 0, 0, 0]


async def test_bill_value_section_takes_no_part(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    base = await _create(client, h, payload(c, [gm_line(c)]))
    other = await _create(client, h, payload(c, [gm_line(c)], bill_value_by="Pure Weight",
                                             hallmark_charge="0", hm_tax_pct="0", current_rate="0"))
    for f in ("total_cost_value", "settle_pure_wt", "tax_amount", "total_with_tax", "pay_amount"):
        assert base[f] == other[f], f
    assert (other["bill_value_by"], other["bill_value"], other["hm_tax_with_charge"]) == ("", "0.00", "0.00")


async def test_round_off_needs_a_monetary_settlement(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    metal_only = await _create(client, h, payload(c, [_line_for(c)], txn_adjust_type=CAW, round_off="0.40"))
    assert "Round Off applies only when the purchase has a monetary settlement" in \
        await _post_err(client, h, metal_only["id"])
    # The same purchase with tax has money to settle: Round Off is applied once.
    taxed = await _create(client, h, payload(c, [_line_for(c)], txn_adjust_type=CAW, round_off="0.40",
                                             **igst(c, "Other Charges Only")))
    assert (taxed["tax_amount"], taxed["round_off"], taxed["total_with_tax"]) == ("12.00", "0.40", "11.60")
    await _post(client, h, taxed["id"])
    mc = await _create(client, h, payload(c, [gm_line(c)], round_off="0.25"))     # deducted
    assert (mc["total_cost_value"], mc["total_with_tax"]) == ("50.00", "49.75")
    await _post(client, h, mc["id"])


async def test_summary_figures_are_separate_and_counted_once(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(
        c, [gm_line(c), piece_line(c)], txn_adjust_type=MCV, tcs_collected="10", round_off="0.50",
        tds_applicable_amt="1000", tds_slab_pct="1", **igst(c, "Other Charges Only")))
    got = {f: p[f] for f in ("pure_wt", "settle_pure_wt", "charges_wt", "metal_value", "mc_amt",
                             "tot_piece_rate", "misc_cost", "other_charges",
                             "gross_value", "total_cost_value", "tax_base", "tax_amount", "tcs_collected",
                             "round_off", "total_with_tax", "tds_amount", "pay_amount")}
    assert got == {
        "pure_wt": "9.250", "settle_pure_wt": "9.250", "charges_wt": "0.000",
        "metal_value": "925.00", "mc_amt": "50.00", "tot_piece_rate": "1000.00", "misc_cost": "0.00",
        "other_charges": "50.00",                      # MC + Misc (+ Stone): Piece Value excluded
        "gross_value": "1975.00",                      # 925 + 1000 + 50
        "total_cost_value": "1050.00",                 # Piece Value 1000 + charges 50 (money part)
        "tax_base": "50.00", "tax_amount": "1.50",     # once, on the charges only
        "tcs_collected": "10.00", "round_off": "0.50",
        "total_with_tax": "1061.00",                   # 1050 + 1.50 + 10 - 0.50 (Round Off is deducted)
        "tds_amount": "10.00", "pay_amount": "1051.00",  # Net Payable
    }
    assert D(p["total_with_tax"]) == sum(D(p[f]) for f in ("total_cost_value", "tax_amount", "tcs_collected")) \
        - D(p["round_off"])


# ====================================================================== Round Off is deducted (2026-12-09)
async def test_round_off_is_deducted_from_the_settlement(client, admin_token):
    """ERP-DEV-005: 15000.43 - Round Off 0.43 = 15000.00 (it used to be added)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c, pcs=1, rate="15000.43")], txn_adjust_type="Bill Value",
                                         round_off="0.43"))
    assert (p["total_cost_value"], p["round_off"], p["total_with_tax"], p["pay_amount"]) == (
        "15000.43", "0.43", "15000.00", "15000.00")


@pytest.mark.parametrize("value", ["-0.43", "-0.01"])
async def test_a_negative_round_off_is_refused(client, admin_token, value):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(
        c, [piece_line(c)], txn_adjust_type="Bill Value", round_off=value))
    assert r.status_code == 422 and "Round Off cannot be negative" in r.text, r.text


async def test_round_off_cannot_make_the_settlement_negative(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c, pcs=1, rate="10")], txn_adjust_type="Bill Value",
                                         round_off="10.01"))
    assert p["total_with_tax"] == "-0.01"
    assert "The monetary settlement cannot be negative" in await _post_err(client, h, p["id"])


async def test_a_held_negative_round_off_is_kept_while_unchanged(client, admin_token):
    """A purchase whose Round Off increased its total holds a negative value after migration
    e5c1a7d3f9b2 converted the sign: its figures never change silently. It can be amended
    while the value stays; changing it to another negative value is refused."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(
        c, [piece_line(c)], txn_adjust_type="Bill Value", round_off="0.50")))["id"])
    async with engine.begin() as conn:       # as converted by the migration: it ADDED 0.50 before
        await conn.execute(text("UPDATE purchases SET round_off = -0.50, total_with_tax = 1000.50, "
                                "pay_amount = 1000.50 WHERE id = :i"), {"i": p["id"]})
    d = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(d, remark="kept", reason="Remark added to the bill"))
    assert r.status_code == 200, r.text
    assert (r.json()["round_off"], r.json()["total_with_tax"]) == ("-0.50", "1000.50")   # unchanged
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(d, round_off="-0.40", reason="Round off corrected"))
    assert r.status_code == 422 and "Round Off cannot be negative" in r.text
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(d, round_off="0", reason="Round off removed"))
    assert r.status_code == 200 and r.json()["total_with_tax"] == "1000.00", r.text


# ====================================================================== weight rounding
# Approved rule: weights to 3 dp, ROUND_HALF_UP. 4.5 g x 92.5% = 4.1625 g is an exact
# halfway case: half-up gives 4.163 (half-even, the old default, would give 4.162).
async def _stored(sql, **params):
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), params)).one()


async def test_halfway_weights_round_half_up_and_are_identical_everywhere(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    # Two halfway lines (pure 4.1625, Tot Wst 2.5% of 4.5 = 0.1125); Pure Wt, no charges.
    line = gm_line(c, pcs=1, gross="4.5", mc="0", wastage="2.5", wst_type="%")
    p = await _create(client, h, payload(c, [line, dict(line)], txn_adjust_type=PW))
    for it in p["items"]:
        assert (it["pure_wt"], it["tot_wst"]) == ("4.163", "0.113")
    # Totals are sums of the rounded line weights (8.326, not round(8.325) of the raw sum).
    assert (p["pure_wt"], p["settle_pure_wt"], p["cr_dr"]["curr_txn_metal"]) == ("8.326", "8.326", "8.326")
    posted = await _post(client, h, p["id"])
    assert (posted["pure_wt"], posted["settle_pure_wt"]) == ("8.326", "8.326")
    # Persisted exactly as displayed ...
    rows = await _stored("SELECT GROUP_CONCAT(pure_wt), GROUP_CONCAT(tot_wst) FROM purchase_items "
                         "WHERE purchase_id=:i", i=p["id"])
    assert [D(x) for x in rows[0].split(",")] == [D("4.163"), D("4.163")]
    assert [D(x) for x in rows[1].split(",")] == [D("0.113"), D("0.113")]
    hdr = await _stored("SELECT pure_wt, settle_pure_wt FROM purchases WHERE id=:i", i=p["id"])
    assert (D(str(hdr[0])), D(str(hdr[1]))) == (D("8.326"), D("8.326"))
    # ... and posted to the dealer ledger with the same figure.
    entry = await _stored("SELECT metal FROM dealer_ledger_entries WHERE source_type='purchase' "
                          "AND source_id=:i AND operation='post'", i=p["id"])
    assert D(str(entry[0])).quantize(D("0.001")) == D("8.326")
    assert posted["cr_dr"]["added_metal"] == "8.326"


async def test_converted_charge_weight_and_settlement_use_the_same_rule(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    # pure 4.1625 -> 4.163; charges 0.5 at 200/g = 0.0025 -> 0.003; settlement 4.166
    p = await _create(client, h, payload(c, [gm_line(c, pcs=1, gross="4.5", mc="0.5", rate_per_gram="200")],
                                         txn_adjust_type=CAW))
    assert (p["items"][0]["pure_wt"], p["items"][0]["charges_wt"]) == ("4.163", "0.003")
    assert (p["charges_wt"], p["settle_pure_wt"]) == ("0.003", "4.166")


async def test_metal_value_uses_the_stored_rounded_pure_weight(client, admin_token):
    """Metal Value = stored (3 dp half-up) Pure Wt x that line's own Rate/Grm, to the paisa.
    Line 1: 4.5 g x 92.5% = 4.1625 -> 4.163 g; x 161 = 670.243 -> 670.24
            (from the unrounded 4.1625 it would be 670.1625 -> 670.16).
    Line 2: same weight at 165/g: 4.163 x 165 = 686.895 -> 686.90 (unrounded: 686.81)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    lines = [gm_line(c, pcs=1, gross="4.5", mc="0", rate_per_gram="161"),
             gm_line(c, pcs=1, gross="4.5", mc="0", rate_per_gram="165")]
    p = await _create(client, h, payload(c, lines, txn_adjust_type=BV, txn_type="Value"))
    assert [it["pure_wt"] for it in p["items"]] == ["4.163", "4.163"]
    assert [it["sub_total"] for it in p["items"]] == ["670.24", "686.90"]        # not 670.16 / 686.81
    assert D("4.163") * 161 == D("670.243") and D("4.1625") * 161 == D("670.1625")
    # Summary, purchase total and the full monetary settlement agree with the lines.
    assert (p["metal_value"], p["gross_value"], p["total_cost_value"], p["total_with_tax"]) ==         ("1357.14", "1357.14", "1357.14", "1357.14")                           # per-line rates, no average
    # Since ERP-DEV-010 the weight lines of a posted purchase share one Rate/Grm: this draft
    # (161 and 165) cannot post. At one rate (161 on both): 670.24 x 2 = 1340.48.
    r = await client.post(f"/api/purchases/{p['id']}/post", headers=h)
    assert r.status_code == 422 and "All weight lines must have the same Rate/Grm" in r.text
    same = await _create(client, h, payload(c, [lines[0], dict(lines[1], rate_per_gram="161")],
                                            txn_adjust_type=BV, txn_type="Value"))
    posted = await _post(client, h, same["id"])
    assert posted["pay_amount"] == "1340.48"
    async with engine.connect() as conn:
        v = (await conn.execute(text("SELECT value FROM dealer_ledger_entries WHERE source_id=:i "
                                     "AND operation='post'"), {"i": same["id"]})).scalar_one()
    assert D(str(v)) == D("1340.48")
    # Charges as Wt converts with the same line rate; Pure Wt With Mc(Value) settles only metal weight.
    mcv = await _create(client, h, payload(c, lines, txn_adjust_type=MCV))
    assert (mcv["metal_value"], mcv["settle_pure_wt"], mcv["total_cost_value"]) == ("1357.14", "8.326", "0.00")


async def test_historical_purchase_keeps_its_original_weight_rounding(client, admin_token):
    """No silent recalculation: amending a historical purchase recomputes it with its
    original rounding (half-even), so a stored 4.162 stays 4.162."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c, pcs=1, gross="4.5", mc="0")], txn_adjust_type=PW)))["id"])
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET calc_version=NULL, bill_value_by='Net Weight & Value', pure_wt=4.162 "
                                "WHERE id=:i"), {"i": p["id"]})
        await conn.execute(text("UPDATE purchase_items SET pure_wt=4.162 WHERE purchase_id=:i"), {"i": p["id"]})
        await conn.execute(text("DELETE FROM dealer_ledger_entries WHERE source_id=:i"), {"i": p["id"]})
    old = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(old, remark="note", reason="Remark added"))
    assert r.status_code == 200, r.text
    assert (r.json()["items"][0]["pure_wt"], r.json()["pure_wt"]) == ("4.162", "4.162")
    # ... and its metal value keeps the original (unrounded-weight) calculation:
    # 4.1625 x 100 = 416.25 (the settlement rules would give 4.163 x 100 = 416.30).
    assert r.json()["items"][0]["sub_total"] == "416.25"


# ====================================================================== historical purchases
async def _make_historical(client, h, c, *, posted: bool):
    """A purchase as saved before the settlement rules: calc_version NULL, Bill Value /
    Charges inputs, line tax, and figures from the original calculation."""
    p = await _create(client, h, payload(c, [gm_line(c)]))
    if posted:
        p = await _post(client, h, p["id"])
    async with engine.begin() as conn:
        await conn.execute(text(
            "UPDATE purchases SET calc_version=NULL, bill_value_by='Net Weight & Value', current_rate=90, "
            "hallmark_charge=10, hm_tax_pct=18, txn_adjust_type='' WHERE id=:i"), {"i": p["id"]})
        await conn.execute(text("UPDATE purchase_items SET tax_id=:t WHERE purchase_id=:i"),
                           {"t": c["tax"], "i": p["id"]})
        # Historical purchases never had ledger entries (the ledger is newer than them).
        await conn.execute(text("DELETE FROM dealer_ledger_entries WHERE source_id=:i"), {"i": p["id"]})
    return (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()


async def test_historical_purchase_keeps_its_original_calculation_on_amendment(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    old = await _make_historical(client, h, c, posted=True)
    assert old["calc_version"] is None and old["cr_dr"]["in_ledger"] is False
    r = await client.put(f"/api/purchases/{old['id']}/amend", headers=h,
                         json=_resubmit(old, remark="note", reason="Remark added"))
    assert r.status_code == 200, r.text
    a = r.json()
    # Original maths: bill 10 g x 90 + MC 50 = 950; hallmark 10 + 18% = 11.80; line tax 3% of 975 = 29.25.
    assert (a["bill_value"], a["hm_tax_with_charge"], a["tax_amount"], a["total_with_tax"]) == \
        ("950.00", "11.80", "29.25", "991.05")
    assert a["items"][0]["tax_val"] == "29.25" and a["calc_version"] is None
    assert await _ledger_rows(old["id"]) == 0                 # never in the dealer ledger
    for change in ({"hallmark_charge": "20"}, {"current_rate": "95"}, {"bill_value_by": "Pure Weight"},
                   {"tax_basis": "Whole Purchase"}):
        r = await client.put(f"/api/purchases/{old['id']}/amend", headers=h,
                             json=_resubmit(a, reason="Try to change", **change))
        assert r.status_code == 422 and ("cannot be changed" in r.text or "applies only" in r.text), r.text
    body = _resubmit(a, reason="Change line tax")
    body["items"][0]["tax_id"] = c["cgst"]
    r = await client.put(f"/api/purchases/{old['id']}/amend", headers=h, json=body)
    assert r.status_code == 422 and "line Tax of a purchase recorded before" in r.text
    r = await client.post(f"/api/purchases/{old['id']}/cancel", headers=h, json={"reason": "Wrong dealer bill"})
    assert r.status_code == 200, r.text
    assert await _ledger_rows(old["id"]) == 0


async def test_historical_draft_must_be_saved_under_the_rules_before_posting(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    old = await _make_historical(client, h, c, posted=False)
    assert "saved before the current purchase rules" in await _post_err(client, h, old["id"])
    # Re-sending the old inputs is refused rather than silently dropped ...
    r = await client.put(f"/api/purchases/{old['id']}", headers=h, json=_resubmit(old, hallmark_charge="10"))
    assert r.status_code == 422
    # ... saving it as the form does applies the rules (no line tax, no hallmark).
    r = await client.put(f"/api/purchases/{old['id']}", headers=h, json=_resubmit(old, txn_adjust_type=MCV))
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["calc_version"], d["hallmark_charge"], d["current_rate"], d["items"][0]["tax_val"]) == \
        (2, "0.00", "0.00", "0.00")
    assert d["total_with_tax"] == "50.00"
    await _post(client, h, old["id"])
