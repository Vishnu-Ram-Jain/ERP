"""Credit on invoices that are not paid within 180 days (GST Phase 2, section 5): how much is given back and claimed again,
the interest by both methods, together with credit notes and suppliers who do not file, and what keeps a GSTR-3B open."""
import asyncio
import datetime as dt

import pytest

from app.modules.itc import interest
from app.modules.itc.amounts import Tax
from tests.gst_credit import D, act, confirm, content, half, line, states, supplier, upload
from tests.gst_register import filing_clock, option, this_century  # noqa: F401
from tests.test_dealer_ledger import _balance
from tests.test_dealer_transactions import URL as TXN
from tests.test_dealer_transactions import _save, cash, metal, opening, purchase
from tests.test_gst_dealer_silver import dealer_of, set_dealer
from tests.test_inventory_edit import _user
from tests.test_itc_register import ZERO, clock, detail, file_month, h, invariant  # noqa: F401
from tests.test_gst_returns import file
from tests.test_purchase_returns import _one, untagged
from tests.test_purchase_transaction_type import _create, _ctx, _post, _resubmit, cgst_sgst, payload, piece_line
from tests.test_sales import _db

API = "/api/gst"
RULE = f"{API}/unpaid-180"


# ------------------------------------------------------------------ helpers
async def bought(client, h, clock, no, pcs=100, claim=True, rate=1000):  # noqa: F811
    """``pcs`` pieces of ``rate`` + 3% on the 10th of month 0; the credit is claimed in the return of that month."""
    a, c = supplier(), await _ctx(client, h)
    did = await dealer_of(client, h, gstin=a)
    day = clock.today
    p = await _post(client, h, (await _create(client, h, payload(
        c, [piece_line(c, pcs=pcs, rate=str(rate))], dealer_id=did, invoice_no=no, supplier_invoice_date=str(day), transaction_date=str(day),
        credit_date=str(day), **cgst_sgst(c))))["id"])
    r = await client.get(f"{API}/input-credit/of/purchase/{p['id']}", headers=h)
    d = r.json()
    if claim:
        await upload(client, h, clock.period(0), content(clock.period(0), [line(a, no, day, pcs * rate, D(pcs) * rate * 3 / 100)], mark=no))
        d = await confirm(client, h, await detail(client, h, d["row"]["id"]))
    return did, p, d["row"]["id"]


async def pay(client, h, did, p, amount, **kw):  # noqa: F811
    return await _save(client, h, did, [purchase(p["id"], value_by_money=amount)], payments=[cash(amount)], **kw)


async def due(client, h, i) -> dict | None:  # noqa: F811
    r = await client.get(RULE, headers=h)
    assert r.status_code == 200, r.text
    return next((x for x in r.json() if x["document_id"] == i), None)


async def decide(client, h, i, status=200, amount=None):  # noqa: F811
    if amount is None:
        amount = (await due(client, h, i))["proposal"]["amount"]
        amount = {k: amount[k] for k in ("cgst", "sgst", "igst")}
    r = await client.post(f"{RULE}/{i}", headers=h, json={"amount": amount})
    assert r.status_code == status, r.text
    return r.json()


async def problems(client, h, period) -> list[str]:  # noqa: F811
    r = await client.get(f"{API}/months/{period}/credit-problems", headers=h)
    assert r.status_code == 200, r.text
    return [p["code"] for p in r.json()]


async def note(client, h, ret, no, day, tax, status=201):  # noqa: F811
    r = await client.post(f"/api/purchase-returns/{ret['id']}/credit-notes", headers=h, json={
        "note_no": no, "note_date": str(day), "taxable": str(D(tax) * 100 / 3), **half(tax)})
    assert r.status_code == status, r.text
    return r.json()


# ------------------------------------------------------------------ examples 3 and 4
async def test_the_unpaid_share_is_given_back_and_claimed_again(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "U-1", pcs=50)                      # 50,000 + 1,500
    t = await pay(client, h, did, p, 30900)
    clock.go(6, 28)                                                              # the 180 days are over
    row = await due(client, h, i)
    assert (row["state"], row["unpaid"], row["proposal"]["amount"]["total"], row["proposal"]["period"], row["proposal"]["can_decide"]) == (
        "decide", "20600.00", "600.00", clock.period(7), False)
    await decide(client, h, i, 409)                                              # its return's month has not begun
    clock.go(7, 5)
    # A payment made after the last day does not change what was unpaid on it.
    late = await pay(client, h, did, p, 5150)
    assert (await due(client, h, i))["proposal"]["amount"]["total"] == "600.00"
    await decide(client, h, i, 409, half("599"))
    assert "undecided_180" in await problems(client, h, clock.period(7))
    await decide(client, h, i)
    d = await detail(client, h, i)
    assert states(d) == {"claimed": "900.00", "temporarily_reversed": "600.00"}
    assert [r["cause"] for r in d["open_reasons"]] == ["unpaid_180"]
    # The late payment is claimed again: in the month in which it was made.
    row = await due(client, h, i)
    assert (row["proposal"]["kind"], row["proposal"]["period"], row["proposal"]["amount"]["total"]) == ("reclaim", clock.period(7), "150.00")
    await decide(client, h, i)
    # A cancelled payment is worked out again in the same open return.
    r = await client.post(f"{TXN}/{late['id']}/cancel", headers=h, json={"version": 1, "reason": "The cheque came back"})
    assert r.status_code == 200, r.text
    assert (await due(client, h, i))["proposal"]["amount"]["total"] == "150.00"
    await decide(client, h, i)
    assert states(await detail(client, h, i)) == {"claimed": "900.00", "temporarily_reversed": "600.00"}
    clock.go(9, 10)
    await pay(client, h, did, p, 10300)
    await decide(client, h, i)
    assert states(await detail(client, h, i)) == {"claimed": "1200.00", "temporarily_reversed": "300.00"}
    await pay(client, h, did, p, 10300)
    row = await due(client, h, i)
    assert (row["proposal"]["kind"], row["proposal"]["amount"]["total"]) == ("reclaim", "300.00")
    await decide(client, h, i)
    assert states(await detail(client, h, i)) == {"claimed": "1500.00"} and await due(client, h, i) is None
    b = await invariant(i)
    assert not b.reasons and t["status"] == "active"


async def test_paid_in_time_or_never_claimed_is_not_given_back(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "U-2")
    await pay(client, h, did, p, 103000)
    did2, p2, i2 = await bought(client, h, clock, "U-3", claim=False)
    clock.go(7, 5)
    assert await due(client, h, i) is None
    row = await due(client, h, i2)                                               # not claimed: only the paid part may be
    assert (row["proposal"], row["claimed"], row["pending"]) == (None, "0.00", "3000.00")
    await pay(client, h, did2, p2, 61800)
    day = clock.month(0) + dt.timedelta(days=9)
    await upload(client, h, clock.period(1), content(clock.period(1), [line((await detail(client, h, i2))["row"]["supplier_gstin"], "U-3",
                                                                            day, 100000, 3000)], mark="U-3"))
    d = await detail(client, h, i2)
    assert d["can_confirm"]["total"] == "1800.00"
    await act(client, h, d, "confirm", 409, amount=half("3000"))
    d = await confirm(client, h, d)
    assert states(d) == {"pending": "1200.00", "claimed": "1800.00"}


async def test_silver_and_a_set_off_count_as_payment(client, h, clock):  # noqa: F811
    """Example 5: 400 g at 150 is a Metal Invoice of 61,800 with GST, so 41,200 of 1,03,000 stays unpaid. The GST we charge on
    the silver and the credit of the purchase are never netted. Then half of the rest is set off."""
    await option("metal_two_supply", "on", clock.first)
    await option("metal_invoice_hsn", "7106", clock.first)
    did, p, i = await bought(client, h, clock, "U-5")
    await _save(client, h, did, [purchase(p["id"], value_by_metal=60000)], rate=150, metals=[metal("400", "100")])
    assert (await _balance(client, h, did))[0] == "41200.00"
    clock.go(6, 28)
    row = await due(client, h, i)
    assert (row["unpaid"], row["tax"], row["proposal"]["amount"]["total"]) == ("41200.00", "3000.00", "1200.00")
    clock.go(6, 1)
    await set_dealer(did, debit_value=20600)
    before = await _balance(client, h, did)
    await _save(client, h, did, [purchase(p["id"], value_by_money=20600), opening(value_by_money=20600)], direction="adjust")
    assert await _balance(client, h, did) == before
    clock.go(6, 28)
    row = await due(client, h, i)
    assert (row["unpaid"], row["proposal"]["amount"]["total"]) == ("20600.00", "600.00")


async def test_a_payment_moved_to_another_day_or_purchase_follows(client, h, clock):  # noqa: F811
    """The day of the payment counts, not the day it was typed."""
    did, p, i = await bought(client, h, clock, "U-4")
    clock.go(7, 5)
    assert (await due(client, h, i))["proposal"]["amount"]["total"] == "3000.00"
    await decide(client, h, i)
    t = await pay(client, h, did, p, 103000, txn_date=str(clock.month(5)))
    row = await due(client, h, i)
    assert (row["proposal"]["redo"], row["proposal"]["kind"], row["proposal"]["amount"]["total"]) == (True, "reclaim", "3000.00")
    await decide(client, h, i)
    assert states(await detail(client, h, i)) == {"claimed": "3000.00"}
    r = await client.post(f"{TXN}/{t['id']}/cancel", headers=h, json={"version": 1, "reason": "Entered on the wrong dealer"})
    assert r.status_code == 200, r.text
    row = await due(client, h, i)
    assert (row["proposal"]["kind"], row["proposal"]["amount"]["total"]) == ("reversal", "3000.00")


# ------------------------------------------------------------------ with a dealer's credit note (the table of section 6)
@pytest.mark.parametrize(("paid", "reversed_", "claimed_after", "reclaimable"), [
    (0, "3000.00", None, "1800.00"), (41200, "1800.00", "1200.00", "600.00"), (92700, "300.00", "1800.00", None)])
async def test_a_credit_note_uses_what_is_already_given_back(client, h, clock, paid, reversed_, claimed_after, reclaimable):  # noqa: F811
    did, p, i = await bought(client, h, clock, f"N-{paid}")
    if paid:
        await pay(client, h, did, p, paid)
    clock.go(7, 5)
    await decide(client, h, i)
    assert states(await detail(client, h, i))["temporarily_reversed"] == reversed_
    ret = await _one(client, h, did, [untagged(p["items"][0]["id"], 40)], method="value")
    await note(client, h, ret, f"DN-{paid}", clock.today, "1200")
    d = await detail(client, h, i)
    want = {"claimed": claimed_after, "temporarily_reversed": reclaimable, "reduced": "1200.00"}
    assert states(d) == {k: v for k, v in want.items() if v}
    await invariant(i)
    # What is left of the reversal is claimed again when the rest is paid, and never more.
    if reclaimable:
        await pay(client, h, did, p, 61800 - paid)
        await decide(client, h, i)
        assert states(await detail(client, h, i)) == {"claimed": "1800.00", "reduced": "1200.00"}


async def test_two_reasons_hold_the_same_credit_once(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "R-1")
    clock.go(7, 5)
    await decide(client, h, i)
    d = await act(client, h, await detail(client, h, i), "reverse", cause="supplier_not_filed", reason="Not filed on the portal")
    assert states(d) == {"temporarily_reversed": "3000.00"} and len(d["open_reasons"]) == 2
    await pay(client, h, did, p, 103000)
    row = await due(client, h, i)                                                # paid, but the supplier has still not filed
    assert (row["proposal"]["kind"], row["proposal"]["amount"]["total"]) == ("changed", "0.00")
    await decide(client, h, i)
    d = await detail(client, h, i)
    assert states(d) == {"temporarily_reversed": "3000.00"} and [r["cause"] for r in d["open_reasons"]] == ["supplier_not_filed"]
    d = await act(client, h, d, "end-reason", entry_id=d["open_reasons"][0]["entry_id"], reason="The supplier has filed now")
    assert states(d) == {"claimed": "3000.00"}
    await invariant(i)


# ------------------------------------------------------------------ interest
def lots(*amounts, claimed=dt.date(2027, 5, 20), back=dt.date(2027, 11, 20)):
    return [interest.Lot(n, claimed, back, D(a)) for n, a in enumerate(amounts, start=1)]


def ledger(*rows, opening="1000") -> list[interest.Line]:
    """(day, balance after it, month of the return or None), after an opening line on 20 May."""
    out, last = [interest.Line(dt.date(2027, 5, 20), "credit", None, Tax(D(opening)), Tax(D(opening)))], D(opening)
    for day, balance, period in rows:
        balance = D(balance)
        out.append(interest.Line(dt.date(2027, *day), "credit" if balance > last else "debit", period, Tax(abs(balance - last)), Tax(balance)))
        last = balance
    return out


EVERY_MONTH = [((6, 20), "600", "2027-05"), ((7, 20), "400", "2027-06"), ((8, 20), "400", None), ((9, 20), "100", "2027-08"),
               ((10, 20), "100", None), ((11, 20), "100", None)]


async def test_the_approved_interest_examples():
    a = interest.method_a(lots("600"), D("18"))
    assert (a.interest, a.parts[0].days) == (D("54.44"), 184)
    b = interest.method_b({1}, lots("600"), ledger(*EVERY_MONTH), D("18"))
    assert (b.interest, [(p.amount, p.days, p.interest) for p in b.parts]) == (
        D("21.15"), [(D("200"), 123, D("12.13")), (D("300"), 61, D("9.02"))])
    # Everything used on the day after the claim is the same as method A; never used is a proven zero.
    whole = [((5, 20), "0", None), *(((m, 20), "0", None) for m in range(6, 12))]
    assert interest.method_b({1}, lots("600"), ledger(*whole), D("18")).interest == D("54.44")
    never = [((m, 20), "1000", None) for m in range(6, 12)]
    assert interest.method_b({1}, lots("600"), ledger(*never), D("18")).interest == D("0")


@pytest.mark.parametrize(("lines", "text"), [
    ([], "start on or before"),
    (ledger(*EVERY_MONTH)[1:], "start on or before"),
    (ledger(*(r for r in EVERY_MONTH if r[0][0] != 8)), "No line for August 2027"),
    (ledger(*EVERY_MONTH[:-1]), "No line for November 2027"),
    ([*ledger(*EVERY_MONTH[:-1]), interest.Line(dt.date(2027, 11, 20), "debit", None, Tax(D("5")), Tax(D("100")))], "does not follow")])
async def test_missing_ledger_lines_are_never_a_zero(lines, text):
    r = interest.method_b({1}, lots("600"), lines, D("18"))
    assert r.interest is None and text in r.problem and not r.parts


async def test_one_balance_never_covers_two_reversals():
    """600 on the ledger cannot stand for two reversals of 600: one of them was used."""
    rows = [((m, 20), "600", None) for m in range(6, 12)]
    both = interest.method_b({1, 2}, lots("600", "600"), ledger(*rows, opening="1200"), D("18"))
    assert sum(p.amount for p in both.parts) == D("600")
    apart = [interest.method_b({n}, lots("600", "600"), ledger(*rows, opening="1200"), D("18")).interest for n in (1, 2)]
    assert sum(apart) == both.interest and apart[1] == 0                         # the older one is used first


async def ledger_line(client, h, day, kind, tax, balance, status=201, **kw):  # noqa: F811
    r = await client.post(f"{API}/credit-ledger", headers=h, json={"entry_date": str(day), "kind": kind, **half(tax), "balance": half(balance), **kw})
    assert r.status_code == status, r.text
    return r.json()


async def set_option(client, h, key, value, start, status=201, **kw):  # noqa: F811
    r = await client.post(f"{API}/options", headers=h, json={"option_key": key, "value": value, "valid_from": str(start),
                                                            "reason": "Entered for the shop", **kw})
    assert r.status_code == status, r.text
    return r.json()


async def test_a_return_waits_for_the_decision_the_method_and_the_review(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "F-1", pcs=20)                      # GST 600
    for n in range(7):
        await file_month(client, h, clock, n)
    clock.go(8, 20)
    seven = clock.period(7)
    await file(client, h, seven, reason="Filed by the accountant")

    async def refused(*texts):
        r = await file(client, h, seven, "GSTR3B", portal=ZERO, status=409)
        assert all(t in r["message"] for t in texts), r["message"]
    await refused("180 days", "Decide it first")
    await decide(client, h, i)
    await refused("method is not confirmed")
    url = f"{API}/reversal-interest"

    async def row(**params):
        out = (await client.get(url, headers=h, params={"period": seven, "filed_on": str(clock.today), **params})).json()
        return next(x for x in out if x["document_id"] == i)
    x = await row()
    assert (x["method"], x["method_a"]["interest"], x["method_b"]["interest"]) == (None, None, None) and "rate" in x["method_a"]["problem"]
    await set_option(client, h, "reversal_interest", "18", clock.today)
    x = await row()
    days = (clock.today - (clock.month(1) + dt.timedelta(days=19))).days
    want = (D("600") * 18 * days / 36500).quantize(D("0.01"), "ROUND_HALF_UP")
    assert (x["method_a"]["interest"], x["method_b"]["interest"]) == (str(want), None)
    review = {"filed_on": str(clock.today), "interest": str(want)}
    r = await client.post(f"{url}/{x['entry_id']}", headers=h, json=review)
    assert r.status_code == 409 and "has not confirmed the interest method" in r.json()["message"], r.text
    # The method is entered with who confirmed it and when; the ERP never chooses one.
    await set_option(client, h, "interest_method", "a", clock.today, 422)
    opts = await set_option(client, h, "interest_method", "a", clock.today, confirmed_by="A. Consultant", confirmed_on=str(clock.today))
    assert any(o["option_key"] == "interest_method" and "Confirmed by A. Consultant on" in o["reason"] for o in opts)
    await refused("nobody has reviewed")
    r = await client.post(f"{url}/{x['entry_id']}", headers=h, json={**review, "interest": "0"})
    assert r.status_code == 409 and "is now" in r.json()["message"], r.text
    r = await client.post(f"{url}/{x['entry_id']}", headers=h, json=review)
    assert r.status_code == 204, r.text
    clock.go(8, 21)                                                              # filed a day later: one more day of interest
    await refused("Review it again")
    clock.go(8, 20)
    done = await file(client, h, seven, "GSTR3B", portal=ZERO)
    kept = next(f for f in done["filings"] if f["form"] == "GSTR3B") if "filings" in done else None
    assert kept is None or kept["arn"]
    d = await detail(client, h, i)
    assert d["filed"]["temporarily_reversed"]["total"] == "600.00"
    x = await row()
    assert (x["planned"], x["reviewed"]) == (False, str(want))


async def test_method_b_reads_the_credit_ledger(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "B-1", pcs=20)
    await file_month(client, h, clock, 0)                                        # claimed on the 20th of month 1
    clock.go(7, 5)
    await decide(client, h, i)
    await set_option(client, h, "reversal_interest", "18", clock.today)
    clock.go(8, 20)
    await ledger_line(client, h, clock.month(1).replace(day=20), "credit", "600", "600", return_period=clock.period(0))
    await ledger_line(client, h, clock.month(3).replace(day=20), "debit", "200", "400", return_period=clock.period(2))

    async def b():
        rows = (await client.get(f"{API}/reversal-interest", headers=h, params={"period": clock.period(7), "filed_on": str(clock.today)})).json()
        return next(x for x in rows if x["document_id"] == i)["method_b"]
    assert (await b())["interest"] is None and "No line for" in (await b())["problem"]
    for n in (2, 4, 5, 6, 7, 8):
        await ledger_line(client, h, clock.month(n).replace(day=20), "debit", "0", "600" if n == 2 else "400")
    r = await b()
    days = (clock.today - clock.month(3).replace(day=20)).days
    assert r["interest"] == str((D(200) * 18 * days / 36500).quantize(D("0.01"), "ROUND_HALF_UP")), r
    # A wrong line is corrected, never changed; the gap shows again.
    rows = (await client.get(f"{API}/credit-ledger", headers=h)).json()
    wrong = next(x for x in rows if x["entry_date"] == str(clock.month(3).replace(day=20)))
    r = await client.post(f"{API}/credit-ledger/{wrong['id']}/correct", headers=h, json={"reason": "Wrong amount typed"})
    assert r.status_code == 200 and next(x for x in r.json() if x["id"] == wrong["id"])["status"] == "corrected"
    assert (await b())["interest"] is None
    assert (await client.post(f"{API}/credit-ledger/{wrong['id']}/correct", headers=h, json={"reason": "Once more now"})).status_code == 404


# ------------------------------------------------------------------ suppliers who did not file; earlier purchases
async def test_the_yearly_list_of_suppliers(client, h, this_century, clock):  # noqa: F811
    _, _, i = await bought(client, h, clock, "S-1")
    await file_month(client, h, clock, 0)
    y = clock.month(0).year
    fy, url = f"{y}-{(y + 1) % 100:02d}", f"{API}/supplier-filing"

    async def listed():
        out = (await client.get(url, headers=h, params={"fy": fy})).json()
        assert out["check_by"] == f"{y + 1}-09-30"
        return next(d for s in out["suppliers"] for d in s["documents"] if d["id"] == i)
    assert ((await listed())["state"], (await listed())["claimed"]) == ("to_check", "3000.00")

    async def answer(filed, status=200, ids=None):
        r = await client.post(f"{url}/{fy}", headers=h, json={"document_ids": ids or [i], "filed": filed, "reason": "Seen on the portal"})
        assert r.status_code == status, r.text
    await answer(True, 404, [i, 999999])
    await answer(False)
    d = await detail(client, h, i)
    assert (states(d), [r["cause"] for r in d["open_reasons"]]) == ({"temporarily_reversed": "3000.00"}, ["supplier_not_filed"])
    assert (await listed())["state"] == "supplier_not_filed"
    await answer(True)
    assert states(await detail(client, h, i)) == {"claimed": "3000.00"} and (await listed())["state"] == "filed"
    await invariant(i)


async def test_an_earlier_purchase_is_added_by_hand(client, h, clock):  # noqa: F811
    c, a = await _ctx(client, h), supplier()
    did = await dealer_of(client, h, gstin=a)
    old = clock.first - dt.timedelta(days=20)
    ps = [await _post(client, h, (await _create(client, h, payload(
        c, [piece_line(c, pcs=100, rate="1000")], dealer_id=did, invoice_no=no, supplier_invoice_date=str(old), transaction_date=str(old),
        credit_date=str(old), **cgst_sgst(c))))["id"]) for no in ("E-1", "E-2")]
    url = f"{API}/earlier-purchases"
    listed = {x["purchase_id"]: x for x in (await client.get(url, headers=h)).json()}
    assert all(listed[p["id"]]["tax"] == "3000.00" for p in ps)

    async def add(pid, status=201, **kw):
        r = await client.post(url, headers=h, json={"purchase_id": pid, "reason": "Still open with the dealer", **kw})
        assert r.status_code == status, r.text
        return r.json()
    await add(ps[0]["id"], 422, claimed=half("3000"))                            # the day of that return is needed
    await add(ps[0]["id"], 422, claimed=half("3002"), claimed_on=str(clock.first))
    left = await add(ps[0]["id"], claimed=half("3000"), claimed_on=str(clock.first))
    assert ps[0]["id"] not in {x["purchase_id"] for x in left}
    await add(ps[0]["id"], 409, claimed=half("3000"), claimed_on=str(clock.first))
    await add(ps[1]["id"])
    d = [(await client.get(f"{API}/input-credit/of/purchase/{p['id']}", headers=h)).json() for p in ps]
    assert (states(d[0]), states(d[1])) == ({"claimed": "3000.00"}, {"pending": "3000.00"})
    # From now on it is followed like any other: an amendment, and the 180 days.
    r = await client.put(f"/api/purchases/{ps[1]['id']}/amend", headers=h, json={
        **_resubmit(ps[1], invoice_no="E-2A"), "supplier_invoice_date": str(old), "reason": "Invoice number corrected"})
    assert r.status_code == 200, r.text
    assert (await detail(client, h, d[1]["row"]["id"]))["row"]["doc_no"] == "E-2A"
    clock.go(7, 5)
    assert (await due(client, h, d[0]["row"]["id"]))["proposal"]["amount"]["total"] == "3000.00"


async def test_only_the_admin_decides(client, h, clock):  # noqa: F811
    reader = await _user(client, h, ["gst:read", "gst:import_2b"])
    for path in ("unpaid-180", "reversal-interest", "credit-ledger", "supplier-filing", "earlier-purchases",
                 f"months/{clock.period(0)}/credit-problems"):
        assert (await client.get(f"{API}/{path}", headers=reader)).status_code == 200, path
    amount = {"amount": half("1")}
    for path, body in (("unpaid-180/1", amount), ("reversal-interest/1", {"filed_on": str(clock.today), "interest": "0"}),
                       ("credit-ledger", {"entry_date": str(clock.today), "kind": "debit", "balance": half("0")}),
                       ("credit-ledger/1/correct", {"reason": "Not allowed here"}),
                       ("supplier-filing/2027-28", {"document_ids": [1], "filed": True, "reason": "Not allowed here"}),
                       ("earlier-purchases", {"purchase_id": 1, "reason": "Not allowed here"})):
        assert (await client.post(f"{API}/{path}", headers=reader, json=body)).status_code == 403, path


# ------------------------------------------------------------------ at the same time
async def test_two_decisions_at_once_count_once(client, h, clock):  # noqa: F811
    _, _, i = await bought(client, h, clock, "C-1")
    clock.go(7, 5)
    amount = {k: v for k, v in (await due(client, h, i))["proposal"]["amount"].items() if k != "total"}
    done = await asyncio.gather(*(client.post(f"{RULE}/{i}", headers=h, json={"amount": amount}) for _ in range(3)))
    assert sorted(r.status_code for r in done) == [200, 409, 409], [r.text for r in done]
    assert states(await detail(client, h, i)) == {"temporarily_reversed": "3000.00"}
    await invariant(i)


async def test_a_payment_racing_the_decision_never_leaves_a_wrong_reversal(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "C-2")
    clock.go(7, 5)
    amount = {k: v for k, v in (await due(client, h, i))["proposal"]["amount"].items() if k != "total"}
    pay_body = {"dealer_id": did, "direction": "pay", "txn_date": str(clock.month(5)), "payments": [cash(103000)], "metals": [],
                "allocations": [purchase(p["id"], value_by_money=103000)]}
    a, b = await asyncio.gather(client.post(f"{RULE}/{i}", headers=h, json={"amount": amount}),
                                client.post(TXN, headers={**h, "Idempotency-Key": f"race-payment-{p['id']}"}, json=pay_body))
    assert b.status_code == 201 and a.status_code in (200, 409), (a.text, b.text)
    row = await due(client, h, i)
    if a.status_code == 200:                                                     # decided first: the payment opens it again
        assert (row["proposal"]["kind"], row["proposal"]["amount"]["total"]) == ("reclaim", "3000.00")
    else:
        assert row is None and states(await detail(client, h, i)) == {"claimed": "3000.00"}


# ------------------------------------------------------------------ the interest changed by hand (2026-12-27)
async def test_the_180_day_interest_can_be_adjusted_with_a_reason(client, h, clock):  # noqa: F811
    """The ERP's own figure, the adjusted one, the difference, who, when and why all stay; the return takes the adjusted one."""
    from tests.test_gst_gstr3b import table, three
    did, p, i = await bought(client, h, clock, "AD-1", pcs=20)
    for n in range(7):
        await file_month(client, h, clock, n)
    clock.go(8, 20)
    seven, url = clock.period(7), f"{API}/reversal-interest"
    await file(client, h, seven, reason="Filed by the accountant")
    await decide(client, h, i)
    await set_option(client, h, "reversal_interest", "18", clock.today)
    await set_option(client, h, "interest_method", "a", clock.today, confirmed_by="A. Consultant", confirmed_on=str(clock.today))

    async def row(day=None):
        out = (await client.get(url, headers=h, params={"period": seven, "filed_on": str(day or clock.today)})).json()
        return next(x for x in out if x["document_id"] == i)

    async def send(status=204, **kw):
        r = await client.post(f"{url}/{x['entry_id']}", headers=h, json={"filed_on": str(clock.today), "interest": worked, **kw})
        assert r.status_code == status, r.text
        return r
    x = await row()
    worked = x["method_a"]["interest"]
    assert (x["adjustment"], x["adjustments"]) == (None, [])
    r = await send(422, adjusted="25.00", reason="  no ")
    assert "reason" in r.json()["details"]["field_errors"]
    await send(422, adjusted="-1", reason="Below zero is no interest")
    r = await client.post(f"{url}/{x['entry_id']}", headers=h, json={
        "filed_on": str(clock.today), "interest": "1.00", "adjusted": "25.00", "reason": "An old screen"})
    assert r.status_code == 409 and "is now" in r.json()["message"]                # the calculation has to be the present one
    reader = await _reader(client, h)
    assert (await client.post(f"{url}/{x['entry_id']}", headers=reader, json={
        "filed_on": str(clock.today), "interest": worked, "adjusted": "25.00", "reason": "Not allowed"})).status_code == 403

    await send(adjusted="25.00", reason="Consultant's letter of today")
    x = await row()
    a = x["adjustment"]
    assert (x["reviewed"], a["calculated"], a["adjusted"], D(a["difference"]), a["reason"], a["filed_on"]) == (
        "25.00", worked, "25.00", D("25.00") - D(worked), "Consultant's letter of today", str(clock.today))
    assert a["actor_name"] and a["at"] and x["method_a"]["interest"] == worked
    r3 = await three(client, h, seven, filed_on=str(clock.today))
    assert table(r3, "5.1i") == ("0.00", "12.50", "12.50")
    # Another filing day is another calculation: the adjustment is looked at again.
    assert "adjusted to 25.00" in str((await client.get(f"{API}/months/{seven}/gstr3b", headers=h, params={
        "filed_on": str(clock.today + dt.timedelta(days=1))})).json()["points"])
    # The ERP's figure confirmed instead, then adjusted once more: nothing of it is lost.
    await send()
    assert ((await row())["adjustment"], (await row())["reviewed"]) == (None, worked)
    await send(adjusted="30.00", reason="Second letter of the consultant")
    x = await row()
    assert [y["adjusted"] for y in x["adjustments"]] == ["25.00", "30.00"] and x["adjustment"]["adjusted"] == "30.00"
    await file(client, h, seven, "GSTR3B", portal=ZERO)
    kept = (await _db(lambda s: _figures_of(s, seven)))["credit_reversals"]
    mine = next(y for y in kept if y["entry_id"] == x["entry_id"])
    assert (mine["interest"], mine["interest_calculated"], mine["interest_reason"]) == ("30.00", worked, "Second letter of the consultant")
    await send(409, adjusted="1.00", reason="After the return was filed")


async def _reader(client, h):  # noqa: F811
    from tests.test_inventory_edit import _user
    return await _user(client, h, ["gst:read"])


async def _figures_of(s, period):
    from sqlalchemy import select

    from app.modules.gst.document_models import GstPeriod
    from app.modules.gst.return_models import GstPeriodFiling
    return (await s.execute(select(GstPeriodFiling.figures).join(GstPeriod, GstPeriod.id == GstPeriodFiling.period_id).where(
        GstPeriod.period == period, GstPeriodFiling.form == "GSTR3B"))).scalar_one()
