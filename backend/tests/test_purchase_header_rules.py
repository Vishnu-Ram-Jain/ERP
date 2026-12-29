"""Purchase header rules confirmed by the owner (2026-12-03).

* Cash and Carry has no credit period: Cr.Days is stored as 0 and the Credit Date as
  the Transaction Date on every save (create, draft edit, amendment), whatever credit
  values were sent, so stale values can never be stored or posted.
* Txn Adjust Types "Pure Wt With Mc&Tax" and "Pure Wt Mc Add.ch & Tax" (2026-12-03) and
  "Direct Receipt In Value" (2026-12-04) are withdrawn: never accepted as a new choice; a
  purchase that already holds one keeps it (readable, editable, amendable while the value
  itself is unchanged). They have no settlement mapping, so a draft under the settlement
  rules cannot be POSTED with one; a historical posted purchase keeps it.
* Cash and Carry needs payments adding up to its Net Payable to be POSTED or AMENDED
  (split payments, 2026-12-08, replacing the single Payment Mode rule of 2026-12-06; a
  Payment Mode sent alone settles nothing); a draft may still be saved without them; Credit
  keeps its optional Payment Mode; cancellation is not affected. The payments themselves:
  tests/test_purchase_payments.py.
* Regression: the Business Model (and stale credit values) change no purchase figure —
  it only decides whether the dealer ledger is touched (tests/test_dealer_ledger.py).
"""
import pytest
from sqlalchemy import text

from app.core.database import engine
from tests.test_purchase_transaction_type import (
    _create, _create_paid, _ctx, _h, _post, _resubmit, gm_line, paid_in_full, payload, piece_line,
)

pytestmark = pytest.mark.asyncio

CC = "Cash and Carry"
WITHDRAWN = [("Metal", "Pure Wt With Mc&Tax"), ("Metal", "Pure Wt Mc Add.ch & Tax"),
             ("Value", "Direct Receipt In Value")]
FIGURES = ["bill_value", "tax_amount", "total_with_tax", "pay_amount", "total_pcs", "gross_wt", "net_wt",
           "pure_wt", "mc_amt", "tot_piece_rate", "hm_tax_value", "tds_amount", "metal_value", "other_charges",
           "gross_value", "charges_wt", "settle_pure_wt", "total_cost_value"]
LINE_FIGURES = ["pure_wt", "mc_amt", "tot_piece_rate", "sub_total", "tax_val", "total_with_tax"]


async def _stored(pid):
    async with engine.connect() as conn:
        return (await conn.execute(text(
            "SELECT business_model, cr_days, credit_date, transaction_date, txn_adjust_type FROM purchases WHERE id=:i"),
            {"i": pid})).one()


# ------------------------------------------------------------------ Cash and Carry
async def test_cash_and_carry_stores_no_credit_period_whatever_was_sent(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create_paid(client, h, payload(c, [piece_line(c)], business_model=CC, cr_days=45,
                                              credit_date="2027-01-15", transaction_date="2026-11-20"))
    assert (p["cr_days"], p["credit_date"]) == (0, "2026-11-20")
    row = await _stored(p["id"])
    assert (row.cr_days, str(row.credit_date)) == (0, "2026-11-20")
    posted = await _post(client, h, p["id"])
    assert (posted["status"], posted["cr_days"], posted["credit_date"]) == ("posted", 0, "2026-11-20")


async def test_credit_keeps_its_credit_values(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit", cr_days=30,
                                         credit_date="2026-12-20", transaction_date="2026-11-20"))
    assert (p["business_model"], p["cr_days"], p["credit_date"]) == ("Credit", 30, "2026-12-20")


async def test_switching_on_a_draft(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit", cr_days=30,
                                         credit_date="2026-12-20", transaction_date="2026-11-20"))
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, business_model=CC))
    assert r.status_code == 200, r.text
    assert (r.json()["business_model"], r.json()["cr_days"], r.json()["credit_date"]) == (CC, 0, "2026-11-20")
    back = _resubmit(r.json(), business_model="Credit", cr_days=10, credit_date="2026-11-30")
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=back)
    assert (r.json()["business_model"], r.json()["cr_days"], r.json()["credit_date"]) == ("Credit", 10, "2026-11-30")


async def test_cash_and_carry_follows_the_transaction_date(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model=CC, transaction_date="2026-11-20"))
    r = await client.put(f"/api/purchases/{p['id']}", headers=h,
                         json=_resubmit(p, transaction_date="2026-11-25", cr_days=7, credit_date="2026-12-31"))
    assert (r.json()["cr_days"], r.json()["credit_date"], r.json()["transaction_date"]) == (0, "2026-11-25", "2026-11-25")


async def test_amendment_cannot_store_stale_credit_values(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create_paid(client, h, payload(
        c, [piece_line(c)], business_model=CC, transaction_date="2026-11-20")))["id"])
    # Only stale credit values sent: nothing to amend (they are normalised away).
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(p, cr_days=60, credit_date="2027-02-01", reason="Credit terms typed by mistake"))
    assert r.status_code == 422 and "No changes to amend" in r.text
    # A posted Credit purchase amended to Cash and Carry loses its credit period.
    q = await _post(client, h, (await _create(client, h, payload(
        c, [piece_line(c)], business_model="Credit", cr_days=30, credit_date="2026-12-20",
        transaction_date="2026-11-20")))["id"])
    r = await client.put(f"/api/purchases/{q['id']}/amend", headers=h,
                         json=_resubmit(q, business_model=CC, payments=paid_in_full(q),
                                        reason="Paid in cash on the day"))
    assert r.status_code == 200, r.text
    assert (r.json()["business_model"], r.json()["cr_days"], r.json()["credit_date"]) == (CC, 0, "2026-11-20")


# ------------------------------------------------------------------ Cash and Carry: payments
async def _post_refused(client, h, p):
    r = await client.post(f"/api/purchases/{p['id']}/post", headers=h)
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "validation_error"
    net = p["pay_amount"]
    assert r.json()["message"] == (f"Cannot post this purchase: Payments total 0.00 but Net Payable is {net}: "
                                   f"{net} still to be paid.")
    d = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (d["status"], d["receipt_no"]) == ("draft", None)


@pytest.mark.parametrize("mode", [None, "", "   ", "Cash"])
async def test_cash_and_carry_draft_saves_without_payments_but_cannot_post(client, admin_token, mode):
    """A Payment Mode sent alone is ignored for Cash and Carry: only payments settle it."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    extra = {} if mode is None else {"payment_mode": mode}
    p = await _create(client, h, payload(c, [piece_line(c)], business_model=CC, **extra))
    assert (p["status"], p["payment_mode"], p["payments"], p["payment_status"]) == ("draft", "", [], "incomplete")
    await _post_refused(client, h, p)


async def test_cash_and_carry_posts_with_payments(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create_paid(client, h, payload(c, [piece_line(c)], business_model=CC), mode="UPI")
    posted = await _post(client, h, p["id"])
    assert (posted["status"], posted["business_model"], posted["payment_mode"]) == ("posted", CC, "UPI")
    assert (posted["payment_status"], posted["payments_total"]) == ("complete", posted["pay_amount"])


async def test_credit_posts_without_payment_mode(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit"))
    posted = await _post(client, h, p["id"])
    assert (posted["status"], posted["payment_mode"]) == ("posted", "")


@pytest.mark.parametrize("mode", ["Credit", "Cash", "Bank Transfer", "UPI", "Cheque", "anything"])
async def test_credit_saves_and_posts_a_blank_payment_mode(client, admin_token, mode):
    """ERP-DEV-007/008: Credit has no Payment Mode; whatever a client sends is saved blank."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit", payment_mode=mode))
    assert p["payment_mode"] == ""
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, payment_mode=mode))
    assert r.status_code == 200 and r.json()["payment_mode"] == "", r.text
    posted = await _post(client, h, p["id"])
    assert (posted["status"], posted["payment_mode"]) == ("posted", "")


async def test_a_credit_draft_holding_a_payment_mode_posts_it_blank(client, admin_token):
    """A Credit draft saved before ERP-DEV-008 may hold a mode: posting clears it."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit"))
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET payment_mode='Cash' WHERE id=:i"), {"i": p["id"]})
    posted = await _post(client, h, p["id"])
    assert posted["payment_mode"] == ""


async def test_amending_a_credit_purchase_clears_a_recorded_payment_mode(client, admin_token):
    """A posted Credit purchase recorded with a mode keeps it until amended; the amendment
    saves it blank and writes the change to the history."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [piece_line(c)], business_model="Credit")))["id"])
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET payment_mode='Bank Transfer' WHERE id=:i"), {"i": p["id"]})
    held = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert held["payment_mode"] == "Bank Transfer"
    body = _resubmit(held, payment_mode="Bank Transfer", reason="Corrected remark")
    body["remark"] = "amended"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200 and r.json()["payment_mode"] == "", r.text
    hist = (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json()
    assert any(e["field"] == "Payment Mode" and e["old_value"] == "Bank Transfer" and e["new_value"] == ""
               for e in hist), hist


async def test_switching_business_model_switches_the_payment_requirement(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit"))
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, business_model=CC))
    assert r.status_code == 200, r.text                      # the draft itself still saves
    await _post_refused(client, h, r.json())
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(r.json(), business_model="Credit"))
    assert r.status_code == 200, r.text
    assert (await _post(client, h, p["id"]))["status"] == "posted"


async def test_removing_the_payments_of_a_cash_and_carry_draft_blocks_posting(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create_paid(client, h, payload(c, [piece_line(c)], business_model=CC))
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=_resubmit(p, payments=[]))
    assert r.status_code == 200 and (r.json()["payment_mode"], r.json()["payments"]) == ("", []), r.text
    await _post_refused(client, h, r.json())


async def test_cancellation_does_not_need_payments(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create_paid(client, h, payload(c, [piece_line(c)], business_model=CC)))["id"])
    async with engine.begin() as conn:      # as a Cash and Carry purchase posted before the rule
        await conn.execute(text("UPDATE purchase_payments SET is_deleted=true WHERE purchase_id=:i"), {"i": p["id"]})
        await conn.execute(text("UPDATE purchases SET payment_mode='' WHERE id=:i"), {"i": p["id"]})
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text


# ------------------------------------------------------------------ withdrawn adjust types
def _ok_type(txn):
    return "Bill Value" if txn == "Value" else "Pure Wt With Mc(Value)"


@pytest.mark.parametrize("txn,adj", WITHDRAWN)
async def test_withdrawn_types_are_refused_for_a_new_purchase(client, admin_token, txn, adj):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h,
                          json=payload(c, [gm_line(c)], txn_type=txn, txn_adjust_type=adj))
    assert r.status_code == 422 and "no longer available" in r.text


@pytest.mark.parametrize("txn,adj", WITHDRAWN)
async def test_withdrawn_types_cannot_be_chosen_on_an_existing_purchase(client, admin_token, txn, adj):
    h = _h(admin_token)
    c = await _ctx(client, h)
    d = await _create(client, h, payload(c, [gm_line(c)], txn_type=txn, txn_adjust_type=_ok_type(txn)))
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=_resubmit(d, txn_adjust_type=adj))
    assert r.status_code == 422 and "no longer available" in r.text
    p = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c)], txn_type=txn, txn_adjust_type=_ok_type(txn))))["id"])
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(p, txn_adjust_type=adj, reason="Adjust type changed"))
    assert r.status_code == 422 and "no longer available" in r.text


async def _set(pid, **cols):
    sets = ", ".join(f"{k}=:{k}" for k in cols)
    async with engine.begin() as conn:
        await conn.execute(text(f"UPDATE purchases SET {sets} WHERE id=:i"), {**cols, "i": pid})


@pytest.mark.parametrize("txn,adj", WITHDRAWN)
async def test_a_draft_holding_a_withdrawn_type_is_kept_but_cannot_post(client, admin_token, txn, adj):
    h = _h(admin_token)
    c = await _ctx(client, h)
    d = await _create(client, h, payload(c, [gm_line(c)], txn_type=txn, txn_adjust_type=_ok_type(txn)))
    await _set(d["id"], txn_adjust_type=adj)                                  # as old data would hold it
    d = (await client.get(f"/api/purchases/{d['id']}", headers=h)).json()
    assert d["txn_adjust_type"] == adj                                        # readable
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=_resubmit(d, remark="edited"))
    assert r.status_code == 200 and r.json()["txn_adjust_type"] == adj        # editable, kept
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)     # no settlement mapping
    assert r.status_code == 422 and f"Txn Adjust Type '{adj}' is no longer available" in r.text
    r = await client.put(f"/api/purchases/{d['id']}", headers=h,
                         json=_resubmit(d, txn_adjust_type=_ok_type(txn)))
    assert r.status_code == 200
    await _post(client, h, d["id"])                                           # posts once replaced


@pytest.mark.parametrize("txn,adj", WITHDRAWN)
async def test_historical_posted_purchase_with_a_withdrawn_type_stays_usable(client, admin_token, txn, adj):
    """A purchase posted before the settlement rules (calc_version NULL, original
    calculation) keeps its withdrawn type: readable, amendable, listed."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c)], txn_type=txn, txn_adjust_type=_ok_type(txn))))["id"])
    await _set(p["id"], txn_adjust_type=adj, calc_version=None, bill_value_by="Net Weight & Value")
    posted = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (posted["txn_adjust_type"], posted["calc_version"]) == (adj, None)
    body = _resubmit(posted, remark="amended remark", reason="Remark corrected")
    for f in ("tax_basis", "tax_type", "tax_detail_sgst_id"):
        body.pop(f)
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["txn_adjust_type"], r.json()["calc_version"]) == (adj, None)   # kept, still historical
    listed = (await client.get("/api/purchases?page_size=200", headers=h)).json()["items"]
    assert any(x["id"] == posted["id"] for x in listed)
    # Moving away from it is allowed; it cannot be chosen again afterwards.
    body = _resubmit(r.json(), txn_adjust_type=_ok_type(txn), reason="Adjust type replaced")
    for f in ("tax_basis", "tax_type", "tax_detail_sgst_id"):
        body.pop(f)
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    body = _resubmit(r.json(), txn_adjust_type=adj, reason="Adjust type restored")
    for f in ("tax_basis", "tax_type", "tax_detail_sgst_id"):
        body.pop(f)
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 422 and "no longer available" in r.text


# ------------------------------------------------------------------ regression: figures unchanged
@pytest.mark.parametrize("adj", ["Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt", "Bill Value", ""])
async def test_business_model_does_not_change_any_figure(client, admin_token, adj):
    """The Business Model (and stale credit values) is not part of the purchase
    calculation: Cash and Carry and Credit give identical figures for each adjust type."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    lines = [gm_line(c)] if adj == "Pure Wt With Charges As Wt" else [gm_line(c), piece_line(c)]
    figures = set()
    for bm, cr in (("Credit", 0), ("Credit", 30), (CC, 45), (CC, 0)):
        p = await _create(client, h, payload(c, lines, business_model=bm, txn_adjust_type=adj, cr_days=cr))
        figures.add((tuple(p[f] for f in FIGURES),
                     tuple(tuple(it[f] for f in LINE_FIGURES) for it in p["items"])))
    assert len(figures) == 1, figures


# ------------------------------------------------------------------ ERP-DEV-065 credit terms
async def test_credit_date_must_follow_from_credit_days(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    ok = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit", cr_days=30,
                                          credit_date="2027-01-11", transaction_date="2026-12-12"))
    assert (ok["cr_days"], ok["credit_date"]) == (30, "2027-01-11")
    for over, field in [({"cr_days": 29}, "cr_days"), ({"credit_date": "2026-12-11", "cr_days": 0}, "credit_date"),
                        ({"cr_days": -1, "credit_date": "2026-12-11"}, "cr_days")]:
        body = payload(c, [piece_line(c)], business_model="Credit", cr_days=30, credit_date="2027-01-11",
                       transaction_date="2026-12-12")
        body.update(over)
        r = await client.post("/api/purchases", headers=h, json=body)
        assert r.status_code == 422 and field in r.json()["details"], (over, r.text)
    # A new Transaction Date must move the Credit Date with it.
    r = await client.put(f"/api/purchases/{ok['id']}", headers=h, json=_resubmit(ok, transaction_date="2026-12-13", credit_date="2027-01-11"))
    assert r.status_code == 422, r.text
    r = await client.put(f"/api/purchases/{ok['id']}", headers=h,
                         json=_resubmit(ok, transaction_date="2026-12-13", credit_date="2027-01-12"))
    assert (r.json()["cr_days"], r.json()["credit_date"]) == (30, "2027-01-12")


async def test_older_inconsistent_credit_terms_are_kept_until_changed(client, admin_token):
    """A purchase saved before the rule keeps its values: an amendment that does not touch
    them is accepted, nothing is recalculated."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], business_model="Credit", cr_days=0,
                                         credit_date="2026-12-12", transaction_date="2026-12-12"))
    async with engine.begin() as conn:     # as stored before ERP-DEV-065
        await conn.execute(text("UPDATE purchases SET credit_date='2026-12-13' WHERE id=:i"), {"i": p["id"]})
    posted = await _post(client, h, p["id"])
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                          json=_resubmit(posted, remark="checked", reason="Remark"))
    assert r.status_code == 200, r.text
    assert (r.json()["cr_days"], r.json()["credit_date"]) == (0, "2026-12-13")
