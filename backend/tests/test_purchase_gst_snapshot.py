"""The GST a purchase keeps for itself (GST Phase 1A): frozen at posting, used by amendments, and never inferred for an
older purchase that has none."""
import datetime as dt
from decimal import Decimal as D

import pytest
from sqlalchemy import select, update

from tests._unique import uniq
from tests.test_gst_masters import _audit, _get
from tests.test_gst_parties import GOOD, OTHER, _new_dealer
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, _resubmit, cgst_sgst, gm_line, igst, payload
from tests.test_sales import _db

pytestmark = pytest.mark.asyncio

PARTS = ("cgst", "sgst", "igst")
SUPPLIER = ("supplier_gstin", "supplier_state_code", "supplier_reg_type")


async def _posted(client, h, c, **hdr):
    return await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], **{**cgst_sgst(c), **hdr})))["id"])


async def _amend(client, h, p, status=200, **kw):
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=_resubmit(
        p, supplier_invoice_date=p["supplier_invoice_date"], reason="Correction", **kw))
    assert r.status_code == status, r.text
    return r.json()


async def _forget(pid):
    """A purchase posted before this release: no saved rates, parts or supplier details."""
    from app.modules.purchases.models import Purchase
    await _db(lambda s: s.execute(update(Purchase).where(Purchase.id == pid).values(
        tax_source="", **{f"{x}_rate": None for x in PARTS}, **dict.fromkeys(PARTS), **dict.fromkeys(SUPPLIER, ""))))


async def _rows(client, h, rate):
    """A CGST and SGST pair of another rate for purchases."""
    out = []
    for kind in ("CGST", "SGST"):
        r = await client.post("/api/taxes", headers=h, json={"label": f"{kind} {uniq(6)}", "tax_type": kind, "rate": rate, "purpose": "Purchase"})
        assert r.status_code == 201, r.text
        out.append(r.json())
    return out


def _gst(p):
    return tuple(p[f] for f in ("tax_source", *(f"{x}_rate" for x in PARTS), *PARTS))


async def test_posting_freezes_the_rates_the_parts_and_the_supplier(client, admin_token):
    from app.modules.taxes.models import Tax
    h = _h(admin_token)
    c = await _ctx(client, h)
    c["dealer"] = (await _new_dealer(client, h, gstin_number=GOOD, gst_reg_type="regular"))["id"]
    d = await _create(client, h, payload(c, [gm_line(c)], supplier_invoice_date="2026-11-18", **cgst_sgst(c)))
    assert _gst(d) == ("", None, None, None, None, None, None) and d["supplier_gstin"] == "" and len(d["tax_lines"]) == 2
    p = await _post(client, h, d["id"])
    # Whole Purchase 975.00: 1.5 % = 14.625, each part rounded half up by itself.
    assert _gst(p) == ("saved", "1.500", "1.500", "0.000", "14.63", "14.63", "0.00") and p["tax_amount"] == "29.26"
    assert (p["supplier_invoice_date"], *(p[f] for f in SUPPLIER), p["gst_warning"]) == ("2026-11-18", GOOD, "36", "regular", "")
    log = await _audit("purchase", p["id"], "post")
    assert (log.after["gst"]["cgst"], log.after["gst"]["supplier_gstin"], log.after["gst"]["tax_base"]) == ("14.63", GOOD, "975.00")
    # The Tax Master and the dealer change later: the purchase does not.
    row = await _db(lambda s: s.get(Tax, c["cgst"]))
    try:
        await _db(lambda s: s.execute(update(Tax).where(Tax.id == c["cgst"]).values(rate=D("9"), is_active=False)))
        shown = await _get(client, h, f"purchases/{p['id']}")
        assert [(t["label"], t["amount"]) for t in shown["tax_lines"]] == [("CGST - 1.5", "14.63"), ("SGST - 1.5", "14.63")]
        # An amendment that keeps the tax uses the saved rate, even though the row is now switched off.
        a = await _amend(client, h, p, items=[{**_resubmit(p)["items"][0], "mc_value": "150"}])
        assert _gst(a) == ("amended", "1.500", "1.500", "0.000", "16.13", "16.13", "0.00") and a["tax_amount"] == "32.26"
    finally:
        await _db(lambda s: s.execute(update(Tax).where(Tax.id == c["cgst"]).values(rate=row.rate, is_active=True)))
    changes = {x["field"]: (x["old_value"], x["new_value"]) for x in await _get(client, h, f"purchases/{p['id']}/history")}
    assert changes["cgst (computed)"][0].startswith("14.63") and "tax_source (computed)" in changes and "supplier_gstin (computed)" not in changes


async def test_an_amendment_that_changes_no_tax_figure_stays_saved(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    a = await _amend(client, h, p, remark="only a remark")
    assert a["tax_source"] == "saved" and _gst(a) == _gst(p)
    assert (await _amend(client, h, a, status=422))["message"] == "No changes to amend."


async def test_another_tax_row_uses_its_own_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    a = await _amend(client, h, p, **{**igst(c), "tax_detail_sgst_id": None})
    assert _gst(a) == ("amended", "0.000", "0.000", "3.000", "0.00", "0.00", "29.25")
    new = await _rows(client, h, "2.5")
    a = await _amend(client, h, a, tax_type="CGST + SGST", tax_detail_id=new[0]["id"], tax_detail_sgst_id=new[1]["id"])
    assert _gst(a) == ("amended", "2.500", "2.500", "0.000", "24.38", "24.38", "0.00")
    a = await _amend(client, h, a, tax_basis="", tax_type="", tax_detail_id=None, tax_detail_sgst_id=None)
    assert _gst(a) == ("amended", "0.000", "0.000", "0.000", "0.00", "0.00", "0.00") and a["tax_amount"] == "0.00"


async def test_an_older_purchase_asks_for_the_tax_and_is_never_given_one(client, admin_token):
    """Owner safeguard 2 (2026-12-25)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    await _forget(p["id"])
    p = await _get(client, h, f"purchases/{p['id']}")
    assert (p["tax_choice_needed"], p["tax_source"], p["tax_lines"], p["tax_amount"]) == (True, "", [], "29.26")
    r = await _amend(client, h, p, status=422, remark="a remark")
    assert "Choose the tax again" in r["message"] and "tax_detail_id" in r["details"]["field_errors"]
    assert await _get(client, h, f"purchases/{p['id']}") == p                                     # nothing was saved
    a = await _amend(client, h, p, tax_selected=True)
    assert _gst(a) == ("amended", "1.500", "1.500", "0.000", "14.63", "14.63", "0.00") and a["tax_choice_needed"] is False
    assert a["supplier_gstin"] == ""                                                            # and no supplier details either
    assert (await _amend(client, h, a, remark="later"))["tax_source"] == "amended"               # asked only once


async def test_an_older_purchase_without_tax_is_amended_as_before(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)])))["id"])
    await _forget(p["id"])
    a = await _amend(client, h, p, remark="a remark")
    assert (a["tax_choice_needed"], a["tax_source"], a["cgst"]) == (False, "", None)


async def test_supplier_details_change_only_when_asked_or_with_the_dealer(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _new_dealer(client, h)
    c["dealer"] = dealer["id"]
    p = await _posted(client, h, c)
    assert p["gst_warning"] == "Credit pending: the dealer's GST registration type, State, GSTIN are not recorded."
    body = {k: dealer[k] for k in ("name", "short_code", "contact_number", "enroll_date")}
    body |= {"type_id": dealer["type"]["id"], "metal_type_id": dealer["metal_type"]["id"], "gstin_number": GOOD, "gst_reg_type": "regular"}
    assert (await client.put(f"/api/dealers/{dealer['id']}", headers=h, json=body)).status_code == 200
    a = await _amend(client, h, p, remark="a remark")
    assert a["supplier_gstin"] == "" and a["gst_warning"]
    a = await _amend(client, h, a, refresh_supplier=True)
    assert (*(a[f] for f in SUPPLIER), a["gst_warning"], a["tax_source"]) == (GOOD, "36", "regular", "", "saved")
    other = await _new_dealer(client, h, gstin_number=OTHER, gst_reg_type="composition")
    a = await _amend(client, h, a, dealer_id=other["id"])
    assert tuple(a[f] for f in SUPPLIER) == (OTHER, "27", "composition")
    changes = [(x["field"], x["new_value"]) for x in await _get(client, h, f"purchases/{p['id']}/history")]
    assert ("supplier_gstin (computed)", GOOD) in changes and ("supplier_gstin (computed)", OTHER) in changes


async def test_the_tax_must_apply_on_the_suppliers_invoice_date(client, admin_token):
    from app.modules.taxes.models import Tax
    h = _h(admin_token)
    c = await _ctx(client, h)
    rows = await _rows(client, h, "2.5")
    import datetime as dt
    await _db(lambda s: s.execute(update(Tax).where(Tax.id.in_([r["id"] for r in rows])).values(valid_from=dt.date(2026, 11, 15))))
    tax = {**cgst_sgst(c), "tax_detail_id": rows[0]["id"], "tax_detail_sgst_id": rows[1]["id"]}
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c)], supplier_invoice_date="2026-11-10", **tax))
    assert r.status_code == 422 and "applies only from 15-11-2026" in r.json()["message"]
    await _create(client, h, payload(c, [gm_line(c)], supplier_invoice_date="2026-11-15", **tax))
    d = await _create(client, h, payload(c, [gm_line(c)], supplier_invoice_date="2099-01-01"))
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 422 and "Supplier Invoice Date cannot be in the future" in r.text


async def test_incomplete_purchases_are_listed(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    await _forget(p["id"])
    from app.modules.purchases.models import PurchaseItem
    await _db(lambda s: s.execute(update(PurchaseItem).where(PurchaseItem.purchase_id == p["id"]).values(hsn_id=None)))      # an older line

    async def listed():
        return [x for x in (await _get(client, h, "gst/missing"))["purchases"]["items"] if x["id"] == p["id"]]
    from tests.gst_register import clean, option
    day = dt.date.fromisoformat(p["transaction_date"])
    try:
        await option("register", "on", day + dt.timedelta(days=1))                    # from before the first day: nothing to do
        assert await listed() == []
        await clean()
        await option("register", "on", day)
        (row,) = await listed()
    finally:
        await clean()
    assert "GST split not available" in row["missing"] and "HSN code on a line" in row["missing"]


async def test_a_line_may_use_its_categorys_code(client, admin_token):
    """The product type of the purchase plays no part (owner 2026-12-27)."""
    from app.modules.product_categories.models import ProductCategory
    h = _h(admin_token)
    c = await _ctx(client, h)
    codes = {x["hsn_code"]: x["id"] for x in await _get(client, h, "hsn-codes")}
    line = {**gm_line(c), "hsn_id": codes["7114"]}
    d = await _create(client, h, payload(c, [line]))
    assert d["items"][0]["hsn"]["label"] == "7113"                                # the category's, not the one sent
    await _db(lambda s: s.execute(update(ProductCategory).where(ProductCategory.id == c["cat"]).values(hsn_id=codes["7114"])))
    assert (await _post(client, h, d["id"]))["items"][0]["hsn"]["id"] == codes["7114"]


async def test_the_change_history_rebuilds_the_original_figures(client, admin_token):
    """The posting audit and the change log keep every version; the saved row is the latest."""
    from app.modules.purchases.models import PurchaseChangeLog
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    await _amend(client, h, p, items=[{**_resubmit(p)["items"][0], "mc_value": "150"}])
    logs = await _db(lambda s: _all(s, select(PurchaseChangeLog).where(PurchaseChangeLog.purchase_id == p["id"], PurchaseChangeLog.field == "cgst (computed)")))
    assert [(D(x.old_value), D(x.new_value)) for x in logs] == [(D("14.63"), D("16.13"))]
    assert (await _audit("purchase", p["id"], "post")).after["gst"]["cgst"] == "14.63"


async def _all(s, q):
    return list((await s.execute(q)).scalars())
