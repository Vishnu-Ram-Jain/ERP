"""Dealer Transactions (ERP-DEV-034, owner decisions 2026-12-09; D-A to D-D approved).

* Settle the opening balance and posted Credit purchases, partly or fully, with money and/or
  metal, as a Pay (Credit balances) or a Receive (Debit balances).
* Conversion rate R per ledger gram (default today's 99.9 rate): metal settled with money
  costs round2(g x R); value settled with metal costs round3(Rs / R) pure.
* Money rows and metal rows must equal what changes hands. No over-settlement, no advances.
* Append-only ledger: post, edit (reversal + new version), cancel (reversal).
* Safeguards on purchase amendment / cancellation and on the dealer's opening balance.
"""
import asyncio
import re
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.database import engine
from app.modules.purchases.receipts import dealer_code
from tests._required import dealer_required
from tests.test_dealer_ledger import _balance, _dealer
from tests.test_purchase_lifecycle import _employee_token
from tests.test_purchase_transaction_type import _create, _ctx, _create_paid, _h, _post, _resubmit, gm_line, payload

pytestmark = pytest.mark.asyncio
D = Decimal
URL = "/api/dealer-transactions"


def _key():
    return f"dt-{uuid.uuid4().hex}"


def opening(**amounts):
    return {"target": "opening", **{k: str(v) for k, v in amounts.items()}}


def purchase(pid, **amounts):
    return {"target": "purchase", "purchase_id": pid, **{k: str(v) for k, v in amounts.items()}}


def cash(amount, mode="Cash", reference=""):
    return {"mode": mode, "amount": str(amount), "reference": reference}


def metal(gross, purity="99.9"):
    return {"gross_wt": str(gross), "purity_pct": str(purity)}


async def _save(client, h, dealer, allocations, *, direction="pay", payments=(), metals=(), rate=None,
                key=None, status=201, **extra):
    body = {"dealer_id": dealer, "direction": direction, "allocations": allocations,
            "payments": list(payments), "metals": list(metals), **extra}
    if rate is not None:
        body["conversion_rate"] = str(rate)
    r = await client.post(URL, headers={**h, "Idempotency-Key": key or _key()}, json=body)
    assert r.status_code == status, r.text
    return r.json()


async def _outstanding(client, h, dealer, **params):
    r = await client.get(f"{URL}/outstanding", headers=h, params={"dealer_id": dealer, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def _txn_entries(txn_id):
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT id, operation, value, metal, reverses_id, amendment_no, source_ref FROM dealer_ledger_entries "
            "WHERE source_type='dealer_txn' AND source_id=:i ORDER BY id"), {"i": txn_id})).all()
    return [(r.operation, str(D(str(r.value)).quantize(D("0.01"))), str(D(str(r.metal)).quantize(D("0.001"))),
             r.reverses_id, r.amendment_no) for r in rows]


async def _count(table):
    async with engine.connect() as conn:
        return (await conn.execute(text(f"SELECT COUNT(*) FROM {table}"))).scalar_one()


async def _credit_purchase(client, h, c, dealer, **line):
    """A posted Credit purchase leaving 50.00 Cr value and 9.250 g Cr metal (Pure Wt With Mc(Value))."""
    return await _post(client, h, (await _create(client, h, payload(c, [gm_line(c, **line)], dealer_id=dealer)))["id"])


def _reconciles(o):
    """Dealer balance (opening + all entries) = sum of the remaining rows."""
    v = sum((D(r["remaining_value"]) for r in o["rows"]), D(0))
    m = sum((D(r["remaining_metal"]) for r in o["rows"]), D(0))
    return (D(o["balance_value"]), D(o["balance_metal"])) == (v, m)


# ------------------------------------------------------------------ G. the owner's worked example
async def test_worked_example(client, admin_token):
    """1,257.50 Cr / 9.250 g Cr; settle 1,000 cash, 5 g metal and 2 g paid in cash at 95/g:
    money 1,190, metal 5 g, ledger -1,000 and -7.000 g, remaining 257.50 Cr / 2.250 g Cr."""
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="1257.50", credit_metal="9.250")
    o = await _outstanding(client, h, dealer)
    assert [(r["ref"], r["remaining_value"], r["remaining_metal"]) for r in o["rows"]] == \
        [("Opening Balance", "1257.50", "9.250")]
    t = await _save(client, h, dealer, [opening(value_by_money=1000, metal_by_metal=5, metal_by_money=2)],
                    payments=[cash("1190")], metals=[metal("5.005", "99.9")], rate="95")
    assert re.fullmatch(r"DT\d{4}[A-Z]{3}\d{4,}", t["txn_no"])
    assert (t["status"], t["version"], t["direction"]) == ("active", 1, "pay")
    cur = t["current"]
    assert (cur["money_total"], cur["metal_total"]) == ("1190.00", "5.000")
    assert (cur["value_movement"], cur["metal_movement"]) == ("-1000.00", "-7.000")
    assert [e[:3] for e in await _txn_entries(t["id"])] == [("dt_post", "-1000.00", "-7.000")]
    assert cur["allocations"][0]["ledger_entry_id"] is not None
    assert await _balance(client, h, dealer) == ("257.50", "2.250")
    o = await _outstanding(client, h, dealer)
    (row,) = o["rows"]
    assert (row["settled_value"], row["settled_metal"], row["remaining_value"], row["remaining_metal"]) == \
        ("-1000.00", "-7.000", "257.50", "2.250")
    assert _reconciles(o)


async def test_transaction_id_is_dt_fy_dealer_code_and_shop_wide_counter(client, admin_token):
    h = _h(admin_token)
    d1 = await _dealer(client, h, credit_value="100")
    d2 = await _dealer(client, h, credit_value="100")
    a = await _save(client, h, d1, [opening(value_by_money=10)], payments=[cash(10)], txn_date="2026-12-09")
    b = await _save(client, h, d2, [opening(value_by_money=10)], payments=[cash(10)], txn_date="2026-12-09")
    assert a["txn_no"][:9] == "DT2627" + dealer_code(a["short_code"])  # first 3 letters of the Short Code
    assert int(b["txn_no"][9:]) == int(a["txn_no"][9:]) + 1          # one counter for the whole shop
    assert len(a["txn_no"][9:]) >= 4


# ------------------------------------------------------------------ A/B. outstanding rows
async def test_outstanding_lists_only_posted_credit_purchases_oldest_first(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="10")
    newer = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c)], dealer_id=dealer, transaction_date="2026-11-25")))["id"])
    older = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c)], dealer_id=dealer, transaction_date="2026-11-21")))["id"])
    await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer))                       # draft
    await _post(client, h, (await _create_paid(client, h, payload(
        c, [gm_line(c)], dealer_id=dealer, business_model="Cash and Carry")))["id"])        # Cash and Carry
    gone = await _credit_purchase(client, h, c, dealer)
    r = await client.post(f"/api/purchases/{gone['id']}/cancel", headers=h, json={"reason": "Wrong bill entered"})
    assert r.status_code == 200, r.text                                                     # cancelled
    o = await _outstanding(client, h, dealer)
    assert [r["ref"] for r in o["rows"]] == ["Opening Balance", older["receipt_no"], newer["receipt_no"]]
    assert o["rows"][1]["original_value"] == "50.00" and o["rows"][1]["original_metal"] == "9.250"
    assert (o["balance_value"], o["balance_metal"]) == ("110.00", "18.500")
    assert _reconciles(o)


async def test_partial_then_full_settlement_of_a_purchase(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    p = await _credit_purchase(client, h, c, dealer)
    await _save(client, h, dealer, [purchase(p["id"], value_by_money=20, metal_by_metal="4.25")],
                payments=[cash(20, "UPI", "UTR123")], metals=[metal("4.25", "100")])
    (row,) = (await _outstanding(client, h, dealer))["rows"]
    assert (row["remaining_value"], row["remaining_metal"]) == ("30.00", "5.000")
    await _save(client, h, dealer, [purchase(p["id"], value_by_money=30, metal_by_metal=5)],
                payments=[cash(10), cash(20, "Bank Transfer")], metals=[metal("5.405", "92.5")])  # 5.000 pure
    o = await _outstanding(client, h, dealer)
    assert o["rows"] == [] and await _balance(client, h, dealer) == ("0.00", "0.000")
    assert _reconciles(o)


# ------------------------------------------------------------------ D. directions
async def test_receive_settles_a_debit_balance_and_pay_cannot(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, debit_value="500", debit_metal="3")
    r = await _save(client, h, dealer, [opening(value_by_money=100)], payments=[cash(100)], status=422)
    assert "settles only Cr" in r["message"]
    t = await _save(client, h, dealer, [opening(value_by_money=200, metal_by_metal="1.5")], direction="receive",
                    payments=[cash(200, "Cheque", "CHQ 0042")], metals=[metal("1.5", "100")])
    assert t["current"]["value_movement"] == "200.00" and t["current"]["metal_movement"] == "1.500"
    assert await _balance(client, h, dealer) == ("-300.00", "-1.500")
    r = await _save(client, h, dealer, [opening(value_by_money=301)], direction="receive", payments=[cash(301)],
                    status=422)
    assert "more than" in r["message"]


# ------------------------------------------------------------------ H. validation
async def test_over_settlement_and_advances_are_refused_and_write_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="100")
    p = await _credit_purchase(client, h, c, dealer)
    before = (await _count("dealer_ledger_entries"), await _count("dealer_transactions"))
    r = await _save(client, h, dealer, [opening(value_by_money="100.01")], payments=[cash("100.01")], status=422)
    assert "Advances are not allowed" in r["message"]
    r = await _save(client, h, dealer, [purchase(p["id"], metal_by_metal="9.251")], metals=[metal("9.251", 100)],
                    status=422)
    assert "more than" in r["details"]["field_errors"]["allocations.0"]
    r = await _save(client, h, dealer, [opening(metal_by_metal=1)], metals=[metal(1, 100)], status=422)
    assert "no metal outstanding" in r["details"]["field_errors"]["allocations.0"]                       # no metal outstanding on the opening
    r = await _save(client, h, dealer, [purchase(999999, value_by_money=1)], payments=[cash(1)], status=422)
    assert "nothing outstanding" in r["details"]["field_errors"]["allocations.0"]
    r = await _save(client, h, dealer, [opening(value_by_money=10), opening(value_by_money=5)],
                    payments=[cash(15)], status=422)
    assert "only once" in r["details"]["field_errors"]["allocations.1"]
    r = await _save(client, h, dealer, [opening()], status=422)
    assert "enter an amount" in r["details"]["field_errors"]["allocations.0"]
    other = await _dealer(client, h, credit_value="100")
    r = await _save(client, h, other, [purchase(p["id"], value_by_money=1)], payments=[cash(1)], status=422)
    assert "nothing outstanding" in r["details"]["field_errors"]["allocations.0"]       # another dealer's purchase
    assert (await _count("dealer_ledger_entries"), await _count("dealer_transactions")) == before


async def test_money_and_metal_must_match_what_changes_hands(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="1000", credit_metal="10")
    r = await _save(client, h, dealer, [opening(value_by_money=500)], payments=[cash(499)], status=422)
    assert "500.00" in r["details"]["field_errors"]["payments"]
    r = await _save(client, h, dealer, [opening(value_by_money=500)], payments=[cash(300), cash(200)], status=422)
    assert "twice" in r["details"]["field_errors"]["payments.1.mode"]
    r = await _save(client, h, dealer, [opening(value_by_money=500)], payments=[cash(500, "Gold")], status=422)
    assert "payment mode" in r["details"]["field_errors"]["payments.0.mode"]
    r = await _save(client, h, dealer, [opening(value_by_money=500)], payments=[cash(500, reference="x" * 61)],
                    status=422)                                       # reference: at most 60 characters
    r = await _save(client, h, dealer, [opening(metal_by_metal=2)], metals=[metal(2, "92.5")], status=422)
    assert "2.000 g" in r["details"]["field_errors"]["metals"] and "1.850 g" in r["details"]["field_errors"]["metals"]
    r = await _save(client, h, dealer, [opening(value_by_money=100)], payments=[cash(100)], metals=[metal(1)],
                    status=422)
    assert "0.000 g" in r["details"]["field_errors"]["metals"]
    await _save(client, h, dealer, [opening(value_by_money=500)], payments=[cash(300), cash(200, "UPI")])


# ------------------------------------------------------------------ E. conversion
async def test_conversion_both_ways_with_rounding(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="1000", credit_metal="10")
    # 100.00 of value settled with metal at 95.50/g -> 1.04712... -> 1.047 g pure;
    # 1.333 g settled with money -> 1.333 x 95.50 = 127.3015 -> 127.30.
    t = await _save(client, h, dealer, [opening(value_by_metal=100, metal_by_money="1.333")], rate="95.50",
                    payments=[cash("127.30")], metals=[metal("1.047", 100)])
    assert t["conversion_rate"] == "95.50" and t["current"]["allocations"][0]["conversion_rate"] == "95.50"
    assert (t["current"]["value_movement"], t["current"]["metal_movement"]) == ("-100.00", "-1.333")
    assert await _balance(client, h, dealer) == ("900.00", "8.667")


async def test_rate_defaults_to_the_days_99_9_rate_or_must_be_entered(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_metal="10")
    r = await _save(client, h, dealer, [opening(metal_by_money=1)], payments=[cash(1)], txn_date="2026-01-02",
                    status=422)
    assert "conversion rate" in r["details"]["field_errors"]["conversion_rate"]
    r = await client.put("/api/metal-rates/daily", headers=h, json={"rate_date": "2026-01-03", "base_rate": "150"})
    assert r.status_code == 200, r.text
    t = await _save(client, h, dealer, [opening(metal_by_money=1)], payments=[cash(150)], txn_date="2026-01-03")
    assert t["conversion_rate"] == "150.00"
    r = await client.post(URL, headers={**h, "Idempotency-Key": _key()}, json={
        "dealer_id": dealer, "direction": "pay", "allocations": [opening(metal_by_money=1)],
        "payments": [cash(0)], "conversion_rate": "0"})
    assert r.status_code == 422                                            # rate and amounts must be > 0


async def test_no_tds_is_deducted_at_settlement(client, admin_token):
    """D9: the money paid equals the value settled; TDS belongs to the purchase only."""
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="10000")
    t = await _save(client, h, dealer, [opening(value_by_money=10000)], payments=[cash(10000)])
    assert t["current"]["money_total"] == "10000.00" and t["value_settled"] == "10000.00"


# ------------------------------------------------------------------ idempotency
async def test_idempotency_key_replays_and_refuses_reuse(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="100")
    key = _key()
    body = {"dealer_id": dealer, "direction": "pay", "allocations": [opening(value_by_money=10)],
            "payments": [cash(10)]}
    first = await client.post(URL, headers={**h, "Idempotency-Key": key}, json=body)
    again = await client.post(URL, headers={**h, "Idempotency-Key": key}, json=body)
    assert first.status_code == again.status_code == 201
    assert again.headers.get("Idempotent-Replayed") == "true" and again.json()["id"] == first.json()["id"]
    other = await client.post(URL, headers={**h, "Idempotency-Key": key},
                              json={**body, "allocations": [opening(value_by_money=11)], "payments": [cash(11)]})
    assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"
    missing = await client.post(URL, headers=h, json=body)
    assert missing.status_code == 422
    assert await _balance(client, h, dealer) == ("90.00", "0.000")


# ------------------------------------------------------------------ K. edit and cancel
async def test_edit_reverses_and_reposts_as_a_new_version(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="100")
    p = await _credit_purchase(client, h, c, dealer)
    t = await _save(client, h, dealer, [opening(value_by_money=60)], payments=[cash(60)])
    # The Edit form sees the rows as if this transaction were not there.
    o = await _outstanding(client, h, dealer, exclude_txn_id=t["id"])
    assert o["rows"][0]["remaining_value"] == "100.00"
    body = {"version": 1, "reason": "Paid part to the purchase", "remark": "corrected",
            "allocations": [opening(value_by_money=40), purchase(p["id"], value_by_money=50)],
            "payments": [cash(90)]}
    r = await client.put(f"{URL}/{t['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["version"], e["txn_no"], e["remark"]) == (2, t["txn_no"], "corrected")
    entries = await _txn_entries(t["id"])
    assert [x[:3] for x in entries] == [("dt_post", "-60.00", "0.000"), ("dt_amend_rev", "60.00", "0.000"),
                                        ("dt_amend", "-40.00", "0.000"), ("dt_amend", "-50.00", "0.000")]
    assert entries[1][3] == (await _ledger_ids(t["id"]))[0] and entries[1][4] == 2
    assert await _balance(client, h, dealer) == ("60.00", "9.250")
    assert [v["version"] for v in e["versions"]] == [1, 2]
    assert e["versions"][0]["money_total"] == "60.00"                   # the earlier version is kept
    assert [x["action"] for x in e["history"]] == ["create", "amend"]
    assert e["history"][1]["reason"] == "Paid part to the purchase"
    stale = await client.put(f"{URL}/{t['id']}", headers=h, json=body)
    assert stale.status_code == 409 and "changed by someone else" in stale.json()["message"]
    same = await client.put(f"{URL}/{t['id']}", headers=h, json={**body, "version": 2})
    assert same.status_code == 422 and "Nothing to save" in same.json()["message"]
    short = await client.put(f"{URL}/{t['id']}", headers=h, json={**body, "version": 2, "reason": "no"})
    assert short.status_code == 422                                     # a reason is required


async def _ledger_ids(txn_id):
    async with engine.connect() as conn:
        return list((await conn.execute(text(
            "SELECT id FROM dealer_ledger_entries WHERE source_type='dealer_txn' AND source_id=:i ORDER BY id"),
            {"i": txn_id})).scalars())


async def test_edit_cannot_over_settle_or_change_dealer_or_direction(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="100")
    t = await _save(client, h, dealer, [opening(value_by_money=60)], payments=[cash(60)])
    await _save(client, h, dealer, [opening(value_by_money=30)], payments=[cash(30)])
    r = await client.put(f"{URL}/{t['id']}", headers=h, json={
        "version": 1, "reason": "Typing mistake", "allocations": [opening(value_by_money=71)], "payments": [cash(71)]})
    assert r.status_code == 422 and "more than the 70.00 Cr" in r.json()["message"]
    r = await client.put(f"{URL}/{t['id']}", headers=h, json={
        "version": 1, "reason": "Typing mistake", "allocations": [opening(value_by_money=70)], "payments": [cash(70)],
        "dealer_id": 1, "direction": "receive"})
    assert r.status_code == 200                                       # dealer / direction are not editable
    assert (r.json()["dealer_id"], r.json()["direction"]) == (dealer, "pay")
    assert await _balance(client, h, dealer) == ("0.00", "0.000")


async def test_cancel_reverses_and_is_final(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="100")
    t = await _save(client, h, dealer, [opening(value_by_money=60)], payments=[cash(60)])
    r = await client.post(f"{URL}/{t['id']}/cancel", headers=h, json={"version": 1, "reason": "Cheque bounced"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["cancel_reason"]) == ("cancelled", "Cheque bounced")
    assert [x[:3] for x in await _txn_entries(t["id"])] == [("dt_post", "-60.00", "0.000"),
                                                             ("dt_cancel_rev", "60.00", "0.000")]
    assert await _balance(client, h, dealer) == ("100.00", "0.000")
    again = await client.post(f"{URL}/{t['id']}/cancel", headers=h, json={"version": 1, "reason": "Cheque bounced"})
    assert again.status_code == 409 and "cannot be cancelled again" in again.json()["message"]
    edit = await client.put(f"{URL}/{t['id']}", headers=h, json={
        "version": 1, "reason": "Late fix", "allocations": [opening(value_by_money=10)], "payments": [cash(10)]})
    assert edit.status_code == 409 and "cannot be edited" in edit.json()["message"]
    assert (await client.get(f"{URL}/{t['id']}", headers=h)).json()["txn_no"] == t["txn_no"]   # kept


# ------------------------------------------------------------------ L. purchase and opening safeguards
async def test_purchase_amendment_cannot_drop_below_what_is_settled(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    p = await _credit_purchase(client, h, c, dealer)                    # 50.00 Cr / 9.250 g Cr
    t = await _save(client, h, dealer, [purchase(p["id"], value_by_money=30)], payments=[cash(30)])
    body = _resubmit(p, reason="Making charges corrected")
    body["items"][0]["mc_value"] = "10"                                 # value would become 10.00 < 30.00 settled
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"] and "value 30.00 Cr" in r.json()["message"]
    body["items"][0]["mc_value"] = "80"                                 # an increase adds outstanding
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    (row,) = (await _outstanding(client, h, dealer))["rows"]
    assert (row["original_value"], row["settled_value"], row["remaining_value"]) == ("80.00", "-30.00", "50.00")
    other = await _dealer(client, h)
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                         json=_resubmit(r.json(), reason="Wrong dealer chosen", dealer_id=other))
    assert r.status_code == 409 and "dealer cannot change" in r.json()["message"]


async def test_purchase_cannot_be_cancelled_while_settled(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    p = await _credit_purchase(client, h, c, dealer)
    t = await _save(client, h, dealer, [purchase(p["id"], metal_by_metal=1)], metals=[metal(1, 100)])
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"]
    assert (await client.post(f"{URL}/{t['id']}/cancel", headers=h,
                              json={"version": 1, "reason": "Entered by mistake"})).status_code == 200
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned to dealer"})
    assert r.status_code == 200, r.text
    assert await _balance(client, h, dealer) == ("0.00", "0.000")


async def test_opening_balance_cannot_drop_below_what_is_settled(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="1000")
    await _save(client, h, dealer, [opening(value_by_money=400)], payments=[cash(400)])
    d = (await client.get(f"/api/dealers/{dealer}", headers=h)).json()
    base = {"name": d["name"], "short_code": d["short_code"], "contact_number": d["contact_number"],
            **await dealer_required(client, h)}
    r = await client.put(f"/api/dealers/{dealer}", headers=h, json={**base, "credit_value": "300"})
    assert r.status_code == 409 and "opening value 400.00 Cr is settled" in r.json()["message"]
    r = await client.put(f"/api/dealers/{dealer}", headers=h, json={**base, "debit_value": "50"})
    assert r.status_code == 409                                          # would change side to Dr
    r = await client.put(f"/api/dealers/{dealer}", headers=h, json={**base, "credit_value": "1500"})
    assert r.status_code == 200, r.text                                  # an increase is allowed
    assert await _balance(client, h, dealer) == ("1100.00", "0.000")


# ------------------------------------------------------------------ N. permissions
async def test_permissions(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="100")
    t = await _save(client, h, dealer, [opening(value_by_money=10)], payments=[cash(10)])
    none = _h(await _employee_token(client, h, []))
    assert (await client.get(URL, headers=none)).status_code == 403
    assert (await client.get(f"{URL}/outstanding", headers=none, params={"dealer_id": dealer})).status_code == 403
    reader = _h(await _employee_token(client, h, ["dealer_transaction:read"]))
    assert (await client.get(URL, headers=reader)).status_code == 200
    assert (await client.get(f"{URL}/{t['id']}", headers=reader)).status_code == 200
    r = await client.post(URL, headers={**reader, "Idempotency-Key": _key()}, json={
        "dealer_id": dealer, "direction": "pay", "allocations": [opening(value_by_money=1)], "payments": [cash(1)]})
    assert r.status_code == 403
    assert (await client.post(f"{URL}/{t['id']}/cancel", headers=reader,
                              json={"version": 1, "reason": "Not allowed"})).status_code == 403
    adder = _h(await _employee_token(client, h, ["dealer_transaction:create"]))
    await _save(client, adder, dealer, [opening(value_by_money=1)], payments=[cash(1)])
    assert (await client.put(f"{URL}/{t['id']}", headers=adder, json={
        "version": 1, "reason": "Not allowed", "allocations": [opening(value_by_money=2)],
        "payments": [cash(2)]})).status_code == 403
    perms = {p["code"] for p in (await client.get("/api/rbac/permissions", headers=h)).json()}
    assert {"dealer_transaction:read", "dealer_transaction:create", "dealer_transaction:update",
            "dealer_transaction:cancel"} <= perms


# ------------------------------------------------------------------ M. history list
async def test_list_filters_and_totals(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="1000", debit_metal="5")
    a = await _save(client, h, dealer, [opening(value_by_money=100)], payments=[cash(100)], txn_date="2026-12-01")
    b = await _save(client, h, dealer, [opening(metal_by_metal=2)], direction="receive", metals=[metal(2, 100)],
                    txn_date="2026-12-02")
    c = await _save(client, h, dealer, [opening(value_by_money=50)], payments=[cash(50)], txn_date="2026-12-03")
    await client.post(f"{URL}/{c['id']}/cancel", headers=h, json={"version": 1, "reason": "Duplicate entry"})
    r = (await client.get(URL, headers=h, params={"dealer_id": dealer, "sort_by": "txn_date", "sort_dir": "asc"})).json()
    assert [x["txn_no"] for x in r["items"]] == [a["txn_no"], b["txn_no"], c["txn_no"]]
    assert r["total"] == 3
    s = r["summary"]                                                     # cancelled ones are not counted
    assert (s["count"], s["money_total"], s["metal_total"], s["value_settled"], s["metal_settled"]) == \
        (2, "100.00", "2.000", "100.00", "2.000")
    r = (await client.get(URL, headers=h, params={"dealer_id": dealer, "direction": "receive"})).json()
    assert [x["id"] for x in r["items"]] == [b["id"]]
    r = (await client.get(URL, headers=h, params={"dealer_id": dealer, "status": "cancelled"})).json()
    assert [x["id"] for x in r["items"]] == [c["id"]]
    r = (await client.get(URL, headers=h, params={"dealer_id": dealer, "date_from": "2026-12-02",
                                                  "date_to": "2026-12-02"})).json()
    assert [x["id"] for x in r["items"]] == [b["id"]]
    r = (await client.get(URL, headers=h, params={"search": a["txn_no"]})).json()
    assert [x["id"] for x in r["items"]] == [a["id"]]
    bad = await client.get(URL, headers=h, params={"date_from": "2026-12-03", "date_to": "2026-12-01"})
    assert bad.status_code == 422


# ------------------------------------------------------------------ concurrency
async def test_concurrent_settlements_never_over_settle(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="1000")

    async def one():
        return await client.post(URL, headers={**h, "Idempotency-Key": _key()}, json={
            "dealer_id": dealer, "direction": "pay", "allocations": [opening(value_by_money=700)],
            "payments": [cash(700)]})

    results = await asyncio.gather(one(), one())
    assert sorted(r.status_code for r in results) == [201, 422]
    assert await _balance(client, h, dealer) == ("300.00", "0.000")


# ------------------------------------------------------------------ ERP-DEV-076 a Silver Rate per row
async def test_each_row_converts_at_its_own_silver_rate(client, admin_token):
    """The opening row converts at 100/g, the purchase row at 120/g; a row without its own rate
    uses the header rate. Money needed = sum per row; the saved rates come back for an edit."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_metal="10")
    p = await _credit_purchase(client, h, c, dealer)                    # 50.00 Cr / 9.250 g Cr
    # 2 g x 100 = 200.00; 1.5 g x 120 = 180.00 -> 380.00 paid.
    t = await _save(client, h, dealer, [opening(metal_by_money=2, conversion_rate="100"),
                                        purchase(p["id"], metal_by_money="1.5", conversion_rate="120")],
                    rate="95", payments=[cash("380")])
    rates = {a["target"]: a["conversion_rate"] for a in t["current"]["allocations"]}
    assert rates == {"opening": "100.00", "purchase": "120.00"} and t["conversion_rate"] == "95.00"
    # The header rate is the default of a row without its own: 1 g x 95 = 95.00.
    r = await _save(client, h, dealer, [opening(metal_by_money=1)], rate="95", payments=[cash("380")], status=422)
    assert "95.00" in r["details"]["field_errors"]["payments"]
    # An edit sends the saved rates back; changing only one row's rate is a change.
    body = {"version": t["version"], "reason": "Rate corrected", "conversion_rate": "95", "remark": "",
            "allocations": [opening(metal_by_money=2, conversion_rate="100"),
                            purchase(p["id"], metal_by_money="1.5", conversion_rate="120")],
            "payments": [cash("380")], "metals": []}
    r = await client.put(f"{URL}/{t['id']}", headers=h, json=body)
    assert r.status_code == 422 and "Nothing to save" in r.text
    body["allocations"][1]["conversion_rate"] = "110"
    body["payments"] = [cash("365")]                                      # 200 + 1.5 x 110 = 365.00
    r = await client.put(f"{URL}/{t['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    rates = {a["target"]: a["conversion_rate"] for a in r.json()["current"]["allocations"]}
    assert rates == {"opening": "100.00", "purchase": "110.00"}
