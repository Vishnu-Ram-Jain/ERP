"""The complete GSTR-3B (GST Phase 2, section 10): worked example 13 to the paisa on real records, what keeps a return from
being ready, the frozen copy, the balances of the portal, and GST payments with the Day Book and Profit & Loss."""
import asyncio
import datetime as dt
import uuid

import pytest

from app.modules.gst import gstr3b, options
from app.modules.gst.document_models import GstOption
from app.modules.itc.amounts import Tax
from tests.gst_credit import D, act, compared, confirm, content, credit_of, expense, gst_bill, line, supplier, upload
from tests.gst_register import bill, filing_clock, option  # noqa: F401
from tests.test_dealer_transactions import _save, opening
from tests.test_gst_dealer_silver import dealer_of, grams, rate
from tests.test_gst_gifts import give
from tests.test_gst_returns import accountant, codes, file, figures, month, of, tables_of
from tests.test_gst_sale_documents import ADDRESS, edited, pieces
from tests.test_itc_credit_notes import gave_back
from tests.test_itc_register import ZERO, claimed, clock, detail, file_month, h  # noqa: F401
from tests.test_itc_unpaid import bought, decide, note, set_option
from tests.test_purchase_returns import _tag_pieces
from tests.test_sales import _db, customer, saved
from tests.test_tagging_phase3 import _stored

API = "/api/gst"
WHY = "Checked with the accountant"


def key(h) -> dict:  # noqa: F811
    return {**h, "Idempotency-Key": f"gst-{uuid.uuid4().hex}"}


async def three(client, h, period, **params) -> dict:  # noqa: F811
    r = await client.get(f"{API}/months/{period}/gstr3b", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def table(b3, name) -> tuple[str, str, str]:
    x = next(x for x in b3["lines"] if x["table"] == name)["calculated"]
    return x["igst"], x["cgst"], x["sgst"]


def heads(x) -> tuple[str, str, str]:
    return x["igst"], x["cgst"], x["sgst"]


def open_points(b3) -> dict[str, list[str]]:
    """{code: texts} of what keeps the return from being ready."""
    out: dict[str, list[str]] = {}
    for p in b3["points"]:
        if p["type"] == "blocking" or p["type"] == "to_explain" and p["state"] == "open":
            out.setdefault(p["code"].removeprefix("r3_"), []).append(p["text"])
    return out


async def explain(client, h, period, *names) -> None:  # noqa: F811
    keys = [p["key"] for p in (await three(client, h, period))["points"] if p["code"].removeprefix("r3_") in names]
    r = await client.post(f"{API}/months/{period}/notes", headers=h, json={"keys": keys, "state": "explained", "note": WHY})
    assert r.status_code == 201, r.text


async def balance(client, h, period, ledger, kind="opening", version=0, status=201, **kw):  # noqa: F811
    r = await client.post(f"{API}/months/{period}/balances", headers=h, json={"ledger": ledger, "kind": kind, "version": version, **kw})
    assert r.status_code == status, r.text
    return r.json()


async def pay(client, h, period, day, status=201, headers=None, **kw):  # noqa: F811
    body = {"period": period, "paid_on": str(day), "mode": "Bank Transfer", "reference": f"CPIN{uuid.uuid4().hex[:10]}", **kw}
    r = await client.post(f"{API}/payments", headers=headers or key(h), json=body)
    assert r.status_code == status, r.text
    return r.json()


async def confirmed(client, h, clock, what, source_id):  # noqa: F811
    r = await client.get(f"{API}/input-credit/of/{what}/{source_id}", headers=h)
    assert r.status_code == 200, r.text
    return await confirm(client, h, r.json())


# ------------------------------------------------------------------ example 13
async def test_the_complete_return_of_the_worked_month(client, h, clock):  # noqa: F811
    await option("metal_two_supply", "on", clock.first)
    await option("metal_invoice_hsn", "7106", clock.first)
    await option("rcm_rent", "997212@18", clock.first)
    # Months 0 to 6: an invoice never paid (GST 600), a sold piece that comes back, and two pieces with claimed credit.
    _, _, unpaid = await bought(client, h, clock, "E-0", pcs=20)
    for n in range(6):
        await file_month(client, h, clock, n)
    cust = await customer(client, h, **ADDRESS)
    returned, stays = await pieces(client, h, "20000", "1000")
    old = await saved(client, h, bill(cust, [returned, stays]))
    six, p = clock.period(6), clock.period(7)
    a = supplier()
    pid, rows = await _purchase(client, h, clock, a, "E-6", 2, 1800)
    await upload(client, h, six, content(six, [line(a, "E-6", clock.today, "3600", "108")], mark="six"))
    await confirmed(client, h, clock, "purchase", pid)
    gift, _ = await _tag_pieces(client, h, rows, 2)
    clock.go(7, 5)
    await file(client, h, six, reason="Filed by the accountant")
    await file(client, h, six, "GSTR3B")

    # Month 7: sales, our silver given to a dealer, a credit note of ours, rent under reverse charge.
    await saved(client, h, bill(cust, await pieces(client, h, "1000000")))
    s = await edited(client, h, old, remove_product_ids=[returned])
    await rate(client, h, clock.today, 100)
    await _save(client, h, await dealer_of(client, h, credit_metal="600"), [opening(metal_by_metal=600)], **grams(600))
    rent = await expense(client, h, clock, {"supplier_name": "The Landlord", "taxable": "20000", "reverse_charge_case": "rcm_rent"}, amount="20000")
    # Purchases, an expense, gifts bought as gifts, a purchase return with the dealer's note.
    b, c, e, g = supplier(), supplier("27"), supplier(), supplier()
    pid, rows = await _purchase(client, h, clock, b, "E-L", 500, 1000)
    ret = await gave_back(client, h, rows["dealer_id"], rows, 100)
    other = await expense(client, h, clock, gst_bill(c, "E-I", clock.today, "200000", "3"))
    cost = await expense(client, h, clock, gst_bill(e, "E-E", clock.today, "10000"))
    await expense(client, h, clock, gst_bill(g, "E-G", clock.today, "2000", claim="no", reason="Bought as gifts"))
    await give(client, h, s["id"], tag_number=(await _stored(gift)).tag_number)                 # 27 + 27, claimed in month 6
    late = (await cards(client, h))["unpaid"]
    await decide(client, h, unpaid)                                                             # 300 + 300, 180 days
    now = (await cards(client, h))["unpaid"]
    assert (late[0] - now[0], D(late[1]) - D(now[1])) == (1, D(600))                           # given back: nothing to decide any more
    day = clock.today
    clock.go(7, 25)
    assert set(open_points(await three(client, h, p))) >= {"gstr1", "gstr2b", "decide", "cash"}
    await upload(client, h, p, content(p, [
        line(b, "E-L", day, "500000", "15000"), line(c, "E-I", day, "200000", "6000", igst=True), line(e, "E-E", day, "10000", "1800"),
        line(g, "E-G", day, "2000", "360"), line(b, "E-CN", day, "100000", "3000", typ="C"), line(a, "E-X", day, "20000", "600")]))
    await note(client, h, ret, "E-CN", day, "3000")
    await confirmed(client, h, clock, "purchase", pid)
    for x in (other, cost, rent):
        await confirmed(client, h, clock, "bill", x["gst_bill"]["id"])

    clock.go(8, 20)
    await file(client, h, p, reason="Filed by the accountant")
    r3 = await three(client, h, p)
    assert (r3["outward"]["taxable"], *table(r3, "3.1a")) == ("1040000.00", "0.00", "15600.00", "15600.00")
    assert (r3["lines"][1]["calculated"]["taxable"], *table(r3, "3.1d")) == ("20000.00", "0.00", "1800.00", "1800.00")
    assert table(r3, "4A3") == ("0.00", "1800.00", "1800.00") and table(r3, "4A5") == ("6000.00", "7080.00", "7080.00")
    assert table(r3, "4B1") == ("0.00", "207.00", "207.00") and table(r3, "4B2") == ("0.00", "300.00", "300.00")
    assert table(r3, "4C") == ("6000.00", "8373.00", "8373.00")

    # The portal shows 300 + 300 more: one invoice that is only there. The month is not ready until somebody decides.
    portal = next(x for x in r3["lines"] if x["table"] == "4A5")["portal"]
    assert heads(portal) == ("6000.00", "7380.00", "7380.00") and r3["state"] == "provisional"
    left = open_points(r3)
    assert len(left["line"]) == 1 and "E-X" in left["line"][0] and "credit" not in left
    x = (await compared(client, h, p, search="E-X"))["E-X"]
    r = await client.post(f"{API}/gstr2b/decide", headers=h, json={"line_id": x["line"]["id"], "decision": "not_ours", "reason": "Not our order"})
    assert r.status_code == 204, r.text

    # What the portal shows as opening credit, and the interest of the 180 days once its method is confirmed.
    assert "interest" in open_points(await three(client, h, p))
    await set_option(client, h, "reversal_interest", "18", clock.today)
    await set_option(client, h, "interest_method", "a", clock.today, confirmed_by="A. Consultant", confirmed_on=str(clock.today))
    listed = (await client.get(f"{API}/reversal-interest", headers=h, params={"period": p, "filed_on": str(clock.today)})).json()
    mine = next(x for x in listed if x["document_id"] == unpaid)
    interest = D(mine["method_a"]["interest"])
    r = await client.post(f"{API}/reversal-interest/{mine['entry_id']}", headers=h, json={"filed_on": str(clock.today), "interest": str(interest)})
    assert r.status_code == 204, r.text
    r3 = await balance(client, h, p, "credit", cgst="1000", sgst="1000")
    assert heads(r3["available"]) == ("6000.00", "9373.00", "9373.00")
    assert {k: v for k, v in r3["use"].items() if D(v)} == {"igst_cgst": "3000.00", "igst_sgst": "3000.00", "cgst_cgst": "9373.00",
                                                           "sgst_sgst": "9373.00"}
    assert heads(r3["cash"]) == ("0.00", "3227.00", "3227.00") and heads(r3["cash_reverse"]) == ("0.00", "1800.00", "1800.00")
    assert D(r3["total_cash"]) == 10054 + interest and D(r3["to_pay"]["cgst"]) == 5027
    assert heads(next(x for x in r3["ledgers"] if x["ledger"] == "credit")["closing"]) == ("0.00", "0.00", "0.00")
    left = open_points(r3)
    assert set(left) == {"cash", "opening_differs"} and "10,054.00" in left["cash"][0]
    await pay(client, h, p, clock.today, cgst="5027", sgst="5027", interest=str(interest))
    await explain(client, h, p, "opening_differs")
    r3 = await three(client, h, p)
    assert (r3["state"], open_points(r3)) == ("ready", {}) and r3["heading"].startswith("Ready to file")

    # Recorded without a reason: nothing is open and nothing differs. From then on it is a copy.
    await file(client, h, p, "GSTR3B", reason="")
    done = await three(client, h, p)
    assert (done["state"], done["filed"]["use"], done["total_cash"]) == ("filed", r3["use"], r3["total_cash"])
    assert all(x["filed"] is None or of(x["filed"]) == of(x["calculated"]) for x in done["lines"])
    after = await three(client, h, clock.period(8))
    assert {x["ledger"]: (x["known"], x["previous_filed"], heads(x["opening"])) for x in after["ledgers"]}["credit"] == (
        True, True, ("0.00", "0.00", "0.00"))
    costs = (await client.get("/api/reports/profit-loss", headers=h, params={"date_from": str(clock.today), "date_to": str(clock.today)})).json()
    assert D(costs["gst_interest"]) == interest and D(costs["net_profit"]) == -interest


async def _purchase(client, h, clock, gstin, no, pcs, rate) -> tuple[int, dict]:  # noqa: F811
    from tests.test_purchase_transaction_type import _create, _ctx, _post, cgst_sgst, payload, piece_line
    c, day = await _ctx(client, h), str(clock.today)
    did = await dealer_of(client, h, gstin=gstin)
    p = await _post(client, h, (await _create(client, h, payload(
        c, [piece_line(c, pcs=pcs, rate=str(rate))], dealer_id=did, invoice_no=no, supplier_invoice_date=day, transaction_date=day,
        credit_date=day, **cgst_sgst(c))))["id"])
    return p["id"], p


# ------------------------------------------------------------------ one amount after the other
@pytest.mark.parametrize("amount,by,want", [
    ("54.44", ("300", "300", "0"), ("27.22", "27.22", "0")), ("0.01", ("300", "300", "0"), ("0.01", "0.00", "0")),
    ("10", ("0", "0", "77"), ("0", "0", "10.00")), ("1", ("1", "1", "1"), None)])
async def test_interest_is_split_over_its_taxes_and_adds_up(amount, by, want):
    got = gstr3b.split(D(amount), Tax(*map(D, by)))
    assert got.total == D(amount) and min(got) >= 0
    if want:
        assert tuple(got) == tuple(map(D, want))


async def test_late_interest_is_only_on_the_tax_the_cash_ledger_did_not_hold():
    tax = Tax(D("3650"), D("3650"), D("0"))
    assert gstr3b.late_interest(tax, Tax(D("0"), D("3650"), D("9")), 10, D("18")) == Tax(D("18.00"), D("0.00"), D("0.00"))


# ------------------------------------------------------------------ recording it
async def sold(client, h, *prices) -> dict:  # noqa: F811
    return await saved(client, h, bill(await customer(client, h, **ADDRESS), await pieces(client, h, *prices)))


async def test_a_return_filed_with_other_figures_stays_visible(client, h, clock):  # noqa: F811
    p0, p1 = clock.period(0), clock.period(1)
    await sold(client, h, "100000")                                               # GST 3,000
    clock.go(1, 20)
    await file(client, h, p0, reason=WHY)
    b3 = await three(client, h, p0)
    form = tables_of(b3)
    base = {"form": "GSTR3B", "arn": "AA360000000077", "filed_on": str(clock.today), "portal": of(b3["outward"]),
            "version": (await month(client, h, p0))["version"], "reason": WHY}

    async def send(status, **kw):
        r = await client.post(f"{API}/months/{p0}/filings", headers=h, json={**base, **kw})
        assert r.status_code == status, r.text
        return r.json()
    assert "every table" in (await send(422))["message"]
    # Credit that does not exist cannot have been used; and what was filed otherwise needs its reason.
    await balance(client, h, p0, "credit")
    r = await send(422, tables={**form, "use": {**form["use"], "cgst_cgst": "5"}})
    assert "More central tax credit is used" in r["message"]
    assert "enter the reason" in (await send(422, tables=form, reason=""))["message"]
    fee = {**form, "late_fee": {"cgst": "25", "sgst": "25", "igst": "0"}}
    assert (await send(409, tables={**fee, "seen_net": {"cgst": "1", "sgst": "1", "igst": "0"}}))["message"].startswith("The input credit")
    await send(201, tables=fee)
    done = await three(client, h, p0)
    late = next(x for x in done["lines"] if x["table"] == "5.1f")
    assert (done["state"], done["arn"], of(late["calculated"])["cgst"], of(late["filed"])["cgst"]) == ("filed", "AA360000000077", "0.00", "25.00")
    # The difference is carried as information: seen in the next month, holding up nothing.
    note_ = codes(await month(client, h, p1))["r3_filed_differs"]
    assert note_["type"] == "information" and "Late fee" in note_["text"]
    # What happens afterwards changes nothing in the copy.
    before = await three(client, h, p0)
    await pay(client, h, p0, clock.today, cgst="1500", sgst="1500")
    r = await client.post(f"{API}/months/{p0}/balances", headers=h, json={"ledger": "credit", "kind": "opening", "version": 1, "cgst": "5",
                                                                          "reason": WHY})
    assert r.status_code == 409 and await three(client, h, p0) == before


async def test_a_credit_below_zero_is_tax_to_pay_and_a_month_follows_the_one_before(client, h, clock):  # noqa: F811
    """Claimed in month 0 and left over; given back in month 1, more than the balance the portal shows."""
    e, d = await claimed(client, h, clock, "CH-1", "10000")                        # 900 + 900
    await file_month(client, h, clock, 0)
    p1 = clock.period(1)
    left = {x["ledger"]: x for x in (await three(client, h, p1))["ledgers"]}
    assert heads(left["credit"]["opening"]) == ("0.00", "900.00", "900.00") and left["credit"]["previous_filed"]
    await act(client, h, d, "reverse", cause="supplier_not_filed", reason="Not on the portal")
    r3 = await balance(client, h, p1, "credit", cgst="500", sgst="900")
    assert table(r3, "4B2") == ("0.00", "900.00", "900.00") and heads(r3["added"]) == ("0.00", "400.00", "0.00")
    assert heads(r3["cash"]) == ("0.00", "400.00", "0.00") and "opening_differs" in open_points(r3)
    by = {x["ledger"]: heads(x["closing"]) for x in r3["ledgers"]}
    assert (by["credit"], by["reclaim"]) == (("0.00", "0.00", "0.00"), ("0.00", "900.00", "900.00"))


async def test_a_reclaim_above_the_statement_of_the_portal_is_refused(client, h, clock):  # noqa: F811
    e, d = await claimed(client, h, clock, "ST-1", "10000")
    await file_month(client, h, clock, 0)
    d = await act(client, h, d, "reverse", cause="supplier_not_filed", reason="Not on the portal")
    await file_month(client, h, clock, 1)
    p2 = clock.period(2)
    d = await credit_of(client, h, e)
    entry = next(r["entry_id"] for r in d["open_reasons"])
    await act(client, h, d, "end-reason", entry_id=entry, reason="Filed now")
    r3 = await three(client, h, p2)
    assert table(r3, "4D1") == ("0.00", "900.00", "900.00") == table(r3, "4A5") and "statement" not in open_points(r3)
    r3 = await balance(client, h, p2, "reclaim", cgst="900", sgst="800")
    assert "at most 1,700.00" in open_points(r3)["statement"][0]


async def test_a_mistake_found_after_the_filing(client, h, clock):  # noqa: F811
    """Example 14: 1,800 claimed, personal after all. The interest is shown by both methods and a person reviews it."""
    e, d = await claimed(client, h, clock, "EX-14", "10000")
    await file_month(client, h, clock, 0)
    kept = await three(client, h, clock.period(0))
    await file_month(client, h, clock, 1)
    p = clock.period(2)
    await act(client, h, d, "block", cause="personal", reason="Used at home")
    r3 = await three(client, h, p)
    assert table(r3, "4B1") == ("0.00", "900.00", "900.00") and "Review its interest" in open_points(r3)["interest_other"][0]
    assert "interest" not in open_points(r3)                                      # not the 180 days: nothing is refused
    clock.go(3, 20)
    await set_option(client, h, "reversal_interest", "18", clock.today)
    url, q = f"{API}/reversal-interest", {"period": p, "filed_on": str(clock.today)}
    x = next(x for x in (await client.get(url, headers=h, params=q)).json() if x["document_id"] == d["row"]["id"])
    want = x["method_a"]["interest"]
    assert (x["cause"], x["method"]) == ("personal", None) and D(want) > 0
    r = await client.post(f"{url}/{x['entry_id']}", headers=h, json={"filed_on": q["filed_on"], "interest": "1"})
    assert r.status_code == 409 and "one of the two results" in r.json()["message"]
    r = await client.post(f"{url}/{x['entry_id']}", headers=h, json={"filed_on": q["filed_on"], "interest": want})
    assert r.status_code == 204, r.text
    r3 = await three(client, h, p, filed_on=q["filed_on"])
    assert "interest_other" not in open_points(r3) and sum(map(D, heads(r3["interest_reversals"]))) == D(want)
    assert await three(client, h, clock.period(0)) == kept


async def test_a_note_reversed_by_hand_goes_to_the_table_the_accountant_confirmed(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "NT-1")
    await file_month(client, h, clock, 0)
    ret = await gave_back(client, h, did, p, 40)
    one = clock.period(1)
    await note(client, h, ret, "NT-CN", clock.today, "1200")
    r3 = await three(client, h, one)
    assert table(r3, "wait") == ("0.00", "600.00", "600.00") == tuple(x.lstrip("-") for x in table(r3, "4C")) and "note_table" in open_points(r3)
    await set_option(client, h, "note_table", "4b1", clock.today, confirmed_by="The accountant", confirmed_on=str(clock.today))
    r3 = await three(client, h, one)
    assert table(r3, "4B1") == ("0.00", "600.00", "600.00") and "note_table" not in open_points(r3)
    assert all(x["table"] != "wait" for x in r3["lines"]) and table(r3, "4B2") == ("0.00",) * 3


async def test_credit_not_confirmed_is_on_hold_and_comes_back_once(client, h, clock):  # noqa: F811
    """In the GSTR-2B of month 0 but not claimed: 4(A)(5) without it, explained by the comparison; claimed in month 1 it enters
    the return although that month's GSTR-2B does not have it."""
    a, p0, p1 = supplier(), clock.period(0), clock.period(1)
    e = await expense(client, h, clock, gst_bill(a, "HO-1", clock.today, "10000"))
    await upload(client, h, p0, content(p0, [line(a, "HO-1", clock.today, "10000", "1800")]))
    r3 = await three(client, h, p0)
    assert "credit" not in open_points(r3) and "decide" in open_points(r3)
    await file_month(client, h, clock, 0)
    d = await confirm(client, h, await credit_of(client, h, e), period=p1)
    r3 = await three(client, h, p1)
    net = table(r3, "4C")
    assert net == ("0.00", "900.00", "900.00") and "credit" not in open_points(r3)
    await file_month(client, h, clock, 1)
    assert table(await three(client, h, clock.period(2)), "4C") == ("0.00",) * 3 and d["row"]["id"]


async def test_a_late_return(client, h, clock):  # noqa: F811
    p = clock.period(0)
    await sold(client, h, "100000")
    clock.go(1, 25)                                                               # 5 days late
    await file(client, h, p, reason=WHY)
    r3 = await three(client, h, p)                                                # nothing saved: the law; only the turnover is asked
    assert (r3["days_late"], r3["late_fee_known"], r3["interest_known"]) == (5, False, True) and "turnover group" in open_points(r3)["late"][0]
    assert fee(r3) == (False, "", 10000, 250) and table(r3, "5.1i") == ("0.00", "3.70", "3.70")
    await set_option(client, h, "turnover_band", f"{turnover_year(p)}@large", clock.today)
    r3 = await three(client, h, p)
    assert table(r3, "5.1f") == ("0.00", "125.00", "125.00") and "late" not in open_points(r3)
    assert table(r3, "5.1i") == ("0.00", "3.70", "3.70")                          # 1,500 x 18% x 5 / 365
    r3 = await balance(client, h, p, "cash", cgst="500", sgst="1500")
    assert table(r3, "5.1i")[1:] == ("2.47", "0.00") and heads(r3["to_pay"]) == ("0.00", "1000.00", "0.00")
    assert (await three(client, h, p, filed_on=str(clock.month(1).replace(day=20))))["days_late"] == 0


def turnover_year(p: str) -> str:
    """The financial year before the one of month ``p``, as the turnover group keeps it: "2526"."""
    y = int(p[2:4]) - (0 if p[5:] >= "04" else 1)
    return f"{y - 1:02d}{y:02d}"


def fee(b3) -> tuple:
    w = b3["late_fee_work"]
    assert sum(map(D, table(b3, "5.1f"))) == D(w["fee"]) and b3["late_fee_known"] == (not w["missing"])
    return w["nil"], w["band"], w["limit"] and int(D(w["limit"])), int(D(w["fee"]))


@pytest.mark.parametrize("band,days,want", [
    ("small", 40, 2000), ("small", 41, 2000), ("small", 39, 1950), ("medium", 100, 5000), ("medium", 101, 5000), ("large", 199, 9950), ("large", 201, 10000)])
async def test_the_highest_late_fee_follows_the_turnover_of_the_year_before(client, h, clock, band, days, want):  # noqa: F811
    async def work(session):
        session.add(GstOption(option_key="turnover_band", value=f"{turnover_year(p)}@{band}", valid_from=day, reason="Test"))
        await session.flush()
        law = [await gstr3b.late_fee(session, p, days, tax, day) for tax in (D("0.01"), D(0))]
        for k, v in FEES.items():
            session.add(GstOption(option_key=k, value=v, valid_from=day, reason="Test"))
        await session.flush()
        saved = [await gstr3b.late_fee(session, p, days, tax, day) for tax in (D("0.01"), D(0))]
        await session.rollback()
        return law, saved
    p, day = clock.period(0), clock.today
    (out, nil), saved = await _db(work)
    assert saved == [out, nil]                                                    # the law's amounts, saved or not
    assert (out.band, out.fee, out.before_limit, out.missing) == (band, want, 50 * days, []) and out.limit == {"small": 2000, "medium": 5000, "large": 10000}[band]
    assert (nil.nil, nil.fee, nil.missing) == (True, min(20 * days, 500), [])                    # whatever the turnover


async def test_a_saved_amount_wins_over_the_law_from_its_own_day(client, h, clock):  # noqa: F811
    async def work(session):
        got = [await options.late_value(session, k, day) for k in FEES]
        for k in FEES:
            session.add(GstOption(option_key=k, value="0" if k == "late_fee_day" else "7", valid_from=day, reason="Test"))
        await session.flush()
        before = [await options.late_value(session, k, day - dt.timedelta(days=1)) for k in FEES]
        after = {k: await options.late_value(session, k, day) for k in FEES}
        await session.rollback()
        return got, before, after
    day = clock.today
    got, before, after = await _db(work)
    assert got == before == [D(v) for v in FEES.values()] and set(options.LEGAL) == set(FEES)
    assert after == {k: D(0) if k == "late_fee_day" else D(7) for k in FEES}      # also a saved 0


FEES = {"late_interest": "18", "late_fee_day": "50", "late_fee_nil_day": "20", "late_fee_cap": "10000", "late_fee_cap_nil": "500", "late_fee_cap_small": "2000", "late_fee_cap_medium": "5000"}


async def test_the_turnover_group_is_never_guessed_and_counts_only_for_its_own_year(client, h, clock):  # noqa: F811
    p, y = clock.period(0), turnover_year(clock.period(0))
    await sold(client, h, "100000")
    clock.go(3, 10)                                                               # about 50 days late: 2,550 or so
    await file(client, h, p, reason=WHY)
    days = (clock.today - clock.month(1).replace(day=20)).days
    r3 = await three(client, h, p)
    assert fee(r3) == (False, "", 10000, 50 * days) and not r3["late_fee_known"]   # no more than the law's highest fee of all
    # A highest fee saved before the groups existed still limits the fee, and never passes for the answer.
    await set_option(client, h, "late_fee_cap", "2500", clock.today)
    r3 = await three(client, h, p)
    assert fee(r3) == (False, "", 2500, 2500) and r3["late_fee_work"]["missing"] == [f"the turnover group of 20{y[:2]}-{y[2:]}"] and "late" in open_points(r3)
    older = f"{int(y[:2]) - 1:02d}{y[:2]}"
    await set_option(client, h, "turnover_band", f"{older}@small", clock.today)
    assert (await three(client, h, p))["late_fee_work"]["band"] == ""                             # another year
    clock.go(3, 11)
    await set_option(client, h, "turnover_band", f"{y}@small", clock.today)
    r3 = await three(client, h, p)                                                # the law's highest fee of that group
    assert fee(r3) == (False, "small", 2000, 2000) and "late" not in open_points(r3) and table(r3, "5.1f") == ("0.00", "1000.00", "1000.00")
    assert (await three(client, h, p, filed_on="%s" % clock.month(3).replace(day=10)))["late_fee_work"]["band"] == ""     # entered a day later
    # Every value keeps its dates; a later group of another year hides nothing.
    clock.go(3, 12)
    await set_option(client, h, "turnover_band", f"{older}@large", clock.today)
    assert fee(await three(client, h, p))[1] == "small"
    kept = [x for x in (await client.get(f"{API}/options", headers=h)).json() if x["option_key"] == "turnover_band"]
    assert [(x["value"], x["valid_to"] is None) for x in kept] == [(f"{older}@large", True), (f"{y}@small", False), (f"{older}@small", False)]
    # Recorded: later settings change nothing in the copy.
    await file(client, h, p, "GSTR3B")
    done = await three(client, h, p)
    clock.go(3, 13)
    await set_option(client, h, "late_fee_cap_small", "1", clock.today)
    await set_option(client, h, "turnover_band", f"{y}@large", clock.today)
    assert await three(client, h, p) == done and fee(done) == (False, "small", 2000, 2000)
    # Never a year that has not ended, or an unknown group.
    running = f"{y[2:]}{int(y[2:]) + 1:02d}"
    for value in (f"{running}@small", f"{y}@tiny", f"{y[:2]}{y[:2]}@small", "small", "off"):
        await set_option(client, h, "turnover_band", value, clock.month(3).replace(day=20), status=422)
    sheets = {t["name"]: t for t in (await client.get(f"{API}/months/{p}/pack", headers=h)).json()["sheets"]}
    assert D(sheets["Late fee"]["rows"][-1][1]) == 2000


async def test_a_return_that_credit_pays_in_full_is_not_a_nil_return(client, h, clock):  # noqa: F811
    await claimed(client, h, clock, "NIL-1", "100000")                            # 18,000 of credit in month 0
    await sold(client, h, "100000")                                               # 3,000 of GST
    clock.go(3, 10)
    p = clock.period(0)
    await file(client, h, p, reason=WHY)
    for k, v in {**FEES, "turnover_band": f"{turnover_year(p)}@small"}.items():
        await set_option(client, h, k, v, clock.today)
    r3 = await three(client, h, p)
    assert heads(r3["cash"]) == ("0.00",) * 3 and D(r3["late_fee_work"]["tax"]) == 3000 and fee(r3) == (False, "small", 2000, 2000)
    await file(client, h, p, "GSTR3B")
    await file(client, h, clock.period(1), reason=WHY)
    r3 = await three(client, h, clock.period(1))                                  # no sale at all: nil, although credit is left
    days = (clock.today - clock.month(2).replace(day=20)).days
    assert r3["days_late"] == days and D(r3["late_fee_work"]["tax"]) == 0 and fee(r3) == (True, "", 500, min(20 * days, 500))


# ------------------------------------------------------------------ balances and payments
async def test_balances_keep_every_version(client, h, clock):  # noqa: F811
    p = clock.period(0)
    await balance(client, h, p, "credit", status=422, cgst="-1")
    await balance(client, h, p, "reverse_charge", cgst="-1")
    await balance(client, h, p, "credit", kind="closing", status=409)             # the month still runs
    await balance(client, h, p, "credit", cgst="10")
    await balance(client, h, p, "credit", status=409, cgst="20")                  # somebody else was faster
    await balance(client, h, p, "credit", version=1, status=422, cgst="20")       # why?
    r3 = await balance(client, h, p, "credit", version=1, cgst="20", reason=WHY)
    x = next(x for x in r3["ledgers"] if x["ledger"] == "credit")["typed_opening"]
    assert (x["version"], x["cgst"], x["reason"]) == (2, "20.00", WHY)
    await balance(client, h, "2001-01", "credit", status=404)


async def test_a_payment_is_in_the_day_book_once_and_never_an_expense(client, h, clock):  # noqa: F811
    p, day = clock.period(0), str(clock.today)
    days = {"date_from": day, "date_to": day}

    async def book() -> list[dict]:
        r = await client.get("/api/reports/day-book", headers=h, params={**days, "page_size": 100})
        assert r.status_code == 200, r.text
        return [x for x in r.json()["rows"] if x["source"] == "gst"]
    k = key(h)
    body = dict(cgst="100", sgst="100", interest="7", late_fee="3", reference="CPIN-1")
    first = await pay(client, h, p, day, headers=k, **body)
    assert (await pay(client, h, p, day, headers=k, **body)) == first and len(first) == 1        # sent twice
    r = await pay(client, h, p, day, 409, headers=k, **{**body, "cgst": "101"})
    assert "already used" in r["message"]
    await pay(client, h, p, day, 409, **body)                                     # the same challan again
    await pay(client, h, p, day, 422, reference="CPIN-2")
    await pay(client, h, p, clock.month(1), 422, cgst="1")
    (row,) = await book()
    assert (row["money_out"], row["money_in"], row["doc_no"]) == ("210.00", "0.00", "CPIN-1")
    assert row["party"] == f"Government, GST for {p[5:]}-{p[:4]}"
    pl = (await client.get("/api/reports/profit-loss", headers=h, params=days)).json()
    assert (pl["expenses"], pl["gst_interest"], pl["net_profit"]) == ("0.00", "0.00", "0.00")
    # Using the balance is part of the return and no second payment.
    r3 = await three(client, h, p)
    assert heads(r3["paid"]) == ("0.00", "100.00", "100.00") and (r3["paid_interest"], r3["paid_late_fee"]) == ("7.00", "3.00")
    clock.go(1, 20)
    await file_month(client, h, clock, 0)
    assert len(await book()) == 1
    r = await client.post(f"{API}/payments/{first[0]['id']}/cancel", headers=h, json={"reason": "Entered for the wrong shop"})
    assert r.status_code == 200 and await book() == []
    r = await client.post(f"{API}/payments/{first[0]['id']}/cancel", headers=h, json={"reason": "Entered for the wrong shop"})
    assert r.status_code == 409


async def test_one_payment_sent_twice_at_the_same_moment(client, h, clock):  # noqa: F811
    p, k = clock.period(0), key(h)
    body = {"period": p, "paid_on": str(clock.today), "mode": "Bank Transfer", "reference": "CPIN-9", "cgst": "50"}
    got = await asyncio.gather(*(client.post(f"{API}/payments", headers=x, json=body) for x in (k, k, key(h))))
    assert sorted(r.status_code for r in got)[0] == 201 and {r.status_code for r in got} <= {201, 409}, [r.text for r in got]
    rows = (await client.get(f"{API}/payments", headers=h, params={"period": p})).json()
    assert len(rows) == 1


async def test_a_balance_entered_while_the_return_is_recorded(client, h, clock):  # noqa: F811
    """Either the return knows the balance, or the balance is refused."""
    p = clock.period(0)
    clock.go(1, 20)
    await file(client, h, p, reason=WHY)
    body = {"form": "GSTR3B", "arn": "AA360000000088", "filed_on": str(clock.today), "portal": ZERO, "reason": WHY,
            "version": (await month(client, h, p))["version"], "tables": tables_of(await three(client, h, p))}
    b, f = await asyncio.gather(
        client.post(f"{API}/months/{p}/balances", headers=h, json={"ledger": "credit", "kind": "opening", "version": 0, "cgst": "70"}),
        client.post(f"{API}/months/{p}/filings", headers=h, json=body))
    assert f.status_code == 201 and b.status_code in (201, 409), (b.text, f.text)
    left = next(x for x in (await three(client, h, p))["ledgers"] if x["ledger"] == "credit")
    assert left["opening"]["cgst"] == ("70.00" if b.status_code == 201 else "0.00")


# ------------------------------------------------------------------ who may, the cards and the pack
async def test_the_accountant_reads_the_return_and_changes_nothing(client, h, clock):  # noqa: F811
    p, who = clock.period(0), await accountant(client, h)
    for url in (f"months/{p}/gstr3b", "payments", "dashboard"):
        assert (await client.get(f"{API}/{url}", headers=who)).status_code == 200, url
    await balance(client, who, p, "credit", status=403)
    await pay(client, who, p, clock.today, 403, cgst="1")
    assert (await client.post(f"{API}/payments/1/cancel", headers=who, json={"reason": "Not allowed"})).status_code == 403
    pack = (await client.get(f"{API}/months/{p}/pack", headers=who)).json()
    assert all(c[0] != "GST in cost" for x in pack["sheets"] for c in x["columns"])
    mine = (await client.get(f"{API}/months/{p}/pack", headers=h)).json()
    assert any(c[0] == "GST in cost" for x in mine["sheets"] for c in x["columns"])


async def cards(client, h, **params) -> dict[str, tuple[int, str | None]]:  # noqa: F811
    r = await client.get(f"{API}/dashboard", headers=h, params=params)
    assert r.status_code == 200, r.text
    return {x["key"]: (x["count"], x["amount"]) for x in r.json()["cards"]}


async def test_the_cards_are_the_lists_behind_them(client, h, clock):  # noqa: F811
    p0, a, b = clock.period(0), supplier(), supplier("27")
    one = await expense(client, h, clock, gst_bill(a, "DA-1", clock.today, "10000", supplier_name="Card One"))
    await expense(client, h, clock, gst_bill(b, "DA-2", clock.today, "1000", supplier_name="Card Two"))
    await expense(client, h, clock, gst_bill(a, "DA-3", clock.today, "100", claim="no", reason="Bought as gifts", supplier_name="Card One"))
    mine = {"supplier": a, "period": p0}
    c = await cards(client, h, **mine)
    assert (c["pending"], c["unmatched"], c["blocked"], c["claimed"]) == ((1, "1800.00"), (1, "1800.00"), (1, "18.00"), (0, "0.00"))
    await same_as_the_lists(client, h, p0, a, c)
    assert "net" not in c                                                         # a supplier says nothing about the shop's return
    assert (await cards(client, h, supplier=b, state="27", source="bill"))["pending"] == (1, "180.00")
    assert (await cards(client, h, supplier=b, state="36"))["pending"][0] == 0
    await upload(client, h, p0, content(p0, [line(a, "DA-1", clock.today, "10000", "1800")]))
    c = await cards(client, h, **mine)
    assert (c["ready"], c["unmatched"]) == ((1, "1800.00"), (0, "0.00"))
    await same_as_the_lists(client, h, p0, a, c)
    await confirm(client, h, await credit_of(client, h, one))
    assert (await cards(client, h, **mine))["eligible"] == (1, "1800.00")
    await sold(client, h, "100000")
    c = await cards(client, h, period=p0)
    assert (c["output"], c["net"], c["not_filed"]) == ((1, "3000.00"), (1, "1200.00"), (0, None)) and c["points"][0] > 0
    await file_month_as_shown(client, h, clock)
    c = await cards(client, h, **mine)
    assert (c["claimed"], c["eligible"]) == ((1, "1800.00"), (0, "0.00"))
    await same_as_the_lists(client, h, p0, a, c)
    fy = f"{(clock.first.year - (clock.first.month < 4)) % 100:02d}{(clock.first.year + 1 - (clock.first.month < 4)) % 100:02d}"
    assert (await cards(client, h, fy=fy))["output"] == (2, "3000.00")
    assert (await client.get(f"{API}/dashboard", headers=h, params={"fy": "27"})).status_code == 422


async def same_as_the_lists(client, h, period, gstin, c) -> None:  # noqa: F811
    """Every card of the register opens a list with exactly its records and amount."""
    for name, field, params in (("pending", "pending", {"state": "pending"}), ("unmatched", "pending", {"state": "pending", "result": "none"}),
                                ("ready", "ready", {"state": "ready"}), ("eligible", "eligible", {"state": "eligible"}),
                                ("claimed", "claimed", {"claimed_in": period}), ("reversed", "temporary", {"state": "temporary"}),
                                ("blocked", "blocked", {"state": "lost"})):
        r = await client.get(f"{API}/input-credit", headers=h, params={"supplier": gstin, "place": gstin[:2], **params})
        assert r.status_code == 200 and (r.json()["total"], D(r.json()["totals"][field])) == (c[name][0], D(c[name][1])), (name, r.text[:300])


async def file_month_as_shown(client, h, clock) -> None:  # noqa: F811
    clock.go(1, 20)
    await file(client, h, clock.period(0), reason=WHY)
    await file(client, h, clock.period(0), "GSTR3B")
    assert figures(100000)["taxable"] == (await three(client, h, clock.period(0)))["filed"]["outward"]["taxable"]


# ------------------------------------------------------------------ the interest of a missed sale (accountant, 2026-12-27)
async def missed(client, h, clock, price, sold=20) -> dict:  # noqa: F811
    """A sale of month 0, entered today."""
    body = {**bill(await customer(client, h, **ADDRESS), await pieces(client, h, price)), "reason": "Written on paper, not entered",
            "supply_date": str(clock.month(0).replace(day=sold))}
    r = await client.post("/api/sales/missed", headers={**h, "Idempotency-Key": uuid.uuid4().hex}, json=body)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.parametrize("tax,paid,days,want", [
    (("150", "150", "0"), "2027-06-18", 29, "4.29"), (("150", "150", "0"), "2027-05-20", 0, "0.00"),
    (("150", "150", "0"), "2027-05-21", 1, "0.15"), (("0", "0", "300"), "2027-06-18", 29, "4.29"), (("150", "150", "0"), "2027-05-05", 0, "0.00")])
async def test_the_interest_of_a_missed_sale_counts_from_the_day_after_the_due_date(tax, paid, days, want):
    """The approved example: ₹300 GST of an April sale was due on 20 May and is paid on 18 June."""
    due, n, got = gstr3b.missed_interest(Tax(*map(D, tax)), "2027-04", dt.date.fromisoformat(paid), D("18"))
    assert (str(due), n, got.total) == ("2027-05-20", days, D(want)) and min(got) >= 0


async def test_a_missed_sale_carries_its_interest_into_the_return_once(client, h, clock):  # noqa: F811
    """On the whole GST although credit pays it; shown line by line; not charged again when the return itself is late; and a
    recorded return keeps its figures."""
    await claimed(client, h, clock, "MS-1", "100000")                             # 9,000 + 9,000 of credit in month 0
    await file_month(client, h, clock, 0)
    p0, p1 = clock.period(0), clock.period(1)
    s = await missed(client, h, clock, "100000")                                  # GST 1,500 + 1,500
    due, pays = clock.month(1).replace(day=20), clock.month(2).replace(day=18)
    days = (pays - due).days
    clock.go(2, 18)
    r3 = await three(client, h, p1, filed_on=str(pays))
    want = (D(3000 * 18 * days) / 36500).quantize(D("0.01"))
    (x,) = r3["missed_sales"]
    assert (x["sale_id"], x["doc_no"], x["period"], x["due_on"], x["paid_on"], x["days"], D(x["rate"]), heads(x["tax"])) == (
        s["id"], s["bill_no"], p0, str(due), str(pays), days, 18, ("0.00", "1500.00", "1500.00"))
    assert sum(map(D, heads(x["interest"]))) == want == sum(map(D, heads(r3["interest_missed"]))) and want > 0
    assert sum(map(D, table(r3, "5.1i"))) == want == D(r3["total_cash"]) and heads(r3["cash"]) == ("0.00",) * 3
    assert "5.1" in codes(await month(client, h, p1))["missed_sale"]["text"]
    sheets = {t["name"]: t for t in (await client.get(f"{API}/months/{p1}/pack", headers=h)).json()["sheets"]}
    assert sheets["Missed sales interest"]["rows"][0][0] == s["bill_no"]
    # Recorded: a later rate changes nothing in the copy.
    await file_month(client, h, clock, 1)
    done = await three(client, h, p1)
    await set_option(client, h, "late_interest", "24", clock.today)
    assert await three(client, h, p1) == done and done["missed_sales"][0]["doc_no"] == s["bill_no"]
    assert (await three(client, h, clock.period(2)))["missed_sales"] == []


async def test_a_late_return_with_a_missed_sale_charges_no_day_twice(client, h, clock):  # noqa: F811
    await file_month(client, h, clock, 0)
    p = clock.period(1)
    await sold(client, h, "100000")                                               # this month's own sale: 3,000
    await missed(client, h, clock, "50000")                                       # 1,500
    clock.go(2, 25)                                                               # five days late
    await set_option(client, h, "late_interest", "18", clock.today)
    r3 = await three(client, h, p)
    n = (clock.today - clock.month(1).replace(day=20)).days
    assert r3["days_late"] == 5 and heads(r3["interest_late"]) == ("0.00", "3.70", "3.70")       # 1,500 x 18% x 5 / 365, own sales only
    assert sum(map(D, heads(r3["interest_missed"]))) == (D(1500 * 18 * n) / 36500).quantize(D("0.01"))


async def test_the_interest_of_a_missed_sale_ends_when_the_tax_is_paid_not_when_the_return_is_filed(client, h, clock):  # noqa: F811
    """The day of payment is entered by itself. Between it and the filing neither kind of interest is charged on that tax."""
    await file_month(client, h, clock, 0)
    p, due0 = clock.period(1), clock.month(1).replace(day=20)
    await sold(client, h, "100000")
    await missed(client, h, clock, "50000")                                       # 1,500
    clock.go(2, 25)
    await set_option(client, h, "late_interest", "18", clock.today)
    await file(client, h, p, reason=WHY)
    filed, paid = clock.today, clock.month(2).replace(day=10)
    late = await three(client, h, p, filed_on=str(filed))
    r3 = await three(client, h, p, filed_on=str(filed), tax_paid_on=str(paid))
    (x,) = r3["missed_sales"]
    assert (x["paid_on"], x["days"], late["missed_sales"][0]["paid_on"], late["tax_paid_on"]) == (str(paid), (paid - due0).days, str(filed), None)
    assert sum(map(D, heads(x["interest"]))) == (D(1500 * 18 * x["days"]) / 36500).quantize(D("0.01"))
    assert (r3["days_late"], r3["interest_late"], r3["late_fee"]) == (5, late["interest_late"], late["late_fee"])      # still from the filing day
    for bad in (filed + dt.timedelta(days=1), clock.month(0).replace(day=28)):
        r = await client.get(f"{API}/months/{p}/gstr3b", headers=h, params={"filed_on": str(filed), "tax_paid_on": str(bad)})
        assert r.status_code == 422 and "tax_paid_on" in r.json()["details"]["field_errors"]
    refused = await file(client, h, p, "GSTR3B", tax_paid_on=None, status=422)
    assert "tax_paid_on" in refused["details"]["field_errors"]
    await file(client, h, p, "GSTR3B", tables=tables_of(r3), tax_paid_on=str(paid))
    done = await three(client, h, p)
    assert (done["filed_on"], done["tax_paid_on"], done["missed_sales"]) == (str(filed), str(paid), r3["missed_sales"])
    assert done["interest_missed"] == r3["interest_missed"] and await three(client, h, p, tax_paid_on=str(filed)) == done


async def test_a_cancelled_missed_sale_or_a_later_correction_of_it_owes_nothing(client, h, clock):  # noqa: F811
    from tests.test_gst_returns import SENT
    from tests.test_gst_sale_controls import correct
    from tests.test_sales import cancel
    clock.go(1, 6)
    gone, stays = await missed(client, h, clock, "1000"), await missed(client, h, clock, "2000")
    assert (await cancel(client, h, gone["id"], items_returned=True)).status_code == 200
    r3 = await three(client, h, clock.period(1))
    assert [x["sale_id"] for x in r3["missed_sales"]] == [stays["id"]]
    # In a later month its tax type is corrected: a new invoice, but no second missed sale.
    clock.go(2, 6)
    r = await correct(client, h, stays, supply="inter", **SENT)
    assert r.status_code == 200, r.text
    assert (await three(client, h, clock.period(2)))["missed_sales"] == []
    assert [x["sale_id"] for x in (await three(client, h, clock.period(1)))["missed_sales"]] == [stays["id"]]
