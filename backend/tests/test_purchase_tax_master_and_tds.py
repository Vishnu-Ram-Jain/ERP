"""Purchase tax master rules and TDS (owner decisions, 2026-12-05).

* Purchase Tax Details may only use Tax master rows whose purpose is "Purchase" (IGST,
  CGST and SGST alike); for CGST + SGST the two rates must be numerically equal. Enforced
  by the backend on create, draft edit and amendment (not only by the form).
* TDS is deducted only from the monetary settlement (Total Cost + Tax + TCS + Round Off):
  it may equal it, never exceed it, must be 0 when the purchase settles in metal only,
  and never reduces metal (Settlement Pure Wt or the dealer ledger metal).
"""
from decimal import Decimal

import pytest
from sqlalchemy import text

from tests._unique import uniq
from app.core.database import engine
from tests.test_purchase_transaction_type import (
    _create, _ctx, _h, _post, _resubmit, cgst_sgst, gm_line, igst, payload,
)

pytestmark = pytest.mark.asyncio
D = Decimal
MCV, CAW, PW = "Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt", "Pure Wt"


async def _tax_id(client, h, label):
    return next(t["id"] for t in (await client.get("/api/taxes", headers=h)).json() if t["label"] == label)


async def _post_err(client, h, pid):
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 422, r.text
    return r.json()["message"]


async def _ledger(pid):
    async with engine.connect() as conn:
        return [(D(str(v)), D(str(m)).quantize(D("0.001"))) for v, m in (await conn.execute(text(
            "SELECT value, metal FROM dealer_ledger_entries WHERE source_type='purchase' AND source_id=:i "
            "ORDER BY id"), {"i": pid})).all()]


# ====================================================================== tax master
async def test_matching_purchase_cgst_and_sgst_are_accepted(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], **cgst_sgst(c)))
    assert [(t["tax_type"], D(t["rate"])) for t in p["tax_lines"]] == [("CGST", D("1.5")), ("SGST", D("1.5"))]
    assert p["tax_amount"] == "29.26"                                   # 975 x 1.5% = 14.625 -> 14.63, twice
    await _post(client, h, p["id"])


async def test_mismatched_cgst_and_sgst_rates_are_refused(client, admin_token):
    """Both Purchase rows, different rates (a row created in the TEST database only)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/taxes", headers=h, json={
        "label": f"SGST - 2.5 (Purchase) T{uniq(4)}", "tax_type": "SGST", "rate": "2.5",
        "purpose": "Purchase"})
    assert r.status_code == 201, r.text
    sgst_25 = r.json()["id"]
    bad = {**cgst_sgst(c), "tax_detail_sgst_id": sgst_25}
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **bad))
    assert r.status_code == 422, r.text
    msg = r.json()["message"]
    assert "CGST and SGST rates must be equal" in msg and "1.5%" in msg and "2.5%" in msg


async def test_mismatch_and_wrong_purpose_together(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    sgst_9 = await _tax_id(client, h, "SGST - 9 (Repair)")
    r = await client.post("/api/purchases", headers=h, json=payload(
        c, [gm_line(c)], **{**cgst_sgst(c), "tax_detail_sgst_id": sgst_9}))
    msg = r.json()["message"]
    assert r.status_code == 422 and "CGST and SGST rates must be equal" in msg
    assert "Tax Details (SGST) must be a Purchase tax ('SGST - 9 (Repair)' is for Repair)" in msg


@pytest.mark.parametrize("tax_type,labels", [
    ("IGST", ["IGST - 18 (Repair_Others)"]),                             # wrong rate and purpose
    ("IGST", ["IGST - 3 (Sale_Others)"]),                               # right rate, wrong purpose
    ("CGST + SGST", ["CGST - 1.5 (Sale)", "SGST - 1.5 (Sale)"]),        # equal rates, wrong purpose
    ("CGST + SGST", ["CGST - 1.5 (Purchase)", "SGST - 1.5 (Sale)"]),
])
async def test_wrong_purpose_tax_rows_are_refused(client, admin_token, tax_type, labels):
    h = _h(admin_token)
    c = await _ctx(client, h)
    ids = [await _tax_id(client, h, lb) for lb in labels]
    hdr = {"tax_basis": "Whole Purchase", "tax_type": tax_type, "tax_detail_id": ids[0],
           **({"tax_detail_sgst_id": ids[1]} if len(ids) > 1 else {})}
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], **hdr))
    assert r.status_code == 422 and "must be a Purchase tax" in r.text, r.text
    assert "CGST and SGST rates must be equal" not in r.text


async def test_invalid_tax_combinations_are_refused_on_draft_edit_and_amendment(client, admin_token):
    """Submitted directly through the API: the form's filtering is not relied upon."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    sale = await _tax_id(client, h, "IGST - 3 (Sale_Others)")
    sgst_9 = await _tax_id(client, h, "SGST - 9 (Repair)")
    d = await _create(client, h, payload(c, [gm_line(c)], **igst(c)))
    for change in ({"tax_detail_id": sale},
                   {"tax_type": "CGST + SGST", "tax_detail_id": c["cgst"], "tax_detail_sgst_id": sgst_9},
                   {"tax_type": "IGST", "tax_detail_id": c["cgst"]},                  # wrong component
                   {"tax_type": "IGST", "tax_detail_sgst_id": c["sgst"]}):            # SGST under IGST
        r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=_resubmit(d, **change))
        assert r.status_code == 422 and "Invalid Tax Details" in r.text, (change, r.text)
    posted = await _post(client, h, d["id"])
    r = await client.put(f"/api/purchases/{d['id']}/amend", headers=h, json=_resubmit(
        posted, reason="Change the tax", tax_type="CGST + SGST", tax_detail_id=c["cgst"], tax_detail_sgst_id=sgst_9))
    assert r.status_code == 422 and "CGST and SGST rates must be equal" in r.text, r.text
    after = (await client.get(f"/api/purchases/{d['id']}", headers=h)).json()
    assert (after["tax_type"], after["tax_detail_id"], after["tax_amount"]) == ("IGST", c["tax"], posted["tax_amount"])


# ====================================================================== TDS
async def test_valid_monetary_tds_deduction(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    # MC 50 in money; TDS 1% of 1000 = 10.00 -> Net Payable 40.00
    p = await _create(client, h, payload(c, [gm_line(c)], txn_adjust_type=MCV,
                                         tds_applicable_amt="1000", tds_slab_pct="1"))
    assert (p["total_with_tax"], p["tds_amount"], p["pay_amount"]) == ("50.00", "10.00", "40.00")
    posted = await _post(client, h, p["id"])
    assert await _ledger(posted["id"]) == [(D("40.00"), D("9.250"))]


async def test_tds_equal_to_the_monetary_settlement_posts_with_zero_net_payable(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], txn_adjust_type=MCV,
                                         tds_applicable_amt="50", tds_slab_pct="100"))
    assert (p["total_with_tax"], p["tds_amount"], p["pay_amount"]) == ("50.00", "50.00", "0.00")
    await _post(client, h, p["id"])
    assert await _ledger(p["id"]) == [(D("0.00"), D("9.250"))]       # metal still owed in full


async def test_tds_above_the_monetary_settlement_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], txn_adjust_type=MCV,
                                         tds_applicable_amt="51", tds_slab_pct="100"))
    assert p["pay_amount"] == "-1.00"                                  # a draft may show it ...
    msg = await _post_err(client, h, p["id"])                          # ... but cannot post it
    assert "TDS (51.00) is more than the available monetary settlement (50.00)" in msg
    assert await _ledger(p["id"]) == []


@pytest.mark.parametrize("adj,line_kw", [(PW, {"mc": "0"}), (CAW, {"rate_per_gram": "161"})])
async def test_tds_on_a_purely_metal_settled_purchase_is_refused(client, admin_token, adj, line_kw):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c, **line_kw)], txn_adjust_type=adj,
                                         tds_applicable_amt="100", tds_slab_pct="1"))
    assert (p["total_with_tax"], p["tds_amount"]) == ("0.00", "1.00")
    msg = await _post_err(client, h, p["id"])
    assert "TDS (1.00) can only be deducted from a monetary settlement" in msg and "metal only" in msg
    assert await _ledger(p["id"]) == []
    # Cleared, it posts: TDS must be 0 when nothing is settled in money.
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, tds_applicable_amt="0"))
    assert r.status_code == 200, r.text
    await _post(client, h, p["id"])


async def test_tds_never_changes_settlement_pure_weight_or_ledger_metal(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    lines = [gm_line(c, gross="12.345", rate_per_gram="161")]
    plain = await _post(client, h, (await _create(client, h, payload(c, lines, txn_adjust_type=MCV)))["id"])
    taxed = await _post(client, h, (await _create(client, h, payload(
        c, lines, txn_adjust_type=MCV, tds_applicable_amt="40", tds_slab_pct="100")))["id"])
    assert plain["settle_pure_wt"] == taxed["settle_pure_wt"] == "11.419"       # 12.345 x 92.5% = 11.419125
    assert (D(plain["pay_amount"]) - D(taxed["pay_amount"])) == D("40.00")
    (pv, pm), = await _ledger(plain["id"])
    (tv, tm), = await _ledger(taxed["id"])
    assert pm == tm == D("11.419") and pv - tv == D("40.00")
    # Amending the TDS moves only the ledger value.
    r = await client.put(f"/api/purchases/{taxed['id']}/amend", headers=h,
                         json=_resubmit(taxed, reason="TDS corrected", tds_applicable_amt="10"))
    assert r.status_code == 200, r.text
    assert r.json()["settle_pure_wt"] == "11.419"
    entries = await _ledger(taxed["id"])
    assert sum(v for v, _ in entries) == pv - D("10.00") and sum(m for _, m in entries) == D("11.419")
