"""Dealer ledger (owner decisions, 2026-12-04).

* Sign: Credit (+) = the shop owes the dealer; Debit (-) = the dealer owes the shop.
* Balance = imported opening position (dealer master, never written by posting) + the
  dealer's append-only ledger entries.
* A posted Credit purchase adds its Net Payable value and Settlement Pure Wt; Cash and
  Carry adds nothing. Cancellation appends reversals; an amendment appends reversal +
  replacement (and moves the balance on a dealer change). Historical purchases never
  enter the ledger. Posting and its ledger entry are one transaction.
"""
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.database import engine
from tests._required import dealer_required
from tests._unique import uniq
from tests.test_purchase_transaction_type import (
    _create, _create_paid, _ctx, _h, _post, _resubmit, gm_line, igst, paid_in_full, payload, piece_line,
)

pytestmark = pytest.mark.asyncio
D = Decimal
CC = "Cash and Carry"


async def _dealer(client, h, *, credit_value="0", debit_value="0", credit_metal="0", debit_metal="0"):
    run = uniq(6).upper()
    r = await client.post("/api/dealers", headers=h, json={
        "name": f"Ledger Dealer {run}", "short_code": f"LD{run}", "contact_number": "9000000123",
        "credit_value": credit_value, "debit_value": debit_value, "credit_metal": credit_metal,
        "debit_metal": debit_metal, **await dealer_required(client, h)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _balance(client, h, dealer_id):
    r = await client.get(f"/api/purchases/dealer/{dealer_id}/balance", headers=h)
    assert r.status_code == 200, r.text
    b = r.json()
    return b["bal_value"], b["bal_metal"]


async def _entries(pid):
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT id, dealer_id, operation, value, metal, reverses_id, amendment_no, source_ref "
            "FROM dealer_ledger_entries WHERE source_type='purchase' AND source_id=:i ORDER BY id"),
            {"i": pid})).all()
    return [dict(r._mapping) for r in rows]


def _vm(e):
    return (e["operation"], str(D(str(e["value"])).quantize(D("0.01"))), str(D(str(e["metal"])).quantize(D("0.001"))))


async def _dealer_row(dealer_id):
    async with engine.connect() as conn:
        return tuple((await conn.execute(text(
            "SELECT credit_value, debit_value, credit_metal, debit_metal FROM dealers WHERE id=:i"),
            {"i": dealer_id})).one())


async def _amend(client, h, detail, **kw):
    r = await client.put(f"/api/purchases/{detail['id']}/amend", headers=h, json=_resubmit(detail, **kw))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ posting
async def test_credit_purchase_adds_value_and_metal_to_the_opening_balance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="5000", debit_metal="100.5")
    master_before = await _dealer_row(dealer)
    assert await _balance(client, h, dealer) == ("5000.00", "-100.500")      # opening: Cr value, Dr metal
    draft = await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer))
    assert await _entries(draft["id"]) == []                                 # a draft writes nothing
    assert (draft["cr_dr"]["added_value"], draft["cr_dr"]["added_metal"]) == ("50.00", "9.250")  # preview
    p = await _post(client, h, draft["id"])
    (entry,) = await _entries(p["id"])
    assert _vm(entry) == ("post", "50.00", "9.250")                         # + Credit: shop owes dealer
    assert (entry["dealer_id"], entry["source_ref"]) == (dealer, p["receipt_no"])
    assert await _balance(client, h, dealer) == ("5050.00", "-91.250")
    assert await _dealer_row(dealer) == master_before                        # opening never overwritten
    cr = p["cr_dr"]
    assert (cr["previous_value"], cr["previous_metal"]) == ("5000.00", "-100.500")
    assert (cr["curr_txn_value"], cr["curr_txn_metal"]) == ("50.00", "9.250")
    assert (cr["added_value"], cr["added_metal"], cr["bal_value"], cr["bal_metal"]) == \
        ("50.00", "9.250", "5050.00", "-91.250")


async def test_cash_and_carry_leaves_no_outstanding_balance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="700")
    p = await _post(client, h, (await _create_paid(client, h, payload(
        c, [gm_line(c), piece_line(c)], dealer_id=dealer, business_model=CC)))["id"])
    assert await _entries(p["id"]) == []
    assert await _balance(client, h, dealer) == ("700.00", "0.000")
    cr = p["cr_dr"]
    assert (cr["curr_txn_value"], cr["curr_txn_metal"]) == ("1050.00", "9.250")   # settled immediately
    assert (cr["added_value"], cr["added_metal"], cr["bal_value"]) == ("0.00", "0.000", "700.00")


@pytest.mark.parametrize("adj,lines,value,metal", [
    ("Bill Value", "gm", "975.00", "0.000"),                     # value only
    ("Pure Wt With Charges As Wt", "gm", "0.00", "9.750"),       # metal only (9.250 + 50/100)
    ("Pure Wt", "gm0", "0.00", "9.250"),                         # metal only
    ("Pure Wt With Mc(Value)", "gm", "50.00", "9.250"),          # both
])
async def test_adjust_type_decides_metal_value_or_both(client, admin_token, adj, lines, value, metal):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    line = gm_line(c, mc="0") if lines == "gm0" else gm_line(c)
    p = await _post(client, h, (await _create(client, h, payload(c, [line], dealer_id=dealer,
                                                                 txn_adjust_type=adj)))["id"])
    (entry,) = await _entries(p["id"])
    assert _vm(entry) == ("post", value, metal)
    assert await _balance(client, h, dealer) == (value, metal)


async def test_outstanding_value_is_net_payable_after_tds_with_tax(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, debit_value="200")
    p = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c)], dealer_id=dealer, txn_adjust_type="Bill Value With Tax", tds_applicable_amt="975",
        tds_slab_pct="1", **igst(c))))["id"])
    # 975.00 + IGST 29.25 = 1004.25; TDS 1% of 975 = 9.75 -> Net Payable 994.50.
    assert (p["total_with_tax"], p["tds_amount"], p["pay_amount"]) == ("1004.25", "9.75", "994.50")
    assert [_vm(e) for e in await _entries(p["id"])] == [("post", "994.50", "0.000")]
    assert await _balance(client, h, dealer) == ("794.50", "0.000")         # -200 Dr + 994.50 Cr


async def test_refused_or_failed_posting_writes_no_ledger_entry(client, admin_token, monkeypatch):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    bad = await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer, txn_adjust_type=""))
    r = await client.post(f"/api/purchases/{bad['id']}/post", headers=h)
    assert r.status_code == 422 and await _entries(bad["id"]) == []

    # A failure AFTER the ledger entry was added (the audit write) rolls both back.
    from app.modules.purchases import service

    async def boom(*a, **kw):
        raise RuntimeError("audit store unavailable")
    ok = await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer))
    monkeypatch.setattr(service, "record_audit", boom)
    with pytest.raises(RuntimeError):
        await client.post(f"/api/purchases/{ok['id']}/post", headers=h)
    monkeypatch.undo()
    assert await _entries(ok["id"]) == []
    now = (await client.get(f"/api/purchases/{ok['id']}", headers=h)).json()
    assert (now["status"], now["receipt_no"]) == ("draft", None)
    assert await _balance(client, h, dealer) == ("0.00", "0.000")


# ------------------------------------------------------------------ cancellation, amendment
async def test_cancellation_appends_a_reversal(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="100")
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer)))["id"])
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200, r.text
    post, rev = await _entries(p["id"])
    assert _vm(post) == ("post", "50.00", "9.250")
    assert _vm(rev) == ("cancel_reversal", "-50.00", "-9.250") and rev["reverses_id"] == post["id"]
    assert await _balance(client, h, dealer) == ("100.00", "0.000")
    assert r.json()["cr_dr"]["added_value"] == "0.00"


async def test_amendment_appends_reversal_and_replacement(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer)))["id"])
    same = await _amend(client, h, p, remark="no money change", reason="Remark only")
    assert len(await _entries(p["id"])) == 1                                 # nothing outstanding changed
    body = _resubmit(same, reason="Dealer corrected MC")
    body["items"][0]["mc_value"] = "80"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    entries = await _entries(p["id"])
    assert [_vm(e) for e in entries] == [("post", "50.00", "9.250"), ("amend_reversal", "-50.00", "-9.250"),
                                         ("amend", "80.00", "9.250")]
    assert entries[1]["reverses_id"] == entries[0]["id"] and entries[2]["amendment_no"] == entries[1]["amendment_no"]
    assert await _balance(client, h, dealer) == ("80.00", "9.250")


async def test_amendment_to_another_dealer_moves_the_balance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await _dealer(client, h, credit_value="10"), await _dealer(client, h, debit_metal="1")
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=a)))["id"])
    assert await _balance(client, h, a) == ("60.00", "9.250")
    moved = await _amend(client, h, p, dealer_id=b, reason="Billed to the wrong dealer")
    assert await _balance(client, h, a) == ("10.00", "0.000")               # back to its opening
    assert await _balance(client, h, b) == ("50.00", "8.250")               # -1.000 Dr + 9.250
    assert [(e["dealer_id"], _vm(e)) for e in await _entries(p["id"])] == [
        (a, ("post", "50.00", "9.250")), (a, ("amend_reversal", "-50.00", "-9.250")), (b, ("amend", "50.00", "9.250"))]
    assert moved["cr_dr"]["added_value"] == "50.00"


async def test_switching_between_credit_and_cash_and_carry(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer)))["id"])
    cash = await _amend(client, h, p, business_model=CC, payments=paid_in_full(p), reason="Paid on the day")
    assert await _balance(client, h, dealer) == ("0.00", "0.000")
    # Back to Credit: the payments must be removed explicitly (payments: []).
    await _amend(client, h, cash, business_model="Credit", cr_days=15, credit_date="2026-12-05",
                 payments=[], reason="Payment deferred")
    assert [_vm(e) for e in await _entries(p["id"])] == [
        ("post", "50.00", "9.250"), ("amend_reversal", "-50.00", "-9.250"), ("amend", "50.00", "9.250")]
    assert await _balance(client, h, dealer) == ("50.00", "9.250")


async def test_ledger_reconstructs_the_balance_from_opening_plus_entries(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, debit_value="300", credit_metal="2")
    for adj in ("Pure Wt With Mc(Value)", "Bill Value"):
        await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer,
                                                                 txn_adjust_type=adj)))["id"])
    async with engine.connect() as conn:
        value, metal = (await conn.execute(text(
            "SELECT SUM(value), SUM(metal) FROM dealer_ledger_entries WHERE dealer_id=:d"), {"d": dealer})).one()
    assert (D(str(value)), D(str(metal))) == (D("1025.00"), D("9.250"))
    assert await _balance(client, h, dealer) == ("725.00", "11.250")        # -300 + 1025 ; 2 + 9.250


async def test_historical_purchases_never_enter_the_ledger(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="1000")
    p = await _post(client, h, (await _create_paid(client, h, payload(c, [gm_line(c)], dealer_id=dealer,
                                                                      business_model=CC)))["id"])
    async with engine.begin() as conn:                      # as a purchase posted before the ledger
        await conn.execute(text("UPDATE purchase_payments SET is_deleted=true WHERE purchase_id=:i"), {"i": p["id"]})
        await conn.execute(text("UPDATE purchases SET calc_version=NULL, bill_value_by='Net Weight & Value', "
                                "business_model='Credit' WHERE id=:i"), {"i": p["id"]})
    old = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert old["cr_dr"]["in_ledger"] is False and old["cr_dr"]["added_value"] == "0.00"
    await _amend(client, h, old, remark="historical", reason="Remark on old bill")
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Old bill cancelled"})
    assert r.status_code == 200, r.text
    assert await _entries(p["id"]) == []
    assert await _balance(client, h, dealer) == ("1000.00", "0.000")        # only the imported opening
