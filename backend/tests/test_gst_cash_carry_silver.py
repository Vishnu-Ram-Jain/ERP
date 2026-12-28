"""Silver given to the dealer on a Cash and Carry purchase (owner 2026-12-26, option 1): Net Payable = the dealer's invoice
less the shop's Metal Invoice, both with GST. Stock, dealer ledger, Metal Invoice and payments move once, and a correction or
cancellation follows the approved document rules."""
import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tests.gst_register import OTHER_STATE, SAME_STATE, clock, option, short  # noqa: F401
from tests.test_dealer_ledger import _balance
from tests.test_dealer_transactions import URL, _outstanding, _reconciles, _save, cash, metal
from tests.test_gst_dealer_silver import dealer_of, docs_of, h, rate, set_dealer, silver, stock  # noqa: F401
from tests.test_purchase_transaction_type import _ctx, _resubmit, cgst_sgst, gm_line, pay, payload
from tests.test_sales import _db

pytestmark = pytest.mark.asyncio
D = Decimal
CC = "Cash and Carry"
REASON = "Weighed again: correction"


def body(c, day, did, *payments, adjust="Pure Wt With Mc(Value)", tax=True, **kw):
    """100 g pure at 100 + making 2,000 = 12,000 + 3% GST: the dealer's invoice is 12,360.00."""
    line = gm_line(c, gross="100", mc="2000", purity="100", touch_pct="100")
    return payload(c, [line], transaction_date=str(day), credit_date=str(day), dealer_id=did, business_model=CC,
                   txn_adjust_type=adjust, payments=list(payments), **(cgst_sgst(c) if tax else {}), **kw)


async def draft(client, h, b) -> int:  # noqa: F811
    r = await client.post("/api/purchases", headers=h, json=b)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def post(client, h, b, *grams, status=200) -> dict:  # noqa: F811
    """Save the draft and post it with the silver given (100% pure rows, or whole rows)."""
    pid = await draft(client, h, b)
    r = await client.post(f"/api/purchases/{pid}/post", headers=h, json={"silver": rows(*grams)})
    assert r.status_code == status, r.text
    return {**r.json(), "id": pid}


def rows(*grams):
    return [g if isinstance(g, dict) else metal(g, "100") for g in grams]


async def amend(client, h, p, *payments, silver=None, status=200, **kw) -> dict:  # noqa: F811
    p = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    sent = {} if silver is None else {"silver": rows(*silver)}
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={
        **_resubmit(p, **{k: v for k, v in kw.items() if k != "refresh_supplier"}), "payments": list(payments), "reason": REASON,
        "refresh_supplier": kw.get("refresh_supplier", False), **sent})
    assert r.status_code == status, r.text
    return r.json()


async def cancel(client, h, p, status=200) -> dict:  # noqa: F811
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": REASON})
    assert r.status_code == status, r.text
    return r.json()


async def papers(client, h, p) -> list[tuple]:  # noqa: F811
    r = await client.get(f"/api/purchases/{p['id']}/documents", headers=h)
    assert r.status_code == 200, r.text
    return short(r.json())


async def shop(client, h, silver, gstin=None):  # noqa: F811
    """The day's 99.9 rate is 100. Returns the master data, the dealer and the stock before."""
    await rate(client, h, silver.today, 100)
    did = await dealer_of(client, h, **({"gstin": gstin} if gstin else {}))
    return await _ctx(client, h), did, await stock()


async def is_square(client, h, did, value="0.00"):  # noqa: F811
    """The balance, and the rows that make it, agree."""
    assert await _balance(client, h, did) == (value, "0.000")
    o = await _outstanding(client, h, did)
    assert _reconciles(o) and [r["remaining_value"] for r in o["rows"]] == ([value] if D(value) else [])


# ------------------------------------------------------------------ the approved example
@pytest.mark.parametrize("adjust, txn_type", [
    ("Pure Wt With Mc(Value)", "Metal"), ("Pure Wt With Charges As Wt", "Metal"), ("Bill Value With Tax", "Value")])
async def test_the_approved_2060(client, h, silver, adjust, txn_type):  # noqa: F811
    """12,360.00 less the Metal Invoice of 10,300.00: 2,060.00 is paid and nothing stays open, whichever way the purchase
    would settle otherwise."""
    c, did, before = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060"), adjust=adjust, txn_type=txn_type), 100)
    assert (p["invoice_total"], p["pay_amount"], p["payment_status"], p["payments_total"]) == (
        "12360.00", "2060.00", "complete", "2060.00")
    s = p["silver"]
    assert (s["taxable"], s["cgst"], s["sgst"], s["total"], s["rate_per_gram"], s["dealer_owes"], s["status"]) == (
        "10000.00", "150.00", "150.00", "10300.00", "100.00", "0.00", "active")
    assert p["tax_amount"] == "360.00"                              # the dealer's GST and ours are kept apart
    assert await papers(client, h, p) == [("MI", 1, "issued", "10000.00", "300.00", "10300.00")]
    assert await stock() == before - 100
    await is_square(client, h, did)
    x = p["cr_dr"]
    assert (x["previous_value"], x["curr_txn_value"], x["curr_txn_metal"], x["added_value"], x["bal_value"]) == (
        "0.00", "2060.00", "0.000", "0.00", "0.00")


async def ledger_of(p) -> list[tuple]:
    from app.modules.dealers.ledger import DealerLedgerEntry as E

    async def read(s):
        return [(e.source_type, e.operation, str(e.value), str(e.metal)) for e in (await s.execute(
            select(E).where(((E.source_type == "purchase") & (E.source_id == p["id"])) | (
                (E.source_type == "dealer_txn") & (E.source_id == p["silver"]["transaction_id"]))).order_by(E.id))).scalars()]
    return await _db(read)


async def test_each_thing_is_written_once(client, h, silver):  # noqa: F811
    """One ledger row for the purchase, one for the silver, one for its GST; one stock movement; one entry; and the Day Book
    shows only the money."""
    from app.modules.metal_stock.models import ShopMetalMovement as M
    c, did, _ = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    assert await ledger_of(p) == [("purchase", "post", "10300.00", "0.000"), ("dealer_txn", "dt_post", "-10000.00", "0.000"),
                                  ("dealer_txn", "dt_gst", "-300.00", "0.000")]
    tid = p["silver"]["transaction_id"]
    moved = await _db(lambda s: _all(s, select(M.pure_wt).where(M.source_type == "dealer_transaction", M.source_id == tid)))
    assert [str(x) for x in moved] == ["-100.000"]
    t = (await client.get(f"{URL}/{tid}", headers=h)).json()
    assert (t["owner_purchase_id"], t["money_total"], t["metal_total"], t["status"]) == (p["id"], "0.00", "100.000", "active")
    day = str(silver.today)
    book = (await client.get("/api/reports/day-book", headers=h, params={"date_from": day, "date_to": day})).json()
    paid = [r for r in book["rows"] if r["doc_no"] in (p["receipt_no"], t["txn_no"])]
    assert [(r["doc_no"], D(str(r["money_out"]))) for r in paid] == [(p["receipt_no"], D("2060"))]
    # Posting again is refused and writes nothing more.
    r = await client.post(f"/api/purchases/{p['id']}/post", headers=h, json={"silver": rows(100)})
    assert r.status_code == 409 and len(await ledger_of(p)) == 3


async def _all(s, stmt):
    return list((await s.execute(stmt)).scalars())


# ------------------------------------------------------------------ other amounts
async def test_partial_settlement_and_mixed_payments(client, h, silver):  # noqa: F811
    """60 g: 12,360.00 - 6,180.00 = 6,180.00 in cash and by bank. The payments must add up to it exactly."""
    c, did, before = await shop(client, h, silver)
    r = await post(client, h, body(c, silver.today, did, pay("6180.01")), 60, status=422)
    assert "Net Payable is 6180.00" in r["message"] and await stock() == before
    p = await post(client, h, body(c, silver.today, did, pay("1180"), pay("3000", "Bank Transfer", "UTR1"), pay("2000", "UPI")), 60)
    assert (p["pay_amount"], p["payment_mode"], p["silver"]["total"]) == ("6180.00", "Split", "6180.00")
    assert await stock() == before - 60
    await is_square(client, h, did)
    # Without silver the whole invoice is paid in money: 100 g owed are not left out.
    r = await post(client, h, body(c, silver.today, did, pay("2360")), status=422)
    assert "Net Payable is 12360.00" in r["message"]
    p = await post(client, h, body(c, silver.today, did, pay("12360")))
    assert (p["pay_amount"], p["silver"]) == ("12360.00", None) and await papers(client, h, p) == []
    await is_square(client, h, did)


async def test_silver_is_valued_at_the_days_own_rate(client, h, silver):  # noqa: F811
    """The dealer sold silver at 100, ours is 110 that day: 12,360.00 - 11,330.00 = 1,030.00. Two weighings, 91.6% and 100%."""
    c, did, before = await shop(client, h, silver)
    await rate(client, h, silver.today, 110)
    p = await post(client, h, body(c, silver.today, did, pay("1030")), metal(50, "91.6"), "54.2")
    s = p["silver"]
    assert (s["pure_wt"], s["taxable"], s["total"], p["pay_amount"]) == ("100.000", "11000.00", "11330.00", "1030.00")
    assert [r["pure_wt"] for r in s["rows"]] == ["45.800", "54.200"] and await stock() == before - 100
    await is_square(client, h, did)


async def test_more_silver_than_the_invoice_stays_owed_by_the_dealer(client, h, silver):  # noqa: F811
    """130 g: the Metal Invoice is 13,390.00. Nothing is paid or refunded; the dealer owes 1,030.00, received later as an
    ordinary Dealer Transaction, which then protects the purchase."""
    c, did, before = await shop(client, h, silver)
    r = await post(client, h, body(c, silver.today, did, pay("100")), 130, status=422)
    assert "No payments are needed" in r["message"]
    p = await post(client, h, body(c, silver.today, did), 130)
    assert (p["pay_amount"], p["payment_status"], p["silver"]["dealer_owes"], p["cr_dr"]["added_value"]) == (
        "0.00", "not_required", "1030.00", "-1030.00")
    assert await stock() == before - 130
    await is_square(client, h, did, "-1030.00")
    t = await _save(client, h, did, [{"target": "purchase", "purchase_id": p["id"], "value_by_money": "1030"}],
                    direction="receive", payments=[cash(1030)])
    await is_square(client, h, did)
    r = await cancel(client, h, p, 409)
    assert t["txn_no"] in r["message"]
    r = await amend(client, h, p, silver=[125], status=409)
    assert t["txn_no"] in r["message"]
    p = await amend(client, h, p, silver=[135])                      # the dealer owes more than was received: allowed
    assert p["silver"]["dealer_owes"] == "1545.00"
    await is_square(client, h, did, "-515.00")


async def test_another_state_pays_igst(client, h, silver):  # noqa: F811
    c, did, _ = await shop(client, h, silver, gstin=OTHER_STATE)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    assert (p["silver"]["supply"], p["silver"]["igst"], p["silver"]["cgst"]) == ("inter", "300.00", "0.00")
    await is_square(client, h, did)


# ------------------------------------------------------------------ refusals: nothing is saved
async def test_refused_without_enough_silver_a_rate_or_the_month(client, h, silver):  # noqa: F811
    from app.modules.metal_stock.models import ShopMetalStock
    c, did, before = await shop(client, h, silver)
    b = body(c, silver.today, did)
    more = before + 1
    r = await post(client, h, b, str(more), status=409)
    assert "Not enough metal in the Shop Metal Stock to give on this purchase" in r["message"], r
    kept = (await client.get(f"/api/purchases/{r['id']}", headers=h)).json()
    assert (kept["status"], kept["receipt_no"], kept["silver"]) == ("draft", None, None)
    assert await stock() == before and await _balance(client, h, did) == ("0.00", "0.000")
    assert (await _db(lambda s: s.get(ShopMetalStock, 1))).balance == before
    # The form says so before the save.
    q = await client.post("/api/purchases/silver-preview", headers=h, json={
        "dealer_id": did, "transaction_date": str(silver.today), "silver": rows(str(more))})
    assert any("less silver" in w for w in q.json()["warnings"]), q.text
    late = silver.first.replace(month=silver.first.month - 1)
    r = await post(client, h, body(c, late, did, pay("2060")), 100, status=422)
    assert "two sales" in r["message"]                               # before the register: a Dealer Transaction, as today
    silver.go(1)
    r = await post(client, h, body(c, silver.first, did, pay("2060")), 100, status=422)
    assert "month" in r["message"], r
    r = await post(client, h, body(c, silver.today, did, pay("2060")), 100, status=422)
    assert "no 99.9 silver rate" in r["message"], r
    r = await post(client, h, {**body(c, silver.today, did), "business_model": "Credit"}, 100, status=422)
    assert "only on a Cash and Carry purchase" in r["message"], r


async def test_a_failure_at_the_end_saves_nothing(client, h, silver, monkeypatch):  # noqa: F811
    """The purchase, its number, the silver, the Metal Invoice and its number, the ledger: all or nothing."""
    from app.modules.gst.document_models import GstDocument
    from app.modules.instance.models import NumberSeries
    from app.modules.purchases import service
    c, did, before = await shop(client, h, silver)

    async def _state(s):
        return ((await s.execute(select(GstDocument.id))).all(), (await s.execute(
            select(NumberSeries.kind, NumberSeries.fy, NumberSeries.last_no))).all(),
            (await s.execute(select(_t().id))).all())
    was = await _db(_state)
    pid = await draft(client, h, body(c, silver.today, did, pay("2060")))

    async def fails(*a, **k):
        raise RuntimeError("stop")
    with monkeypatch.context() as mp:
        mp.setattr(service, "record_audit", fails)                  # the last step before the commit
        with pytest.raises(RuntimeError):
            await client.post(f"/api/purchases/{pid}/post", headers=h, json={"silver": rows(100)})
    assert await _db(_state) == was and await stock() == before and await _balance(client, h, did) == ("0.00", "0.000")
    r = await client.post(f"/api/purchases/{pid}/post", headers=h, json={"silver": rows(100)})
    assert r.status_code == 200 and await stock() == before - 100, r.text


async def test_two_saves_at_once_give_the_silver_once(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    pid = await draft(client, h, body(c, silver.today, did, pay("2060")))
    answers = await asyncio.gather(*(client.post(f"/api/purchases/{pid}/post", headers=h, json={"silver": rows(100)})
                                     for _ in range(4)))
    assert sorted(a.status_code for a in answers) == [200, 409, 409, 409]
    assert await stock() == before - 100 and await papers(client, h, {"id": pid}) == [
        ("MI", 1, "issued", "10000.00", "300.00", "10300.00")]
    await is_square(client, h, did)


async def test_two_purchases_cannot_give_the_same_last_silver(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    grams = (before / 2 + 1).quantize(Decimal("0.001"))       # a weight has 3 decimals, also when the stock is odd
    ids = [await draft(client, h, body(c, silver.today, did)) for _ in range(2)]
    answers = await asyncio.gather(*(client.post(f"/api/purchases/{i}/post", headers=h, json={"silver": rows(str(grams))})
                                     for i in ids))
    assert sorted(a.status_code for a in answers) == [200, 409] and await stock() == before - grams
    won = next(a.json() for a in answers if a.status_code == 200)
    await cancel(client, h, won)
    assert await stock() == before


# ------------------------------------------------------------------ amendments
async def test_corrected_in_the_same_month(client, h, silver):  # noqa: F811
    """100 g becomes 80 g: revision 2 of the same Metal Invoice at the rate first used; the payment follows. Taking the silver
    off cancels the invoice, and silver entered again gets a new one."""
    c, did, before = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    await rate(client, h, silver.today, 150)
    r = await amend(client, h, p, pay("2060"), silver=[80], status=422)
    assert "Net Payable is 4120.00" in r["message"] and await stock() == before - 100
    p = await amend(client, h, p, pay("4120"), silver=[80])
    assert (p["pay_amount"], p["silver"]["rate_per_gram"], p["silver"]["total"]) == ("4120.00", "100.00", "8240.00")
    assert await papers(client, h, p) == [("MI", 1, "superseded", "10000.00", "300.00", "10300.00"),
                                          ("MI", 2, "issued", "8000.00", "240.00", "8240.00")]
    assert await stock() == before - 80
    await is_square(client, h, did)
    log = (await client.get(f"/api/purchases/{p['id']}/history", headers=h)).json()
    assert ("Silver given", "100.000 g of 100%", "80.000 g of 100%") in {(x["field"], x["old_value"], x["new_value"]) for x in log}

    # A remark, or the same silver sent again, touches neither the silver nor its papers.
    tid = p["silver"]["transaction_id"]
    p = await amend(client, h, p, pay("4120"), silver=[80], remark="Counted by two people")
    assert (await client.get(f"{URL}/{tid}", headers=h)).json()["version"] == 2 and len(await papers(client, h, p)) == 2
    # The purchase itself changes: only the payment follows.
    d = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    d["items"][0]["mc_value"] = "1000"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={
        **_resubmit(d), "payments": [pay("3090")], "reason": REASON})
    assert r.status_code == 200 and (r.json()["invoice_total"], r.json()["pay_amount"]) == ("11330.00", "3090.00"), r.text
    assert len(await papers(client, h, p)) == 2 and await stock() == before - 80
    await is_square(client, h, did)

    p = await amend(client, h, p, pay("11330"), silver=[])
    assert p["silver"]["status"] == "cancelled" and p["pay_amount"] == "11330.00" and await stock() == before
    assert [x[:3] for x in await papers(client, h, p)] == [("MI", 1, "superseded"), ("MI", 2, "cancelled")]
    await is_square(client, h, did)
    p = await amend(client, h, p, pay("8240"), silver=[20])
    assert p["silver"]["total"] == "3090.00" and p["silver"]["transaction_id"] != tid         # today's rate, 150
    assert (await papers(client, h, p))[-1] == ("MI", 1, "issued", "3000.00", "90.00", "3090.00")
    assert await stock() == before - 20
    await is_square(client, h, did)


async def test_corrected_after_the_month(client, h, silver):  # noqa: F811
    """The issued Metal Invoice stays: 20 g less is a Credit Note, 10 g more a Debit Note. Cancelling credits the rest."""
    c, did, before = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    silver.go(1)
    p = await amend(client, h, p, pay("4120"), silver=[80])
    issued = ("MI", 1, "issued", "10000.00", "300.00", "10300.00")
    assert await papers(client, h, p) == [issued, ("CN", 1, "issued", "2000.00", "60.00", "2060.00")]
    assert p["silver"]["txn_date"] == str(silver.month(0).replace(day=10)) and await stock() == before - 80
    await is_square(client, h, did)
    p = await amend(client, h, p, pay("3090"), silver=[90])
    assert (await papers(client, h, p))[2] == ("DN", 1, "issued", "1000.00", "30.00", "1030.00")
    assert await stock() == before - 90
    await is_square(client, h, did)
    await cancel(client, h, p)
    assert (await papers(client, h, p))[0] == issued and await stock() == before
    docs = await papers(client, h, p)
    credit = sum(D(x[5]) for x in docs if x[0] == "CN")
    assert credit == D("10300") + D("1030")
    await is_square(client, h, did)


async def test_silver_added_after_the_month_is_given_today(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("12360")))
    silver.go(1)
    await rate(client, h, silver.today, 120)
    p = await amend(client, h, p, pay("6180"), silver=[50])
    assert (p["silver"]["txn_date"], p["silver"]["total"], p["transaction_date"]) == (
        str(silver.today), "6180.00", str(silver.month(0).replace(day=10)))
    assert await stock() == before - 50
    await is_square(client, h, did)


async def test_the_silver_follows_the_date_and_keeps_the_dealer(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    earlier = silver.today.replace(day=8)
    await rate(client, h, earlier, 90)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    r = await amend(client, h, p, pay("2060"), transaction_date=str(earlier), status=422)
    assert "Net Payable is 3090.00" in r["message"], r
    p = await amend(client, h, p, pay("3090"), transaction_date=str(earlier))
    assert (p["silver"]["txn_date"], p["silver"]["rate_per_gram"]) == (str(earlier), "90.00") and await stock() == before - 100
    await is_square(client, h, did)
    other = await dealer_of(client, h, gstin=OTHER_STATE)
    for change in ({"dealer_id": other}, {"business_model": "Credit"}):
        r = await amend(client, h, p, *([pay("3090")] if "dealer_id" in change else []), status=409, **change)
        assert "cannot change" in r["message"] and "without the silver" in r["message"], r
    # The dealer's GSTIN was wrong: taken in on request only, by issuing the Metal Invoice again.
    await set_dealer(did, gstin_number=OTHER_STATE, state_code=OTHER_STATE[:2])
    p = await amend(client, h, p, pay("3090"), remark="No tax change")
    assert len(await papers(client, h, p)) == 2 and p["silver"]["supply"] == "intra"
    p = await amend(client, h, p, pay("3090"), refresh_supplier=True)
    assert p["silver"]["supply"] == "inter" and len(await papers(client, h, p)) > 2
    await is_square(client, h, did)


async def test_credit_purchase_becomes_cash_and_carry_with_silver(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    r = await client.post("/api/purchases", headers=h, json={**body(c, silver.today, did), "business_model": "Credit"})
    p = (await client.post(f"/api/purchases/{r.json()['id']}/post", headers=h)).json()
    assert await _balance(client, h, did) == ("2360.00", "100.000")
    p = await amend(client, h, p, pay("2060"), business_model=CC, silver=[100])
    assert p["pay_amount"] == "2060.00" and await stock() == before - 100
    await is_square(client, h, did)


# ------------------------------------------------------------------ cancellation and ownership
async def test_cancelled_in_the_same_month(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    x = await cancel(client, h, p)
    assert x["status"] == "cancelled" and x["silver"]["status"] == "cancelled" and await stock() == before
    assert await papers(client, h, p) == [("MI", 1, "cancelled", "10000.00", "300.00", "10300.00")]
    await is_square(client, h, did)
    day = str(silver.today)
    book = (await client.get("/api/reports/day-book", headers=h, params={"date_from": day, "date_to": day})).json()
    assert not [r for r in book["rows"] if r["doc_no"] == p["receipt_no"]]


async def test_the_silver_entry_changes_only_with_its_purchase(client, h, silver):  # noqa: F811
    c, did, _ = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    tid = p["silver"]["transaction_id"]
    row = [{"target": "purchase", "purchase_id": p["id"], "value_by_metal": "10000"}]
    edit = {"version": 1, "reason": REASON, "allocations": row, "metals": rows(100)}
    for r in (await client.put(f"{URL}/{tid}", headers=h, json=edit),
              await client.post(f"{URL}/{tid}/gst-preview", headers=h, json=edit),
              await client.post(f"{URL}/{tid}/cancel", headers=h, json={"version": 1, "reason": REASON})):
        assert r.status_code == 409 and p["receipt_no"] in r.json()["message"], r.text
    r = await client.post(URL, headers={**h, "Idempotency-Key": f"purchase:{p['id']}:2"}, json={
        "dealer_id": did, "direction": "pay", "allocations": row, "metals": rows(100)})
    assert r.status_code == 422 and "purchase:" in r.json()["message"], r.text


async def test_the_form_shows_what_will_be_saved(client, h, silver):  # noqa: F811
    c, did, _ = await shop(client, h, silver)

    async def ask(*grams, **kw):
        r = await client.post("/api/purchases/silver-preview", headers=h, json={
            "dealer_id": did, "transaction_date": str(silver.today), "silver": rows(*grams), **kw})
        assert r.status_code == 200, r.text
        return r.json()
    q = await ask(100)
    assert (q["figures"]["total"], [d["kind"] for d in q["documents"]], q["warnings"]) == ("10300.00", ["invoice"], [])
    assert (await ask())["figures"] is None
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    q = await ask(100, purchase_id=p["id"])
    assert (q["figures"]["total"], q["documents"]) == ("10300.00", [])
    q = await ask(80, purchase_id=p["id"])
    assert q["figures"]["total"] == "8240.00" and q["documents"]
    assert (await ask(purchase_id=p["id"]))["figures"] is None
    now = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (now["silver"]["total"], now["transaction_date"]) == ("10300.00", str(silver.today))      # nothing was saved


# ------------------------------------------------------------------ switched off: as before
async def test_nothing_changes_while_the_setting_is_off(client, h, clock):  # noqa: F811
    """Register on, two sales off: the payments equal today's Net Payable (the charges and GST), nothing enters the ledger,
    no stock moves, and silver cannot be entered."""
    c, did, before = await shop(client, h, clock)
    p = await post(client, h, body(c, clock.today, did, pay("2360")))
    assert (p["pay_amount"], p["metal_two_supply"], p["silver"]) == ("2360.00", False, None)
    assert await _balance(client, h, did) == ("0.00", "0.000") and await stock() == before
    r = await post(client, h, body(c, clock.today, did, pay("2360")), 100, status=422)
    assert "two sales" in r["message"], r
    # A purchase keeps the setting it was posted with, also after the switch.
    await option("metal_two_supply", "on", clock.first)
    p = await amend(client, h, p, pay("2360"), remark="Checked again")
    assert p["pay_amount"] == "2360.00" and await _balance(client, h, did) == ("0.00", "0.000")
    r = await amend(client, h, p, pay("2360"), silver=[100], status=422)
    assert "two sales" in r["message"], r
    n = await _db(lambda s: _one(s, select(func.count()).select_from(_t()).where(_t().idempotency_key.like(f"purchase:{p['id']}:%"))))
    assert n == 0


def _t():
    from app.modules.dealer_transactions.models import DealerTransaction
    return DealerTransaction


async def _one(s, stmt):
    return (await s.execute(stmt)).scalar_one()


# ------------------------------------------------------------------ the GST month
async def test_the_gst_month_counts_it_once(client, h, silver):  # noqa: F811
    """Output GST: only our Metal Invoice. The dealer's GST stays a separate purchase figure, never netted here. Every check
    of the month agrees, also after a correction."""
    from tests.test_gst_returns import figures, month, of, paper
    c, did, _ = await shop(client, h, silver, gstin=SAME_STATE)
    period = f"{silver.today:%Y-%m}"

    async def output() -> dict:
        return {k: D(v) for k, v in of((await paper(client, h, period))["total"]).items()}

    async def blocking() -> set:
        return {e["key"] for e in (await month(client, h, period))["exceptions"] if e["type"] == "blocking"}
    was, stops = await output(), await blocking()

    async def added() -> dict:
        now = await output()
        return {k: f"{now[k] - was[k]:.2f}" for k in now}
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    assert await added() == figures("10000")
    await amend(client, h, p, pay("4120"), silver=[80])
    assert await added() == figures("8000")
    m = await month(client, h, period)
    assert m["checks"] and not [x for x in m["checks"] if x["state"] == "differs"], m["checks"]
    assert await blocking() == stops


async def test_returned_goods_leave_the_settled_silver_alone(client, h, silver):  # noqa: F811
    """Half of the goods go back: the dealer owes them on the return's own note; the silver, its stock and its Metal Invoice
    do not move, and the purchase waits until the return is cancelled."""
    from tests.test_purchase_returns import _cancel, _one, untagged
    c, did, before = await shop(client, h, silver)
    p = await post(client, h, body(c, silver.today, did, pay("2060")), 100)
    ret = await _one(client, h, did, [untagged(p["items"][0]["id"], 1, "50")])
    assert await _balance(client, h, did) == ("0.00", "-50.000")
    assert _reconciles(await _outstanding(client, h, did)) and await stock() == before - 100
    assert len(await papers(client, h, p)) == 1
    await cancel(client, h, p, 409)
    await _cancel(client, h, ret)
    await is_square(client, h, did)
    await cancel(client, h, p)
    assert await stock() == before
    await is_square(client, h, did)


# ------------------------------------------------------------------ the code of the silver (2026-12-27)
async def code_of(client, h, p) -> list[tuple]:  # noqa: F811
    from tests.gst_register import copy
    docs = (await client.get(f"/api/purchases/{p['id']}/documents", headers=h)).json()
    return [(d["doc_type"], d["status"], (await copy(client, h, d["id"]))["paper"]["lines"][0]["hsn"]) for d in docs]


async def test_the_code_of_the_silver_is_chosen_on_the_purchase(client, h, silver):  # noqa: F811
    c, did, before = await shop(client, h, silver)
    pid = await draft(client, h, body(c, silver.today, did, pay("2060")))
    look = await client.post("/api/purchases/silver-preview", headers=h, json={
        "dealer_id": did, "transaction_date": str(silver.today), "silver": rows(100), "silver_hsn": "7112"})
    assert look.json()["figures"]["hsn_code"] == "7112"
    r = await client.post(f"/api/purchases/{pid}/post", headers=h, json={"silver": rows(100), "silver_hsn": "7112"})
    assert r.status_code == 200 and r.json()["silver"]["hsn_code"] == "7112", r.text
    p = {"id": pid}
    assert await code_of(client, h, p) == [("MI", "issued", "7112")]
    # Kept by an amendment that does not name it, also when the weight changes.
    await amend(client, h, p, pay("7210"), silver=[50])
    assert await code_of(client, h, p) == [("MI", "superseded", "7112"), ("MI", "issued", "7112")]
    # Only the code: the same money, stock and balance; the change history names it.
    now = (await client.get(f"/api/purchases/{pid}", headers=h)).json()
    r = await client.put(f"/api/purchases/{pid}/amend", headers=h, json={
        **_resubmit(now), "payments": [pay("7210")], "reason": REASON, "silver_hsn": "7106"})
    assert r.status_code == 200, r.text
    assert (r.json()["silver"]["hsn_code"], r.json()["pay_amount"]) == ("7106", "7210.00")
    assert (await code_of(client, h, p))[-1] == ("MI", "issued", "7106")
    assert await stock() == before - 50
    await is_square(client, h, did)
    log = (await client.get(f"/api/purchases/{pid}/history", headers=h)).json()
    log = log if isinstance(log, list) else log.get("items", log)
    assert "HSN code of the silver given" in str(log)
