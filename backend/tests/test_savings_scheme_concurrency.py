"""Savings Scheme: requests that race (owner 2026-12-23, final safeguards before PR #50 is merged).

Each pair of requests runs at the same time through the API (``asyncio.gather``); every request has its own database
session. On PostgreSQL (CI's PostgreSQL job) they really interleave and only the row locks keep them apart; on SQLite
the database write lock serialises them. The assertions hold whichever request wins, so nothing depends on timing:

* two bills on one disbursement that cannot pay both: one is saved, the other is refused and leaves nothing behind;
* the same payment request sent twice with one Idempotency-Key: one receipt;
* two payments for a chit's last open instalment: one receipt, the chit never collects more than its months;
* payments on different chits at once: receipt numbers stay unique and gap-free; the Day Book shows each once;
* the same enrolment sent twice with one Idempotency-Key: one chit.

Defect found by these tests (fixed in schemes/service.py): when the duplicate request found the first one's record
after waiting for the lock, it rolled back before reading that record's id, and the read failed (HTTP 500). Nothing
was ever saved twice; the duplicate now gets the first request's result.
"""
import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _db, customer, save, saved
from tests.test_savings_scheme import TODAY, chit, enrol, ok_pay, pay, stype
from tests.test_savings_scheme_redemption import closed, disb, ring, scheme_bill
from tests.test_savings_scheme_sale_edit import open_uses, reconciles, status

pytestmark = pytest.mark.asyncio
D = Decimal


def _won(r1, r2, ok_status=201):
    """Exactly one of the two raced requests succeeded; returns (winner, loser)."""
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == sorted([ok_status, 422]), (r1.text, r2.text)
    return (r1, r2) if r1.status_code == ok_status else (r2, r1)


async def _customer_rows(cust):
    """Everything the sales side saved for this customer: bills and their lines, payments, events, ledger entries."""
    from app.modules.customers.ledger import CustomerLedgerEntry
    from app.modules.sales.models import Sale, SaleEvent, SaleItem, SalePayment

    async def read(s):
        sales = list((await s.execute(select(Sale.id).where(Sale.customer_id == cust))).scalars())
        per = {}
        for m in (SaleItem, SalePayment, SaleEvent):
            per[m.__tablename__] = sorted((await s.execute(
                select(m.sale_id).where(m.sale_id.in_(sales or [0])))).scalars())
            # No row of the losing request can exist under a bill id that was never saved.
            assert await s.scalar(select(func.count()).select_from(m).where(
                m.sale_id.not_in(select(Sale.id)))) == 0
        ledger = list((await s.execute(select(CustomerLedgerEntry.source_id).where(
            CustomerLedgerEntry.customer_id == cust))).scalars())
        return sales, per, ledger
    return await _db(read)


def _bill_no_counter(bill_no: str) -> int:
    return int(bill_no.rsplit("-", 1)[1])


# ================================================================== two bills, one disbursement
async def test_two_bills_cannot_overuse_an_inr_disbursement(client, admin_token):
    """₹1,500 left; two bills each ask the scheme for ₹1,000 at the same moment. One bill is saved; the other is
    refused (only ₹500 left) and leaves no bill, line, payment, event, ledger entry or stock movement."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Race Customer INR")
    p1, p2, later = [await ring(client, h, c) for _ in range(3)]
    did = await closed(client, h, cust, kind="money", adjustment="INR", basis="INR", principal="1500", cost="1500")
    body = lambda pid: scheme_bill(cust, [pid], did, scheme={"amount": "1000"},                    # noqa: E731
                                   payments=[{"mode": "Cash", "amount": "763.88"}])
    r1, r2 = await asyncio.gather(save(client, h, body(p1)), save(client, h, body(p2)))
    won, lost = _won(r1, r2)
    assert "500.00" in lost.text, lost.text
    sale = won.json()
    assert (sale["scheme_paid"], sale["amount_paid"], sale["amount_due"]) == ("1000.00", "763.88", "0.00")
    won_piece = sale["items"][0]["product_id"]
    lost_piece = p2 if won_piece == p1 else p1

    # The scheme: one open use of ₹1,000; ₹500 left; balance + uses = the opening.
    assert (await disb(None, None, did)).principal_left == D("500.00")
    assert [u.principal for u in await open_uses(did)] == [D("1000.00")]
    await reconciles(did, "1500", "1500")
    # The sales side: one bill, and every line / payment / event / ledger entry belongs to it.
    sales, per, ledger = await _customer_rows(cust)
    assert sales == [sale["id"]]
    assert per["sale_items"] == [sale["id"]] and per["sale_events"] == [sale["id"]]
    assert set(per["sale_payments"]) == {sale["id"]}
    assert set(ledger) <= {sale["id"]}
    # Stock: the winner's piece is sold, the loser's is still for sale.
    assert (await status(won_piece), await status(lost_piece)) == ("sold", "in_stock")
    # Day Book: money in once, for the saved bill only.
    rows = (await client.get("/api/reports/day-book", headers=h, params={
        "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat(), "search": "Race Customer INR"})).json()["rows"]
    assert [(x["doc_no"], x["money_in"]) for x in rows if D(x["money_in"] or 0) > 0] == [(sale["bill_no"], "763.88")]
    # The refused bill used no bill number: the next bill takes the one right after the winner's.
    nxt = await saved(client, h, scheme_bill(cust, [later], did, scheme={"amount": "500"},
                                             payments=[{"mode": "Cash", "amount": "1263.88"}]))
    assert _bill_no_counter(nxt["bill_no"]) == _bill_no_counter(sale["bill_no"]) + 1
    assert (await disb(None, None, did)).principal_left == D("0.00")
    await reconciles(did, "1500", "1500")


async def test_two_bills_quoted_on_the_same_weight_balance(client, admin_token):
    """Two cashiers quote the same weight disbursement (9.967 g, waiver type) for a ring each and save at the same
    moment, each confirming the quoted ₹1,433.86. The first takes 9.528 g; the second's quote is stale (only
    0.439 g left) and it is refused, leaving nothing behind."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h, name="Race Customer Weight")
    p1, p2 = await ring(client, h, c), await ring(client, h, c)
    did = await closed(client, h, cust, principal="9.967", cost="1500")
    body = lambda pid: scheme_bill(cust, [pid], did, scheme={"expected_amount": "1433.86"})      # noqa: E731
    r1, r2 = await asyncio.gather(save(client, h, body(p1)), save(client, h, body(p2)))
    won, lost = _won(r1, r2)
    sale = won.json()
    assert (sale["scheme_paid"], sale["amount_due"]) == ("1433.86", "0.00")
    assert "1,433.86" in lost.text or "1433.86" in lost.text, lost.text

    d = await disb(None, None, did)
    uses = await open_uses(did)
    assert len(uses) == 1 and d.principal_left + uses[0].principal == D("9.967") and d.principal_left > 0
    await reconciles(did, "9.967", "1500")
    sales, per, ledger = await _customer_rows(cust)
    assert sales == [sale["id"]] and set(per["sale_items"]) == {sale["id"]} and set(ledger) <= {sale["id"]}
    won_piece = sale["items"][0]["product_id"]
    assert sorted([await status(p1), await status(p2)]) == ["in_stock", "sold"]
    assert await status(won_piece) == "sold"


# ================================================================== scheme payments
async def _payments(chit_id):
    from app.modules.schemes.models import SchemeEvent, SchemePayment

    async def read(s):
        pays = list((await s.execute(select(SchemePayment).where(SchemePayment.chit_id == chit_id)
                                     .order_by(SchemePayment.id))).scalars())
        events = await s.scalar(select(func.count()).select_from(SchemeEvent).where(
            SchemeEvent.chit_id == chit_id, SchemeEvent.kind == "payment"))
        return pays, events
    return await _db(read)


async def _day_book_receipts(client, h, name):
    r = await client.get("/api/reports/day-book", headers=h, params={
        "date_from": TODAY.isoformat(), "date_to": TODAY.isoformat(), "source": "scheme", "search": name})
    assert r.status_code == 200, r.text
    return sorted((x["doc_no"], x["money_in"]) for x in r.json()["rows"])


async def test_the_same_payment_sent_twice_at_once_is_saved_once(client, admin_token):
    h = _h(admin_token)
    cust = await customer(client, h, name="Race Member Same Key")
    c = await chit(client, h, cust=cust)
    key = "race-same-key-" + str(c["id"])
    r1, r2 = await asyncio.gather(pay(client, h, c, key=key), pay(client, h, c, key=key))
    assert (r1.status_code, r2.status_code) == (201, 201), (r1.text, r2.text)
    assert r1.json()["payments"] == r2.json()["payments"]          # the replay returns the first request's result
    pays, events = await _payments(c["id"])
    assert len(pays) == 1 and events == 1 and pays[0].instalments == 1 and pays[0].amount == D("2000.00")
    assert await _day_book_receipts(client, h, "Race Member Same Key") == [(pays[0].receipt_no, "2000.00")]
    # A third send of the same key, later, is still the same receipt.
    again = await pay(client, h, c, key=key)
    assert again.status_code == 201 and len((await _payments(c["id"]))[0]) == 1


async def test_two_payments_for_the_last_instalment(client, admin_token):
    """A 5-month chit with 4 instalments paid: two different payments for the 5th arrive together. One receipt is
    saved; the other is refused; the chit holds exactly 5 instalments (₹10,000), never 6."""
    h = _h(admin_token)
    cust = await customer(client, h, name="Race Member Last Due")
    c = await chit(client, h, cust=cust)
    for _ in range(4):
        await ok_pay(client, h, c)
    r1, r2 = await asyncio.gather(pay(client, h, c), pay(client, h, c))
    won, lost = _won(r1, r2)
    assert "already paid" in lost.text, lost.text
    pays, events = await _payments(c["id"])
    assert sum(p.instalments for p in pays) == 5 and len(pays) == 5 and events == 5
    assert sum((p.amount for p in pays), D(0)) == D("10000.00")
    detail = won.json()
    assert len(detail["payments"]) == 5 and detail["dues_paid"] == 5
    receipts = [p.receipt_no for p in pays]
    assert len(set(receipts)) == 5
    assert await _day_book_receipts(client, h, "Race Member Last Due") == sorted((r, "2000.00") for r in receipts)
    # And nothing more can be collected afterwards.
    late = await pay(client, h, c)
    assert late.status_code == 422 and "already paid" in late.text


async def test_payments_on_different_chits_at_once_keep_receipts_unique_and_gap_free(client, admin_token):
    h = _h(admin_token)
    t = await stype(client, h)
    members = []
    for i in range(4):
        cust = await customer(client, h, name=f"Race Receipt Member {i}")
        members.append(await chit(client, h, t, cust=cust))
    results = await asyncio.gather(*(pay(client, h, m) for m in members))
    assert [r.status_code for r in results] == [201] * 4, [r.text for r in results]
    receipts = sorted(r.json()["payments"][0]["receipt_no"] for r in results)
    numbers = [int(x[-4:]) for x in receipts]
    assert len(set(receipts)) == 4 and numbers == list(range(numbers[0], numbers[0] + 4))
    # The next receipt follows on, and each receipt is in the Day Book once.
    nxt = (await ok_pay(client, h, members[0]))["payments"][-1]["receipt_no"]
    assert int(nxt[-4:]) == numbers[-1] + 1
    for i, m in enumerate(members):
        pays, _ = await _payments(m["id"])
        assert await _day_book_receipts(client, h, f"Race Receipt Member {i}") == sorted(
            (p.receipt_no, "2000.00") for p in pays)



async def test_the_same_enrolment_sent_twice_at_once_makes_one_chit(client, admin_token):
    from app.modules.schemes.models import SchemeChit
    h = _h(admin_token)
    t = await stype(client, h)
    cust = await customer(client, h, name="Race Enrolment")
    key = f"race-enrol-{t['id']}"
    r1, r2 = await asyncio.gather(enrol(client, h, t, cust=cust, key=key), enrol(client, h, t, cust=cust, key=key))
    assert sorted([r1.status_code, r2.status_code]) in ([200, 201], [201, 201]), (r1.text, r2.text)
    assert r1.json()["id"] == r2.json()["id"]
    assert await _db(lambda s: s.scalar(select(func.count()).select_from(SchemeChit).where(
        SchemeChit.customer_id == cust))) == 1
