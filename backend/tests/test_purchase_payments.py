"""Split payments of Cash and Carry purchases (owner decision 2026-12-08).

* A Cash and Carry purchase records one payment row per mode used: Cash, Bank Transfer,
  UPI or Cheque (never "Credit"), each mode at most once, with an optional reference
  (<= 60 characters). Amounts are money: >= 0 on every save, 2 dp ROUND_HALF_UP.
* A draft may hold incomplete payments. POSTING and every AMENDMENT need each amount > 0
  and their total exactly equal to Net Payable (after TDS); under- and over-payment are
  refused. Net Payable 0.00 needs no payment row (and refuses one).
* ``purchases.payment_mode`` of a Cash and Carry purchase is derived from the rows (the one
  mode, "Split" for two or more, "" for none); a sent value is ignored.
* Rows are matched by mode: updated in place, added, or soft-deleted (never recreated).
  ``payments`` omitted keeps the stored rows; [] removes them. A Credit purchase records no
  payments: switching to Credit needs the rows removed explicitly.
* Amendments write each payment change to the change log. No dealer ledger effect.
"""
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests.test_dealer_ledger import _entries
from tests.test_purchase_transaction_type import (
    _create, _create_paid, _ctx, _h, _post, _resubmit, gm_line, paid_in_full, pay, payload, piece_line,
)

pytestmark = pytest.mark.asyncio
CC = "Cash and Carry"
D = Decimal


def _cc(c, lines=None, **hdr):
    """Cash and Carry, Bill Value: one piece line, Net Payable 1000.00."""
    return payload(c, lines or [piece_line(c)], business_model=CC, txn_adjust_type="Bill Value", **hdr)


async def _put(client, h, detail, **kw):
    return await client.put(f"/api/purchases/{detail['id']}", headers=h, json=_resubmit(detail, **kw))


async def _amend(client, h, detail, **kw):
    kw.setdefault("reason", "Payment corrected as per voucher")
    return await client.put(f"/api/purchases/{detail['id']}/amend", headers=h, json=_resubmit(detail, **kw))


async def _post_refused(client, h, pid, needle):
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 422 and r.json()["code"] == "validation_error", r.text
    assert needle in r.json()["message"], r.json()["message"]
    d = (await client.get(f"/api/purchases/{pid}", headers=h)).json()
    assert (d["status"], d["receipt_no"]) == ("draft", None)
    return r


async def _rows(pid):
    async with engine.connect() as conn:
        return [tuple(r) for r in (await conn.execute(text(
            "SELECT id, line_no, mode, amount, reference, is_deleted FROM purchase_payments "
            "WHERE purchase_id=:i ORDER BY id"), {"i": pid})).all()]


async def _history(client, h, pid):
    r = await client.get(f"/api/purchases/{pid}/history", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _modes(detail):
    return [(p["mode"], p["amount"], p["reference"]) for p in detail["payments"]]


# ------------------------------------------------------------------ drafts and posting
async def test_split_payment_posts_when_it_equals_net_payable(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=[pay("400", "Cash"), pay("600", "UPI", " UPI-77881 ")]))
    assert p["pay_amount"] == "1000.00"
    assert _modes(p) == [("Cash", "400.00", ""), ("UPI", "600.00", "UPI-77881")]
    assert [x["line_no"] for x in p["payments"]] == [1, 2]
    assert (p["payment_mode"], p["payments_total"], p["payment_balance"], p["payment_status"]) == (
        "Split", "1000.00", "0.00", "complete")
    posted = await _post(client, h, p["id"])
    assert (posted["status"], posted["payment_mode"]) == ("posted", "Split")
    assert _modes(posted) == _modes(p)
    assert await _entries(p["id"]) == []                       # Cash and Carry: no ledger entry
    listed = (await client.get("/api/purchases", headers=h, params={"search": p["invoice_no"]})).json()["items"]
    assert [row["payment_mode"] for row in listed] == ["Split"]


async def test_single_payment_mode_is_the_summary(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payment_mode="Cash", payments=[pay("1000", "Cheque", "CHQ 4411")]))
    assert p["payment_mode"] == "Cheque"                        # derived; the sent "Cash" is ignored
    assert (await _post(client, h, p["id"]))["payment_mode"] == "Cheque"


@pytest.mark.parametrize("payments,needle,status", [
    ([pay("400", "Cash")], "Payments total 400.00 but Net Payable is 1000.00: 600.00 still to be paid", "incomplete"),
    ([pay("400", "Cash"), pay("600.01", "UPI")],
     "Payments total 1000.01 but Net Payable is 1000.00: 0.01 overpaid", "overpaid"),
    ([], "Payments total 0.00 but Net Payable is 1000.00: 1000.00 still to be paid", "incomplete"),
])
async def test_draft_saves_incomplete_payments_but_cannot_post(client, admin_token, payments, needle, status):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=payments))
    assert (p["status"], p["payment_status"]) == ("draft", status)
    await _post_refused(client, h, p["id"], needle)


async def test_zero_amount_saves_on_a_draft_but_cannot_post(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=[pay("1000", "Cash"), pay("0", "UPI")]))
    assert _modes(p)[1] == ("UPI", "0.00", "")
    await _post_refused(client, h, p["id"], "Payment 2 (UPI): amount must be greater than 0")


async def test_amounts_are_rounded_half_up_to_the_paisa(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=[pay("333.335", "Cash"), pay("666.665", "UPI")]))
    assert [x["amount"] for x in p["payments"]] == ["333.34", "666.67"]
    await _post_refused(client, h, p["id"], "0.01 overpaid")


@pytest.mark.parametrize("payments,needle", [
    ([pay("1000", "Credit")], "Payment 1: 'Credit' is not a Cash and Carry payment mode"),
    ([pay("1000", "Card")], "Payment 1: 'Card' is not a Cash and Carry payment mode"),
    ([pay("500", "UPI"), pay("500", " UPI ")], "UPI is listed twice: each payment mode can be used once"),
])
async def test_invalid_modes_are_refused_on_every_save(client, admin_token, payments, needle):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=_cc(c, payments=payments))
    assert r.status_code == 422 and r.json()["code"] == "validation_error", r.text
    assert needle in r.json()["message"]


@pytest.mark.parametrize("payment", [
    {"mode": "Cash", "amount": "-1"},
    {"mode": "Cash", "amount": "1000", "reference": "x" * 61},
])
async def test_negative_amount_and_long_reference_are_refused(client, admin_token, payment):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=_cc(c, payments=[payment]))
    assert r.status_code == 422, r.text


async def test_zero_net_payable_needs_no_payment(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    body = payload(c, [gm_line(c, mc="0")], business_model=CC, txn_adjust_type="Pure Wt")
    p = await _create(client, h, {**body, "payments": [pay("10", "Cash")]})
    assert p["pay_amount"] == "0.00"
    await _post_refused(client, h, p["id"], "No payments are needed: Net Payable is 0.00. Remove the payment rows")
    r = await _put(client, h, p, payments=[])
    assert r.status_code == 200 and r.json()["payment_status"] == "not_required", r.text
    posted = await _post(client, h, p["id"])
    assert (posted["status"], posted["payment_mode"], posted["payments"]) == ("posted", "", [])


async def test_tds_reduces_what_must_be_paid(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, tds_applicable_amt="1000", tds_slab_pct="1"))
    assert p["pay_amount"] == "990.00"
    await _post_refused(client, h, p["id"], "Net Payable is 990.00")
    r = await _put(client, h, p, payments=[pay("490", "Cash"), pay("500", "Bank Transfer")])
    assert r.status_code == 200, r.text
    assert (await _post(client, h, p["id"]))["payment_status"] == "complete"


# ------------------------------------------------------------------ Credit purchases
async def test_credit_purchase_records_no_payments(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(
        c, [piece_line(c)], txn_adjust_type="Bill Value", payments=[pay("1000", "Cash")]))
    assert r.status_code == 422 and "Payments can be recorded only for Cash and Carry purchases" in r.text
    # A Credit purchase has no Payment Mode (ERP-DEV-008): a sent value is saved blank.
    p = await _create(client, h, payload(c, [piece_line(c)], payment_mode="Bank Transfer", payments=[]))
    assert (p["payment_mode"], p["payments"], p["payment_status"]) == ("", [], "not_applicable")


async def test_switching_a_draft_to_credit_needs_the_payments_removed(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=[pay("400", "Cash"), pay("600", "UPI")]))
    r = await _put(client, h, p, business_model="Credit")
    assert r.status_code == 422, r.text
    assert "remove the payments (Cash 400.00, UPI 600.00) before switching to Credit" in r.json()["message"]
    assert len([x for x in await _rows(p["id"]) if not x[5]]) == 2          # nothing changed
    r = await _put(client, h, p, business_model="Credit", payment_mode="", payments=[])
    assert r.status_code == 200, r.text
    assert (r.json()["business_model"], r.json()["payments"], r.json()["payment_mode"]) == ("Credit", [], "")
    assert [x[5] for x in await _rows(p["id"])] == [True, True]             # soft-deleted, kept
    # And back to Cash and Carry: the payments are entered again.
    r = await _put(client, h, r.json(), business_model=CC, payments=paid_in_full(r.json(), "UPI"))
    assert r.status_code == 200 and r.json()["payment_mode"] == "UPI", r.text


# ------------------------------------------------------------------ reconciliation by mode
async def test_rows_are_matched_by_mode_and_never_recreated(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=[pay("400", "Cash"), pay("600", "UPI")]))
    ids = {x["mode"]: x["id"] for x in p["payments"]}
    # Swap the amounts, listed in another order: same rows, updated in place.
    r = await _put(client, h, p, payments=[pay("400", "UPI", "U-1"), pay("600", "Cash")])
    assert r.status_code == 200, r.text
    assert {x["mode"]: (x["id"], x["amount"], x["reference"]) for x in r.json()["payments"]} == {
        "Cash": (ids["Cash"], "600.00", ""), "UPI": (ids["UPI"], "400.00", "U-1")}
    # Drop UPI, add Cheque: UPI is soft-deleted, Cheque is a new row with the next line no.
    r = await _put(client, h, r.json(), payments=[pay("600", "Cash"), pay("400", "Cheque")])
    assert r.status_code == 200, r.text
    assert [(x["mode"], x["line_no"]) for x in r.json()["payments"]] == [("Cash", 1), ("Cheque", 3)]
    # UPI again: a new row (the soft-deleted one stays as it was).
    r = await _put(client, h, r.json(), payments=[pay("600", "Cash"), pay("400", "UPI")])
    assert r.status_code == 200, r.text
    rows = await _rows(p["id"])
    assert [(x[2], x[1], bool(x[5])) for x in rows] == [
        ("Cash", 1, False), ("UPI", 2, True), ("Cheque", 3, True), ("UPI", 4, False)]
    # Omitting payments keeps them.
    r = await _put(client, h, r.json(), remark="no payment change")
    assert r.status_code == 200 and _modes(r.json()) == [("Cash", "600.00", ""), ("UPI", "400.00", "")]


async def test_deleting_a_draft_soft_deletes_its_payments(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, _cc(c, payments=[pay("1000", "Cash")]))
    assert (await client.delete(f"/api/purchases/{p['id']}", headers=h)).status_code == 204
    assert [bool(x[5]) for x in await _rows(p["id"])] == [True]


# ------------------------------------------------------------------ amendments
async def test_amendment_changes_payments_and_logs_each_change(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, _cc(c, payments=[pay("1000", "Cash")])))["id"])
    before = await _history(client, h, p["id"])
    r = await _amend(client, h, p, payments=[pay("300", "Cash"), pay("700", "Bank Transfer", "NEFT 9921")])
    assert r.status_code == 200, r.text
    a = r.json()
    assert (a["payment_mode"], a["amendment_count"], a["payment_status"]) == ("Split", 1, "complete")
    new = [(x["change_type"], x["field"], x["old_value"], x["new_value"])
           for x in await _history(client, h, p["id"]) if x not in before]
    assert ("update", "Payment (Cash)", "1000.00", "300.00") in new
    assert ("add_payment", "Payment (Bank Transfer)", "", "Bank Transfer 700.00 (ref NEFT 9921)") in new
    assert ("update", "Payment Mode", "Cash", "Split") in new
    r = await _amend(client, h, a, payments=[pay("1000", "Bank Transfer", "NEFT 9921")])
    assert r.status_code == 200, r.text
    new = [(x["change_type"], x["field"], x["old_value"], x["new_value"]) for x in await _history(client, h, p["id"])]
    assert ("remove_payment", "Payment (Cash)", "Cash 300.00", "removed") in new
    assert (r.json()["payment_mode"], r.json()["amendment_count"]) == ("Bank Transfer", 2)
    assert await _entries(p["id"]) == []


async def test_amendment_changing_net_payable_needs_the_payments_changed(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, _cc(c, payments=[pay("1000", "Cash")])))["id"])
    rows, history = await _rows(p["id"]), await _history(client, h, p["id"])
    body = _resubmit(p, reason="Two more pieces")
    body["items"][0]["pcs"] = 6                                   # 6 x 250 = 1500.00
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 422, r.text
    assert "Payments total 1000.00 but Net Payable is 1500.00: 500.00 still to be paid" in r.json()["message"]
    assert await _rows(p["id"]) == rows and await _history(client, h, p["id"]) == history   # nothing written
    body["payments"] = [pay("1000", "Cash"), pay("500", "UPI")]
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["pay_amount"], r.json()["payments_total"]) == ("1500.00", "1500.00")
    new = [(x["change_type"], x["field"], x["new_value"]) for x in await _history(client, h, p["id"])]
    assert ("add_payment", "Payment (UPI)", "UPI 500.00") in new          # the mode is shown as entered


async def test_refused_payment_amendment_writes_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, _cc(c, payments=[pay("1000", "Cash")])))["id"])
    rows, history = await _rows(p["id"]), await _history(client, h, p["id"])
    for payments in ([pay("400", "Cash")], [pay("1000", "Cash"), pay("1", "UPI")], [], [pay("1000", "Credit")]):
        r = await _amend(client, h, p, payments=payments)
        assert r.status_code == 422, r.text
    assert await _rows(p["id"]) == rows and await _history(client, h, p["id"]) == history
    d = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (d["payment_mode"], d["amendment_count"]) == ("Cash", 0)


async def test_amendment_from_cash_and_carry_to_credit(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, _cc(c, payments=[pay("400", "Cash"), pay("600", "UPI")])))["id"])
    r = await _amend(client, h, p, business_model="Credit", reason="Dealer allowed credit")
    assert r.status_code == 422 and "before switching to Credit" in r.text
    assert await _entries(p["id"]) == []
    r = await _amend(client, h, p, business_model="Credit", payment_mode="", payments=[],
                     reason="Dealer allowed credit")
    assert r.status_code == 200, r.text
    assert (r.json()["business_model"], r.json()["payments"]) == ("Credit", [])
    assert [e["operation"] for e in await _entries(p["id"])] == ["amend"]        # now owed to the dealer


async def test_purchase_recorded_with_a_single_payment_mode(client, admin_token):
    """A Cash and Carry purchase posted before split payments: its single Payment Mode is
    shown (``recorded_payment_mode``) but is not a payment; an amendment must enter them."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create_paid(client, h, _cc(c)))["id"])
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchase_payments SET is_deleted=true WHERE purchase_id=:i"), {"i": p["id"]})
        await conn.execute(text("UPDATE purchases SET payment_mode='Bank Transfer' WHERE id=:i"), {"i": p["id"]})
    d = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (d["payment_mode"], d["recorded_payment_mode"], d["payments"], d["payment_status"]) == (
        "Bank Transfer", "Bank Transfer", [], "incomplete")
    r = await _amend(client, h, d, remark="corrected")
    assert r.status_code == 422 and "1000.00 still to be paid" in r.text
    r = await _amend(client, h, d, remark="corrected", payments=paid_in_full(d, "Bank Transfer"))
    assert r.status_code == 200, r.text
    assert (r.json()["payment_mode"], r.json()["recorded_payment_mode"], r.json()["payment_status"]) == (
        "Bank Transfer", None, "complete")


async def test_cancellation_keeps_the_payments(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, _cc(c, payments=[pay("400", "Cash"), pay("600", "UPI")])))["id"])
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], _modes(r.json())) == ("cancelled", _modes(p))
