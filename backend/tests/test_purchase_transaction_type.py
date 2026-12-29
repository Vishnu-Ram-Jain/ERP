"""Purchase pricing selectors.

* Transaction Type (per Received Metal Details line): ``piece`` or ``gm`` decides
  which inputs a line may use and how it is priced; enforced by the service layer for
  drafts, posting and amendments. Legacy lines (NULL) keep the original combined
  calculation.
* Txn Adjust Type (header): "Bill Value" and "Bill Value With Tax" are accepted for
  both Txn Types and both Business Models; every offered option keeps working.

Purchases here are created under the settlement rules (2026-12-04): no line tax, no
Bill Value / Charges inputs; the default Txn Adjust Type is Pure Wt With Mc(Value). The
settlement figures themselves are tested in tests/test_purchase_settlement.py.
"""
import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from tests._hsn import code_id
from tests._required import dealer_required
from tests._idem import tag_headers
from tests._unique import uniq

pytestmark = pytest.mark.asyncio

D = Decimal


def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _ctx(client, h):
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    run = uniq(5).upper()
    cat = (await client.post("/api/product-categories", headers=h,
                             json={"name": f"TT Cat {run}", "product_type_id": types["Silver"], "hsn_id": await code_id(client, h)})).json()["id"]
    sub = (await client.post("/api/product-subcategories", headers=h, json={
        "name": f"TT Sub {run}", "category_id": cat, "product_type_id": types["Silver"],
        "tag_prefix": "TTS"})).json()["id"]
    dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    if not dealers:
        await client.post("/api/dealers", headers=h, json={
            "name": "TT Dealer", "short_code": "TTD" + run, "contact_number": "9000000019",
            **await dealer_required(client, h)})
        dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    taxes = (await client.get("/api/taxes", headers=h)).json()
    by_label = {t["label"]: t["id"] for t in taxes}
    sections = (await client.get("/api/product-sections", headers=h)).json()
    return dict(silver=types["Silver"], cat=cat, sub=sub, dealer=dealers[0]["id"],
                tax=by_label["IGST - 3 (Purchase)"], cgst=by_label["CGST - 1.5 (Purchase)"],
                sgst=by_label["SGST - 1.5 (Purchase)"], section=sections[0]["id"] if sections else None)


def igst(c, basis="Whole Purchase"):
    """Purchase-level tax: IGST 3% (Purchase) on the given basis."""
    return {"tax_basis": basis, "tax_type": "IGST", "tax_detail_id": c["tax"]}


def cgst_sgst(c, basis="Whole Purchase"):
    """Purchase-level tax: CGST 1.5% + SGST 1.5% (Purchase) on the given basis."""
    return {"tax_basis": basis, "tax_type": "CGST + SGST", "tax_detail_id": c["cgst"],
            "tax_detail_sgst_id": c["sgst"]}


def gm_line(c, pcs=2, gross="10", mc="50", mc_units="flat", **kw):
    """10 g @ 92.5, MC 50 flat, 100/g -> pure 9.250, metal 925.00 + MC 50 = sub 975.00."""
    return {"transaction_type": "gm", "category_id": c["cat"], "subcategory_id": c["sub"],
            "section_id": c["section"], "pcs": pcs, "gross_wt": gross, "net_wt": "0",
            "purity": "92.5", "calc_type": "Touch in %", "touch_pct": "92.5",
            "mc_value": mc, "mc_units": mc_units, "rate_per_gram": "100", **kw}


def piece_line(c, pcs=4, rate="250", **kw):
    """4 pcs x 250 -> Tot P.Rate 1000.00. No weight inputs at all."""
    return {"transaction_type": "piece", "category_id": c["cat"], "subcategory_id": c["sub"],
            "section_id": c["section"], "pcs": pcs, "piece_rate": rate,
            "piece_rate_units": "flat", **kw}


def credit_consistent(body: dict, header: dict) -> dict:
    """ERP-DEV-065: a body whose Transaction Date or Credit Days were overridden without a
    Credit Date gets the matching Credit Date (Transaction Date + Credit Days)."""
    if "credit_date" not in header and ({"transaction_date", "cr_days"} & header.keys()) and body.get("transaction_date"):
        day = dt.date.fromisoformat(body["transaction_date"]) + dt.timedelta(days=int(body.get("cr_days") or 0))
        body["credit_date"] = day.isoformat()
    return body


def payload(c, lines, **hdr):
    return credit_consistent({"invoice_no": f"TT-{uuid.uuid4().hex[:8]}", "dealer_id": c["dealer"], "product_type_id": c["silver"],
            "received_type": "Direct Purchase", "txn_type": "Metal",
            "txn_adjust_type": "Pure Wt With Mc(Value)",
            "business_model": "Credit", "cr_days": 0, "credit_date": "2026-11-20",
            "transaction_date": "2026-11-20", "items": lines, **hdr}, hdr)


async def _create(client, h, body):
    r = await client.post("/api/purchases", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _post(client, h, pid):
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _resubmit(detail, **header):
    """A detail as a PUT / amend body. Line ids and Transaction Type are sent back."""
    keep = ["invoice_no", "dealer_id", "product_type_id", "received_type", "txn_type",
            "txn_adjust_type", "business_model", "cr_days", "credit_date", "transaction_date",
            "tax_basis", "tax_type", "tax_detail_id", "tax_detail_sgst_id",
            "round_off", "tcs_collected", "payment_mode", "remark", "tds_applicable_amt",
            "tds_slab_pct"]
    body = {k: detail[k] for k in keep}
    body["items"] = [{
        "id": it["id"], "transaction_type": it["transaction_type"],
        "hsn_id": it["hsn"]["id"] if it["hsn"] else None,
        "category_id": it["category"]["id"] if it["category"] else None,
        "subcategory_id": it["subcategory"]["id"] if it["subcategory"] else None,
        "section_id": it["section"]["id"] if it["section"] else None,
        **{k: it[k] for k in ["pcs", "gross_wt", "net_wt", "purity", "misc_cost", "stone_cost",
                              "calc_type", "wastage", "wst_type", "touch_pct", "mc_value",
                              "mc_units", "piece_rate", "piece_rate_units", "rate_per_gram",
                              "remark"]},
    } for it in detail["items"]]
    body.update(header)
    return credit_consistent(body, header)


def _money(v):
    return D(v).quantize(D("0.01"))


def pay(amount, mode="Cash", reference=""):
    """One Cash and Carry payment row (split payments, owner decision 2026-12-08)."""
    return {"mode": mode, "amount": str(amount), "reference": reference}


def paid_in_full(detail, mode="Cash"):
    """``payments`` settling a detail's Net Payable in one mode ([] when it is 0.00)."""
    return [pay(detail["pay_amount"], mode)] if D(detail["pay_amount"]) else []


async def _create_paid(client, h, body, mode="Cash"):
    """A Cash and Carry draft whose payments settle its Net Payable in one mode: the Net
    Payable is the server's figure, so the draft is saved first, then paid."""
    p = await _create(client, h, body)
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, payments=paid_in_full(p, mode)))
    assert r.status_code == 200, r.text
    return r.json()


# ====================================================================== Piece rows
async def test_piece_row_is_priced_by_piece_rate_times_pcs_only(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)]))
    it = p["items"][0]
    assert it["transaction_type"] == "piece"
    assert (it["tot_piece_rate"], it["sub_total"], it["tax_val"], it["total_with_tax"]) == \
        ("1000.00", "1000.00", "0.00", "1000.00")
    for f in ("gross_wt", "net_wt", "pure_wt", "tot_wst"):
        assert D(it[f]) == 0, f
    assert (D(it["mc_amt"]), D(it["mc_per_gram"])) == (0, 0)
    # Header: no weight comes from the Piece row; its amount is Piece Value, not a charge.
    assert (D(p["gross_wt"]), D(p["pure_wt"])) == (0, 0)
    assert p["tot_piece_rate"] == "1000.00"
    assert (p["metal_value"], p["other_charges"], p["gross_value"]) == ("0.00", "0.00", "1000.00")
    assert p["total_cost_value"] == "1000.00"    # Pure Wt With Mc(Value): Piece Value in money
    assert p["total_with_tax"] == "1000.00"


@pytest.mark.parametrize("field,value,label", [
    ("gross_wt", "5", "Gross Wt"), ("net_wt", "5", "Net Wt"), ("purity", "92.5", "Purity %"),
    ("misc_cost", "10", "Misc Cost"), ("wastage", "1", "Wastage"), ("touch_pct", "90", "Touch %"),
    ("mc_value", "10", "MC Value"), ("rate_per_gram", "100", "Rate/Grm"),
])
async def test_piece_row_rejects_weight_based_inputs(client, admin_token, field, value, label):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [piece_line(c, **{field: value})]))
    assert r.status_code == 422, r.text
    msg = r.json()["message"]
    # (A Gross Wt also fills a blank Net Wt, so both may be named.)
    assert "Line 1: " in msg and label in msg and "cannot be used on a Piece row" in msg


async def test_piece_row_requires_per_piece_pr_units(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h,
                          json=payload(c, [piece_line(c, piece_rate_units="gm")]))
    assert r.status_code == 422, r.text
    assert "Line 1: PR Units must be Piece on a Piece row" in r.json()["message"]


async def test_weight_values_cannot_change_a_piece_row_total(client, admin_token):
    """Even inputs that would only be stored are refused, so a Piece row's total can
    never include anything but Piece Rate x Pcs (and the row is not saved at all)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = (await client.get("/api/purchases?page_size=1", headers=h)).json()["total"]
    r = await client.post("/api/purchases", headers=h, json=payload(
        c, [piece_line(c, gross_wt="50", purity="92.5", rate_per_gram="100", mc_value="500")]))
    assert r.status_code == 422
    assert (await client.get("/api/purchases?page_size=1", headers=h)).json()["total"] == before


async def test_piece_row_posts_without_weight_but_needs_a_piece_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    zero = await _create(client, h, payload(c, [piece_line(c, rate="0")]))
    r = await client.post(f"/api/purchases/{zero['id']}/post", headers=h)
    assert r.status_code == 422
    assert "Line 1: Piece Rate must be greater than 0 on a Piece row" in r.json()["message"]
    assert "Gross Wt" not in r.json()["message"] and "Purity" not in r.json()["message"]

    ok = await _create(client, h, payload(c, [piece_line(c)]))
    posted = await _post(client, h, ok["id"])
    assert posted["status"] == "posted" and posted["receipt_no"]


async def test_piece_line_is_not_tagged_with_weight_details(client, admin_token):
    """Piece lines are tagged by quantity (see test_piece_tagging.py); weights are refused."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c)])))["id"])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"],
        "items": [{"gross_wt": "5", "sale_mc": "10"}]})
    assert r.status_code == 422, r.text
    assert "priced per piece" in r.json()["message"]


# ====================================================================== gm rows
async def test_gm_row_keeps_the_existing_weight_calculation(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)]))
    it = p["items"][0]
    assert it["transaction_type"] == "gm"
    assert (it["net_wt"], it["pure_wt"], it["mc_amt"], it["mc_per_gram"]) == \
        ("10.000", "9.250", "50.00", "5.00")
    assert (it["tot_piece_rate"], it["sub_total"], it["tax_val"], it["total_with_tax"]) == \
        ("0.00", "975.00", "0.00", "975.00")
    assert (p["metal_value"], p["other_charges"], p["gross_value"]) == ("925.00", "50.00", "975.00")


async def test_gm_row_rejects_a_piece_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c, piece_rate="40")]))
    assert r.status_code == 422, r.text
    assert "Line 1: Piece Rate cannot be used on a gm row" in r.json()["message"]


async def test_new_line_without_transaction_type_is_gm(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    line = gm_line(c)
    del line["transaction_type"]
    p = await _create(client, h, payload(c, [line]))
    assert p["items"][0]["transaction_type"] == "gm"
    assert p["items"][0]["sub_total"] == "975.00"


async def test_unknown_transaction_type_is_rejected(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c, transaction_type="kg")]))
    assert r.status_code == 422


# ====================================================================== mixed rows
async def test_one_purchase_mixes_piece_and_gm_rows(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [
        piece_line(c),                                         # 4 x 250       = 1000.00
        gm_line(c),                                            # 925 + 50      =  975.00
        piece_line(c, pcs=3, rate="120"),                      # 3 x 120       =  360.00
        gm_line(c, pcs=1, gross="20", mc="10", mc_units="gm"),  # 1850 + 200   = 2050.00
    ]))
    rows = p["items"]
    assert [r["transaction_type"] for r in rows] == ["piece", "gm", "piece", "gm"]
    assert [r["sub_total"] for r in rows] == ["1000.00", "975.00", "360.00", "2050.00"]
    assert [r["tax_val"] for r in rows] == ["0.00", "0.00", "0.00", "0.00"]
    assert [r["tot_piece_rate"] for r in rows] == ["1000.00", "0.00", "360.00", "0.00"]
    assert [r["pure_wt"] for r in rows] == ["0.000", "9.250", "0.000", "18.500"]
    # Header: weights only from gm rows, piece amounts only from Piece rows.
    assert (p["total_pcs"], p["gross_wt"], p["net_wt"], p["pure_wt"]) == (10, "30.000", "30.000", "27.750")
    assert (p["mc_amt"], p["tot_piece_rate"]) == ("250.00", "1360.00")
    # Piece Value 1360 is separate from the charges (MC 250).
    assert (p["metal_value"], p["other_charges"], p["gross_value"]) == ("2775.00", "250.00", "4385.00")
    assert p["total_with_tax"] == "1610.00"      # Pure Wt With Mc(Value): Piece Value + charges in money
    posted = await _post(client, h, p["id"])
    assert posted["total_with_tax"] == "1610.00"

    # Bill Value bills the line sub totals: every row counted once, by its own method.
    full = await _create(client, h, payload(c, [piece_line(c), gm_line(c)], txn_adjust_type="Bill Value"))
    assert full["total_cost_value"] == "1975.00"


async def test_switching_one_row_leaves_the_other_rows_alone(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c), gm_line(c, pcs=1, gross="20"), piece_line(c)]))
    body = _resubmit(p)
    # Row 1 becomes a Piece row: its weight inputs are cleared, a piece rate is given.
    body["items"][0].update(transaction_type="piece", gross_wt="0", net_wt="0", purity="0",
                            touch_pct="0", mc_value="0", rate_per_gram="0", piece_rate="300")
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    after = r.json()
    assert [it["id"] for it in after["items"]] == [it["id"] for it in p["items"]]
    assert after["items"][0]["transaction_type"] == "piece"
    assert after["items"][0]["sub_total"] == "600.00"
    for i in (1, 2):
        for f in ("transaction_type", "pure_wt", "sub_total", "tax_val", "tot_piece_rate"):
            assert after["items"][i][f] == p["items"][i][f], (i, f)


async def test_omitted_transaction_type_keeps_an_existing_lines_method(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c), gm_line(c)]))
    body = _resubmit(p, remark="touch")
    for it in body["items"]:
        del it["transaction_type"]
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert [it["transaction_type"] for it in r.json()["items"]] == ["piece", "gm"]


async def test_conflicting_draft_edit_changes_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c), gm_line(c)]))
    body = _resubmit(p)
    body["items"][0]["gross_wt"] = "8"              # weight on a Piece row
    body["items"][1]["piece_rate"] = "40"           # piece rate on a gm row
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 422
    msg = r.json()["message"]
    assert "Line 1: Gross Wt, Net Wt cannot be used on a Piece row" in msg
    assert "Line 2: Piece Rate cannot be used on a gm row" in msg
    now = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert [(i["gross_wt"], i["piece_rate"], i["sub_total"]) for i in now["items"]] == \
        [(i["gross_wt"], i["piece_rate"], i["sub_total"]) for i in p["items"]]


# ====================================================================== amendments
async def test_amendment_cannot_mix_methods_and_leaves_the_purchase_untouched(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c), piece_line(c)])))["id"])
    hist_before = (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json()
    body = _resubmit(p, reason="Dealer corrected the bill")
    body["items"][0]["piece_rate"] = "25"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 422, r.text
    assert "Line 1: Piece Rate cannot be used on a gm row" in r.json()["message"]
    now = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert now["total_with_tax"] == p["total_with_tax"]
    assert (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json() == hist_before


async def test_amendment_switches_an_untagged_line_and_logs_it(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c), gm_line(c)])))["id"])
    body = _resubmit(p, reason="Second line was bought per piece")
    body["items"][1].update(transaction_type="piece", gross_wt="0", net_wt="0", purity="0",
                            touch_pct="0", mc_value="0", rate_per_gram="0", piece_rate="500")
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["items"][1]["transaction_type"] == "piece"
    assert after["items"][1]["sub_total"] == "1000.00"          # 2 pcs x 500
    assert after["items"][0]["sub_total"] == p["items"][0]["sub_total"]
    hist = (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json()
    tt = [e for e in hist if e["field"] == "Transaction Type"]
    assert [(e["old_value"], e["new_value"], e["line_no"]) for e in tt] == [("gm", "Piece", 2)]


async def test_tagged_line_cannot_become_a_piece_row(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)])))["id"])
    t = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"],
        "items": [{"gross_wt": "5", "sale_mc": "10"}]})
    assert t.status_code == 201, t.text
    body = _resubmit(p, reason="Try to reprice per piece")
    body["items"][0].update(transaction_type="piece", gross_wt="0", net_wt="0", purity="0",
                            touch_pct="0", mc_value="0", rate_per_gram="0", piece_rate="500")
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 409, r.text
    assert "already tagged" in r.json()["message"]
    now = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert now["items"][0]["transaction_type"] == "gm"


# ====================================================================== legacy lines
async def test_legacy_line_keeps_the_combined_calculation_until_converted(client, admin_token):
    """Lines saved before Transaction Type that used weight AND a piece rate are
    migrated as NULL (legacy). They keep the original combined maths; choosing a
    method converts them and from then on the rules apply."""
    from app.core.database import engine

    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)]))
    line_id = p["items"][0]["id"]
    async with engine.begin() as conn:  # simulate a pre-migration mixed line
        await conn.execute(text(
            "UPDATE purchase_items SET transaction_type = NULL, piece_rate = 500, "
            "piece_rate_units = 'flat' WHERE id = :i"), {"i": line_id})

    legacy = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert legacy["items"][0]["transaction_type"] is None
    body = _resubmit(legacy, remark="unrelated edit")
    del body["items"][0]["transaction_type"]
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    kept = r.json()["items"][0]
    assert kept["transaction_type"] is None
    assert kept["sub_total"] == "1975.00"       # 925 + MC 50 + 2 pcs x 500 (original maths)

    body["items"][0]["transaction_type"] = "gm"  # converting while still carrying a piece rate
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 422
    body["items"][0]["piece_rate"] = "0"
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["items"][0]["transaction_type"], r.json()["items"][0]["sub_total"]) == ("gm", "975.00")


# ====================================================================== Txn Adjust Type
@pytest.mark.parametrize("business_model", ["Cash and Carry", "Credit"])
@pytest.mark.parametrize("txn_type", ["Value", "Metal"])
@pytest.mark.parametrize("adjust", ["Bill Value", "Bill Value With Tax"])
async def test_bill_value_adjust_types_work_for_every_business_model(
    client, admin_token, business_model, txn_type, adjust,
):
    h = _h(admin_token)
    c = await _ctx(client, h)
    lines = [gm_line(c), piece_line(c)]
    tax = igst(c) if adjust == "Bill Value With Tax" else {}
    # A Cash and Carry purchase needs payments equal to its Net Payable to be posted
    # (tests/test_purchase_payments.py).
    body = payload(c, lines, txn_type=txn_type, business_model=business_model, txn_adjust_type=adjust, **tax)
    p = await (_create_paid if business_model == "Cash and Carry" else _create)(client, h, body)
    assert (p["txn_adjust_type"], p["txn_type"], p["business_model"]) == (adjust, txn_type, business_model)
    # Bill Value settles the full value in money (metal 925 + MC 50 + 1000 piece), no metal.
    assert (p["total_cost_value"], p["settle_pure_wt"]) == ("1975.00", "0.000")
    expected = "2034.25" if tax else "1975.00"   # + IGST 3% of 1975.00 = 59.25
    assert p["total_with_tax"] == expected
    posted = await _post(client, h, p["id"])
    assert posted["txn_adjust_type"] == adjust


@pytest.mark.parametrize("txn_type,adjust", [
    ("Value", "Bill Value"), ("Value", "Bill Value With Tax"),
    # "Pure Wt With Mc&Tax" and "Pure Wt Mc Add.ch & Tax" (2026-12-03) and "Direct Receipt
    # In Value" (2026-12-04) were withdrawn: see tests/test_purchase_header_rules.py.
    ("Metal", "Pure Wt"), ("Metal", "Pure Wt With Mc(Value)"),
    ("Metal", "Pure Wt With Charges As Wt"),
    ("Metal", "Bill Value"), ("Metal", "Bill Value With Tax"), ("Metal", ""), ("Value", ""),
])
async def test_every_offered_adjust_type_is_accepted(client, admin_token, txn_type, adjust):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c)], txn_type=txn_type, txn_adjust_type=adjust))
    assert p["txn_adjust_type"] == adjust
    # The underlying purchase value is the same whatever the adjust type.
    assert (p["metal_value"], p["other_charges"], p["gross_value"]) == ("925.00", "50.00", "975.00")


@pytest.mark.parametrize("txn_type,adjust,needle", [
    ("Value", "Pure Wt", "Txn Adjust Type 'Pure Wt' is not available for Txn Type Value"),
    ("Metal", "Direct Receipt In Value", "is not available for Txn Type Metal"),
    ("Value", "Direct Receipt In Value", "is no longer available"),
    ("Metal", "Bill Value with TAX", "is not available for Txn Type Metal"),
    ("Gold", "Bill Value", "Txn Type 'Gold' is not supported"),
])
async def test_adjust_type_outside_its_txn_type_is_rejected(client, admin_token, txn_type, adjust, needle):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h,
                          json=payload(c, [gm_line(c)], txn_type=txn_type, txn_adjust_type=adjust))
    assert r.status_code == 422, r.text
    assert needle in r.json()["message"]


async def test_amendment_to_an_unavailable_adjust_type_is_rejected(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)])))["id"])
    ok = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                           json=_resubmit(p, txn_adjust_type="Bill Value", reason="Settle in value"))
    assert ok.status_code == 200, ok.text
    assert ok.json()["txn_adjust_type"] == "Bill Value"
    bad = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                            json=_resubmit(ok.json(), txn_adjust_type="Direct Receipt In Value",
                                           reason="Wrong option for Metal"))
    assert bad.status_code == 422
    assert (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()["txn_adjust_type"] == "Bill Value"
