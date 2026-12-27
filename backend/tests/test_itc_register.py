"""The input credit register (GST Phase 2, section 3): where credit comes from, confirming and claiming it, several reasons
at once, credit never claimable, and what a change of our record does before and after the claim."""
import asyncio
import datetime as dt
import random

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from app.modules.itc import engine
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import ItcDocument, ItcEntry
from tests.gst_credit import CREDIT, G2B, D, act, confirm, content, credit_of, expense, gst_bill, line, states, supplier, upload
from tests.gst_register import SAME_STATE, documents, filing_clock, option  # noqa: F401
from tests.test_expenses import body as expense_body
from tests.test_expenses import add, category
from tests.test_gst_dealer_purchases import dated, silver_code
from tests.test_gst_dealer_silver import dealer_of
from tests.test_gst_returns import figures, file, tables_of
from tests.test_non_tag_piece_rate import _piece_body
from tests.test_product_orders import get, order, tag_body
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, _resubmit, cgst_sgst
from tests.test_sales import _db


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


@pytest_asyncio.fixture
async def clock(filing_clock):  # noqa: F811
    return filing_clock


ZERO = {"taxable": "0", "cgst": "0", "sgst": "0", "igst": "0"}


async def file_month(client, h, clock, n):
    """Record GSTR-1 and GSTR-3B of month ``n`` in the month after it."""
    clock.go(n + 1, 20)
    p = clock.period(n)
    await file(client, h, p, reason="Filed by the accountant")
    return await file(client, h, p, "GSTR3B", portal=ZERO)


async def claimed(client, h, clock, no, taxable="1000", **kw):
    """An expense of month 0 found in GSTR-2B and confirmed for that month."""
    a = supplier()
    e = await expense(client, h, clock, gst_bill(a, no, clock.today, taxable, **kw))
    p = clock.period(0)
    await upload(client, h, p, content(p, [line(a, no, clock.today, taxable, D(taxable) * 18 / 100)], mark=no))
    return e, await confirm(client, h, await credit_of(client, h, e))


async def invariant(document_id) -> engine.Balance:
    """The parts of every state add up to what was recorded, and no state is below zero."""
    async def read(s):
        d = await s.get(ItcDocument, document_id)
        return Tax.of(d), engine.balance((await engine.entries_of(s, [document_id]))[document_id])
    tax, b = await _db(read)
    assert b.recorded == tax and all(NONE.within(v) for v in (*b.now.values(), *b.posted.values()))
    assert b.now["claimed"].within(b.allowed)
    return b


# ------------------------------------------------------------------ where it comes from
async def test_a_purchase_enters_with_its_gst_and_follows_every_change(client, h, clock):
    c = await _ctx(client, h)
    did = await dealer_of(client, h)
    p = await _post(client, h, (await _create(client, h, dated(c, clock.today, dealer_id=did, invoice_no="PI-7", **cgst_sgst(c))))["id"])
    url = f"{CREDIT}/of/purchase/{p['id']}"
    d = (await client.get(url, headers=h)).json()
    assert (d["row"]["ref"], d["row"]["doc_no"], d["row"]["taxable"], d["row"]["tax"], d["row"]["state"]) == (
        p["receipt_no"], "PI-7", p["tax_base"], f"{D(p['cgst']) + D(p['sgst']):.2f}", "waiting")
    assert "invoice date" in d["row"]["waiting_for"]
    # An amendment follows, invoice details included; the number typed later is found in the GSTR-2B already uploaded.
    period = clock.period(0)
    await upload(client, h, period, content(period, [line(SAME_STATE, "PI/8", clock.today, p["tax_base"], d["row"]["tax"])]))
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={
        **_resubmit(p, invoice_no="PI-8"), "supplier_invoice_date": str(clock.today), "reason": "Invoice number corrected"})
    assert r.status_code == 200, r.text
    d = (await client.get(url, headers=h)).json()
    assert (d["row"]["doc_no"], d["row"]["match_result"], d["row"]["last_day_180"]) == (
        "PI-8", "exact", str(clock.today + dt.timedelta(days=180)))
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Goods sent back at once"})
    assert r.status_code == 200, r.text
    assert (await client.get(url, headers=h)).json() is None
    assert states(await detail(client, h, d["row"]["id"])) == {}


async def test_a_purchase_lowered_after_its_claim_is_listed_until_decided(client, h, clock):
    c, p = await _ctx(client, h), clock.period(0)
    a = supplier()
    did = await dealer_of(client, h, gstin=a)
    b = dated(c, clock.today, dealer_id=did, invoice_no="AC-1", supplier_invoice_date=str(clock.today), **cgst_sgst(c))
    x = await _post(client, h, (await _create(client, h, b))["id"])
    url = f"{CREDIT}/of/purchase/{x['id']}"
    d = (await client.get(url, headers=h)).json()
    await upload(client, h, p, content(p, [line(a, "AC-1", clock.today, x["tax_base"], d["row"]["tax"])]))
    await confirm(client, h, (await client.get(url, headers=h)).json())
    await file_month(client, h, clock, 0)
    x = (await client.get(f"/api/purchases/{x['id']}", headers=h)).json()
    x["items"][0]["mc_value"] = "25"
    r = await client.put(f"/api/purchases/{x['id']}/amend", headers=h, json={**_resubmit(x), "reason": "Making charge corrected"})
    assert r.status_code == 200, r.text                                          # the purchase itself is not blocked
    d2 = (await client.get(url, headers=h)).json()
    assert (d2["row"]["state"], D(d2["row"]["claimed"]), d2["row"]["match_result"]) == ("decide", D(d["row"]["tax"]), "exact")
    extra = D(d["row"]["tax"]) - D(d2["row"]["tax"])
    assert extra > 0
    half = {"cgst": str(extra / 2), "sgst": str(extra / 2)}
    d2 = await act(client, h, d2, "block", cause="mistake", reason="The purchase was lowered", amount=half)
    assert d2["row"]["state"] == "done" and states(d2)["permanently_reversed"] == f"{extra:.2f}"
    r = await client.post(f"/api/purchases/{x['id']}/cancel", headers=h, json={"reason": "Goods sent back at once"})
    assert r.status_code == 200, r.text
    d2 = await detail(client, h, d["row"]["id"])
    assert (d2["row"]["status"], d2["row"]["state"]) == ("cancelled", "decide")


async def detail(client, h, i) -> dict:
    r = await client.get(f"{CREDIT}/{i}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_nothing_is_made_up_for_earlier_or_gst_free_records(client, h, clock):
    c = await _ctx(client, h)
    did = await dealer_of(client, h)
    before = clock.first - dt.timedelta(days=1)
    old = await _post(client, h, (await _create(client, h, dated(c, before, dealer_id=did, **cgst_sgst(c))))["id"])
    plain = await _post(client, h, (await _create(client, h, dated(c, clock.today, dealer_id=did)))["id"])
    for p in (old, plain):
        assert (await client.get(f"{CREDIT}/of/purchase/{p['id']}", headers=h)).json() is None
    cid = await category(client, h)
    r = await add(client, h, expense_body(cid, amount="1180", expense_date=str(before), gst_bill=gst_bill(supplier(), "E-1", before)))
    assert r.status_code == 422 and "register starts" in r.json()["message"], r.text
    r = await add(client, h, expense_body(cid, expense_date=str(before)))
    assert r.status_code == 201 and r.json()["gst_bill"] is None, r.text


async def test_silver_received_from_a_dealer(client, h, clock):
    from tests.test_dealer_transactions import _save, opening
    from tests.test_gst_dealer_silver import URL, amend, cancel, grams, invoice
    await option("metal_two_supply", "on", clock.first)
    did = await dealer_of(client, h, debit_value="100000")
    kw = dict(direction="receive", rate=190, **grams(500))
    t = await _save(client, h, did, [opening(value_by_metal=95000)], supplier_gst=invoice(95000, 2850), **kw)
    url, p = f"{CREDIT}/of/silver/{t['id']}", clock.period(0)
    d = (await client.get(url, headers=h)).json()
    assert (d["row"]["source"], d["row"]["ref"], d["row"]["taxable"], d["row"]["tax"]) == ("silver", t["txn_no"], "95000.00", "2850.00")
    assert "invoice number" in d["row"]["waiting_for"]
    await upload(client, h, p, content(p, [line(SAME_STATE, "SR/12", clock.today, "95000", "2850")], mark="silver"))
    r = await client.post(f"{URL}/{t['id']}/supplier-invoice", headers=h, json={"invoice_no": "SR-12", "invoice_date": str(clock.today)})
    assert r.status_code == 200, r.text
    d = (await client.get(url, headers=h)).json()
    assert (d["row"]["match_result"], d["row"]["state"]) == ("exact", "ready")
    t = (await client.get(f"{URL}/{t['id']}", headers=h)).json()
    t = await amend(client, h, t, [opening(value_by_metal=91200)], conversion_rate="190",
                    supplier_gst=invoice(91200, 2736, "SR-12", invoice_date=str(clock.today)), **grams(480))
    d = (await client.get(url, headers=h)).json()
    assert (states(d), d["row"]["match_result"]) == ({"pending": "2736.00"}, "difference")
    await cancel(client, h, t)
    assert (await client.get(url, headers=h)).json() is None


# ------------------------------------------------------------------ confirming and claiming
async def test_eligible_becomes_claimed_only_with_the_filed_return(client, h, clock):
    e, d = await claimed(client, h, clock, "F-1")
    assert (d["row"]["eligible"], d["row"]["claimed"], states(d)) == ("180.00", "0.00", {"claimed": "180.00"})
    month = (await client.get(f"/api/gst/months/{clock.period(0)}/input-credit", headers=h)).json()
    assert (month["planned"], month["claimed"]["total"]) == (True, "180.00")
    # Taken back while the return is not recorded.
    d = await act(client, h, d, "take-back", reason="Asked the accountant")
    assert states(d) == {"pending": "180.00"}
    await act(client, h, d, "take-back", 409, reason="Asked the accountant")
    d = await confirm(client, h, d)
    assert (await confirm(client, h, d, 409))["message"].startswith("There is no GST left")
    await file_month(client, h, clock, 0)
    d = await credit_of(client, h, e)
    assert (D(d["row"]["eligible"]), D(d["row"]["claimed"]), d["filed"]["claimed"]["total"]) == (0, 180, "180.00")
    assert D(d["can_confirm"]["total"]) == 0
    r = await act(client, h, d, "take-back", 409, reason="Asked the accountant")
    assert "corrected by a reversal" in r["message"]
    # The filed month takes nothing more, and the expense's GST is locked.
    r = await act(client, h, d, "block", 409, cause="personal", reason="Used at home", period=clock.period(0))
    assert "already recorded" in r["message"]
    for call in (client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"version": 1, "reason": "Entered twice"}),
                 client.put(f"/api/expenses/{e['id']}", headers=h, json=_edit(e, amount="1180.00", gst_bill=None))):
        r = await call
        assert r.status_code == 409 and "already claimed" in r.json()["message"], r.text
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=_edit(e, paid_to="Another name"))
    assert r.status_code == 200 and "already claimed" in r.json()["gst_bill"]["locked"], r.text


def _edit(e, **kw) -> dict:
    out = {k: e[k] for k in ("expense_date", "amount", "paid_to", "description", "bill_no", "version")}
    return {**out, "category_id": e["category"]["id"], "subcategory_id": e["subcategory"]["id"],
            "payments": [{"mode": "Cash", "amount": e["amount"]}], "reason": "Correction of the entry", **kw}


async def test_never_more_is_confirmed_than_the_supplier_reported(client, h, clock):
    """Ours 180, the GSTR-2B 170: after 170 is confirmed the other 10 waits, whatever is asked."""
    g = supplier()
    e = await expense(client, h, clock, gst_bill(g, "LESS-1", clock.today))
    await upload(client, h, clock.period(0), content(clock.period(0), [line(g, "LESS-1", clock.today, tax="170")]))
    d = await credit_of(client, h, e)
    assert d["can_confirm"]["total"] == "170.00" and d["needs_reason"]
    await confirm(client, h, d, 422)
    d = await confirm(client, h, d, reason="The supplier charged less")
    assert (states(d), d["can_confirm"]["total"], d["row"]["state"]) == ({"pending": "10.00", "claimed": "170.00"}, "0.00", "waiting")
    await confirm(client, h, d, 409, reason="And the rest too")
    await invariant(d["row"]["id"])


async def test_an_expense_changed_before_the_claim_takes_its_confirmation_back(client, h, clock):
    e, d = await claimed(client, h, clock, "CH-1")
    g = gst_bill(e["gst_bill"]["supplier_gstin"], "CH-1", clock.today, "2000")
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=_edit(e, amount="2360.00", gst_bill=g,
                                                                           payments=[{"mode": "Cash", "amount": "2360.00"}]))
    assert r.status_code == 200, r.text
    d = await credit_of(client, h, e)
    assert states(d) == {"pending": "360.00"} and (d["row"]["match_result"], d["can_confirm"]["total"]) == ("difference", "180.00")
    await invariant(d["row"]["id"])
    # Another amount without the bill's own figures is refused; so is the same invoice on a second expense.
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=_edit(r.json(), amount="500.00",
                                                                           payments=[{"mode": "Cash", "amount": "500.00"}]))
    assert r.status_code == 422 and "GST bill" in r.json()["message"], r.text
    r = await add(client, h, expense_body(await category(client, h), amount="1180.00", expense_date=str(clock.today),
                                          gst_bill={**g, "invoice_no": "ch 1", "taxable": "1000", "cgst": "90", "sgst": "90"}))
    assert r.status_code == 422 and e["expense_no"] in r.json()["message"], r.text
    r = await client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"version": 2, "reason": "Entered twice"})
    assert r.status_code == 200 and r.json()["gst_bill"] is None, r.text


@pytest.mark.parametrize(("change", "field"), [
    ({"cgst": "80"}, "sgst"), ({"igst": "180", "cgst": "0", "sgst": "0"}, "igst"), ({"rate": "12"}, "rate"),
    ({"invoice_no": ""}, "invoice_no"), ({"invoice_date": None}, "invoice_date"), ({"round_off": "0.50"}, "taxable"),
    ({"claim": "no"}, "reason"), ({"claim": "part", "reason": "Half private"}, "claim_cgst"), ({"cgst": "0", "sgst": "0"}, "cgst"),
    ({"reverse_charge_case": "rcm_rent"}, "reverse_charge_case")])
async def test_a_wrong_gst_bill_is_refused_with_its_field(client, h, clock, change, field):
    r = await add(client, h, expense_body(await category(client, h), amount="1180.00", expense_date=str(clock.today),
                                          gst_bill={**gst_bill(supplier(), "W-1", clock.today), **change}))
    assert r.status_code == 422 and f"gst_bill.{field}" in r.json()["details"]["field_errors"], r.text
    r = await add(client, h, expense_body(await category(client, h), amount="1180.00", expense_date=str(clock.today),
                                          gst_bill={**gst_bill(supplier(), "W-1", clock.today), "supplier_gstin": "36ABCDE1234F1Z9"}))
    assert r.status_code == 422, r.text


async def test_a_bill_marked_partly_claimable_and_one_without_a_gstin(client, h, clock):
    a, p = supplier(), clock.period(0)
    e = await expense(client, h, clock, gst_bill(a, "PT-1", clock.today, claim="part", claim_cgst="45", claim_sgst="45",
                                                 reason="Half for the owner's house"))
    await upload(client, h, p, content(p, [line(a, "PT-1", clock.today)]))
    d = await credit_of(client, h, e)
    assert states(d) == {"pending": "90.00", "blocked": "90.00"} and d["can_confirm"]["total"] == "90.00"
    # Marked fully claimable later, before the claim.
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=_edit(e, gst_bill=gst_bill(a, "PT-1", clock.today)))
    assert r.status_code == 200, r.text
    assert states(await credit_of(client, h, e)) == {"pending": "180.00"}
    e = await expense(client, h, clock, gst_bill("", "NG-1", clock.today))
    d = await credit_of(client, h, e)
    assert (d["row"]["state"], "GSTIN" in d["row"]["waiting_for"]) == ("waiting", True)


# ------------------------------------------------------------------ several reasons on one credit
async def test_two_reasons_are_one_reversal_and_both_must_end(client, h, clock):
    e, d = await claimed(client, h, clock, "R-1")
    await file_month(client, h, clock, 0)
    d = await act(client, h, d, "reverse", cause="supplier_not_filed", reason="Not on the portal")
    assert states(d) == {"temporarily_reversed": "180.00"}
    refused = await act(client, h, d, "reverse", 409, cause="supplier_not_filed", reason="Not on the portal")
    assert "already recorded" in refused["message"]
    d = await act(client, h, d, "reverse", cause="not_received", reason="Goods still on the way", amount={"cgst": "50", "sgst": "50"})
    assert states(d) == {"temporarily_reversed": "180.00"}                        # not reversed twice
    assert [(x["cause"], x["amount"]["total"]) for x in d["open_reasons"]] == [("supplier_not_filed", "180.00"), ("not_received", "100.00")]
    await file_month(client, h, clock, 1)
    first, second = d["open_reasons"]
    d = await act(client, h, d, "end-reason", entry_id=first["entry_id"], reason="Supplier has filed")
    assert states(d) == {"claimed": "80.00", "temporarily_reversed": "100.00"}      # only what the other reason leaves free
    assert (await act(client, h, d, "end-reason", 404, entry_id=first["entry_id"], reason="Supplier has filed"))["message"]
    d = await act(client, h, d, "end-reason", entry_id=second["entry_id"], reason="Goods arrived")
    assert states(d) == {"claimed": "180.00"} and d["open_reasons"] == []
    # Claimed again, it can be reversed again: the whole history stays.
    await file_month(client, h, clock, 2)
    d = await act(client, h, d, "reverse", cause="mistake", reason="Claimed for the wrong shop")
    assert states(d) == {"temporarily_reversed": "180.00"}
    moves = [(x["from_state"], x["to_state"], x["amount"]["total"], x["status"]) for x in d["entries"] if x["kind"] == "move"]
    assert moves.count(("claimed", "temporarily_reversed", "180.00", "posted")) == 1 and len([m for m in moves if m[3] == "planned"]) == 1
    await invariant(d["row"]["id"])


async def test_a_reversal_and_its_end_in_one_month_leave_no_trace_in_the_return(client, h, clock):
    e, d = await claimed(client, h, clock, "S-1")
    await file_month(client, h, clock, 0)
    d = await act(client, h, d, "reverse", cause="mistake", reason="Claimed too early")
    d = await act(client, h, d, "end-reason", entry_id=d["open_reasons"][0]["entry_id"], reason="It was right after all")
    assert states(d) == {"claimed": "180.00"}
    m = (await client.get(f"/api/gst/months/{clock.period(1)}/input-credit", headers=h)).json()
    assert [m[k]["total"] for k in ("reversed", "reclaimed", "claimed")] == ["0.00"] * 3
    # Given up for good: it can never come back as credit.
    d = await act(client, h, d, "block", cause="personal", reason="Used at the owner's house")
    assert states(d) == {"permanently_reversed": "180.00"}
    assert (await act(client, h, d, "reverse", 409, cause="mistake", reason="Claimed too early"))["message"].startswith("Only 0.00")


async def test_giving_up_a_part_that_was_given_back(client, h, clock):
    """Two reasons, 180 and 100: 80 of the credit given back is lost for good. The smaller reason still holds its 100."""
    e, d = await claimed(client, h, clock, "GU-1")
    await file_month(client, h, clock, 0)
    d = await act(client, h, d, "reverse", cause="supplier_not_filed", reason="Not on the portal")
    d = await act(client, h, d, "reverse", cause="not_received", reason="Goods on the way", amount={"cgst": "50", "sgst": "50"})
    lost = {"cause": "personal", "amount": {"cgst": "40", "sgst": "40"}}
    d = await act(client, h, d, "block", given_back=True, reason="That part is for the house", **lost)
    assert states(d) == {"temporarily_reversed": "100.00", "permanently_reversed": "80.00"}
    held = {x["cause"]: (x["entry_id"], x["amount"]["total"]) for x in d["open_reasons"]}
    assert {k: v[1] for k, v in held.items()} == {"supplier_not_filed": "100.00", "not_received": "100.00"}
    d = await act(client, h, d, "end-reason", entry_id=held["supplier_not_filed"][0], reason="Supplier has filed")
    assert states(d) == {"temporarily_reversed": "100.00", "permanently_reversed": "80.00"}
    d = await act(client, h, d, "end-reason", entry_id=held["not_received"][0], reason="Goods arrived")
    assert states(d) == {"claimed": "100.00", "permanently_reversed": "80.00"}
    # A loss that is not the part given back comes from the claimed credit, on top of it.
    d = await act(client, h, d, "reverse", cause="mistake", reason="Partly a mistake", amount={"cgst": "10", "sgst": "10"})
    d = await act(client, h, d, "block", reason="More for the house", **{**lost, "amount": {"cgst": "5", "sgst": "5"}})
    assert states(d) == {"claimed": "70.00", "temporarily_reversed": "20.00", "permanently_reversed": "90.00"}
    await act(client, h, d, "block", 409, given_back=True, reason="Too much of it", **lost)
    await invariant(d["row"]["id"])


async def test_blocking_what_is_not_claimed_yet_and_taking_it_back(client, h, clock):
    e, d = await claimed(client, h, clock, "B-1")
    d = await act(client, h, d, "block", cause="blocked_by_law", reason="Food for the staff", amount={"cgst": "30", "sgst": "30"})
    assert states(d) == {"claimed": "120.00", "blocked": "60.00"}                    # the rest stays confirmed
    await act(client, h, d, "unblock", 409, reason="Not food after all", amount={"cgst": "40", "sgst": "30"})
    d = await act(client, h, d, "unblock", reason="Not food after all")
    assert states(d) == {"claimed": "120.00", "pending": "60.00"}
    assert D((await confirm(client, h, d))["states"]["claimed"]["total"]) == 180


async def test_the_time_limit(client, h, clock):
    e, d = await claimed(client, h, clock, "TL-1")
    limit = dt.date.fromisoformat(d["row"]["claim_limit"])
    assert (limit.month, limit.day) == (11, 30)

    async def shorten(s, day):
        (await s.get(ItcDocument, d["row"]["id"])).claim_limit = day
    await _db(lambda s: shorten(s, clock.month(1).replace(day=10)))
    clock.go(1, 20)
    p = clock.period(0)
    await file(client, h, p, reason="Filed by the accountant")
    r = await file(client, h, p, "GSTR3B", portal=ZERO, status=409)              # filed after the limit: cannot carry it
    assert "time limit" in r["message"]
    d = await act(client, h, d, "take-back", reason="Too late to claim")
    refused = await act(client, h, d, "confirm", 409, amount={"cgst": "90", "sgst": "90"}, period=clock.period(1))
    assert "time limit" in refused["message"]
    d = await act(client, h, d, "block", cause="time_limit", reason="The time limit passed")
    assert states(d) == {"blocked": "180.00"}


# ------------------------------------------------------------------ reverse charge
async def test_rent_under_reverse_charge(client, h, clock):
    cid, p = await category(client, h), clock.period(0)
    rent = {"supplier_name": "The Landlord", "taxable": "10000", "reverse_charge_case": "rcm_rent"}
    b = expense_body(cid, amount="10000.00", expense_date=str(clock.today))
    r = await add(client, h, {**b, "gst_bill": rent})
    assert r.status_code == 422 and "switched off" in r.json()["message"], r.text
    r = await client.post("/api/gst/options", headers=h, json={"option_key": "rcm_rent", "value": "997212", "reason": "From the accountant"})
    assert r.status_code == 422, r.text                                           # never without its rate
    r = await client.post("/api/gst/options", headers=h, json={"option_key": "rcm_rent", "value": "997212@18", "reason": "From the accountant"})
    assert r.status_code == 201, r.text
    # The case is under reverse charge: it counts only while that is on.
    assert (await client.get("/api/gst/reverse-charge-cases", headers=h)).json() == []
    assert (await add(client, h, {**b, "gst_bill": rent})).status_code == 422
    r = await client.post("/api/gst/options", headers=h, json={"option_key": "reverse_charge", "value": "on", "reason": "From the accountant"})
    assert r.status_code == 201, r.text
    assert [c["key"] for c in (await client.get("/api/gst/reverse-charge-cases", headers=h)).json()] == ["rcm_rent"]
    r = await add(client, h, {**b, "gst_bill": {**rent, "supplier_gstin": supplier()}})
    assert r.status_code == 422 and "not reverse charge" in r.json()["message"], r.text
    r = await add(client, h, {**b, "gst_bill": rent})
    assert r.status_code == 201, r.text
    e, g = r.json(), r.json()["gst_bill"]
    assert (g["cgst"], g["sgst"], g["total"], g["hsn_code"], g["time_rule"]) == ("900.00", "900.00", "10000.00", "997212", "payment")
    doc = (await client.get(f"/api/gst/documents/{g['self_invoice_id']}", headers=h)).json()["document"]
    assert (doc["doc_type"], doc["taxable"], doc["cgst"], doc["party_name"], doc["reporting_period"]) == (
        "SI", "10000.00", "900.00", "The Landlord", p)
    # No GSTR-2B is needed; the tax counts as paid with the return it is due in, and the credit is that same tax.
    d = await credit_of(client, h, e)
    assert (d["row"]["state"], d["row"]["liability_period"], d["row"]["discharged"]) == ("ready", p, False)
    d = await confirm(client, h, d)
    assert states(d) == {"claimed": "1800.00"}
    # An edit in the month revises the Self-Invoice and asks for the credit again.
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json=_edit(e, amount="12000.00", gst_bill={**rent, "taxable": "12000"},
                                                                           payments=[{"mode": "Cash", "amount": "12000.00"}]))
    assert r.status_code == 200, r.text
    e = r.json()
    assert e["gst_bill"]["self_invoice_no"] == g["self_invoice_no"] and states(await credit_of(client, h, e)) == {"pending": "2160.00"}
    # After the month the paper is final.
    clock.go(1, 5)
    r = await client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"version": e["version"], "reason": "Entered twice"})
    assert r.status_code == 409 and "month that has ended" in r.json()["message"], r.text


@pytest.mark.parametrize(("paid", "invoice", "registered", "own", "day", "rule"), [
    ("2027-04-20", "2027-04-01", True, None, "2027-04-20", "payment"),
    ("2027-08-20", "2027-04-01", True, None, "2027-06-01", "invoice_days"),       # the 61st day after the invoice
    (None, "2027-04-01", True, None, "2027-06-01", "invoice_days"),
    ("2027-05-20", None, False, "2027-05-02", "2027-05-02", "self_invoice"),
    ("2027-05-01", None, False, "2027-05-02", "2027-05-01", "payment"),
    (None, None, False, None, "2027-07-01", "recorded")])
def test_the_time_of_supply_of_services(paid, invoice, registered, own, day, rule):
    from app.modules.itc import reverse_charge

    def d(x):
        return dt.date.fromisoformat(x) if x else None
    assert reverse_charge.services(paid_on=d(paid), invoice_date=d(invoice), supplier_registered=registered, self_invoice=d(own),
                                   recorded=d("2027-07-01")) == (d(day), rule)


async def test_goods_under_reverse_charge_need_no_gstr2b(client, h, clock):
    await option("reverse_charge", "on", clock.first)
    c = await _ctx(client, h)
    did = await dealer_of(client, h, gstin="")
    b = dated(c, clock.today, dealer_id=did, reverse_charge=True)
    b["items"][0]["hsn_id"] = await silver_code(client, h)
    p = await _post(client, h, (await _create(client, h, b))["id"])
    d = (await client.get(f"{CREDIT}/of/purchase/{p['id']}", headers=h)).json()
    assert (d["row"]["route"], d["row"]["tax"], d["row"]["state"], d["row"]["liability_period"]) == (
        "reverse_charge", "29.26", "ready", clock.period(0))
    assert "gstr2b" not in {x["code"] for x in d["checks"]}
    assert states(await confirm(client, h, d)) == {"claimed": "29.26"}


# ------------------------------------------------------------------ goods bought without a purchase
async def test_the_bill_of_a_non_tag_entry(client, h, clock):
    a, p = supplier(), clock.period(0)
    b = await _piece_body(client, h, purchase_value="1000", inward_date=str(clock.today))
    r = await client.post("/api/inventory", headers=h, json={**b, "gst_bill": gst_bill(a, "NT-1", clock.today, rate="3")})
    assert r.status_code == 201, r.text
    one = r.json()
    two = (await client.post("/api/inventory", headers=h, json=b)).json()
    url = "/api/inventory/{}/gst-bill"
    g = (await client.get(url.format(one["id"]), headers=h)).json()
    assert (one["purchase_value"], g["taxable"], g["paid_on"]) == ("1000.00", "1000.00", None)      # the cost stays as entered
    # A second piece on the same invoice shares the bill; the payment date is typed later.
    r = await client.put(url.format(two["id"]), headers=h, json={"gst_bill": gst_bill(a, "nt 1", clock.today, rate="3"), "reason": "Same bill"})
    assert r.status_code == 422 and one["tag_number"] in r.json()["message"], r.text
    r = await client.put(url.format(two["id"]), headers=h, json={"same_as": one["tag_number"], "reason": "Same bill"})
    assert r.status_code == 200 and r.json()["id"] == g["id"], r.text
    r = await client.put(url.format(two["id"]), headers=h, json={
        "gst_bill": gst_bill(a, "NT-1", clock.today, rate="3", paid_on=str(clock.today)), "reason": "Paid today"})
    assert r.status_code == 200 and r.json()["paid_on"] == str(clock.today), r.text
    row = (await client.get(CREDIT, headers=h, params={"period": p, "search": "NT-1"})).json()["items"]
    assert [(x["ref"], x["tax"]) for x in row] == [(one["tag_number"], "30.00")]
    # The bill goes only with its last piece.
    assert (await client.delete(f"/api/inventory/{one['id']}", headers=h, params={"reason": "Entered twice"})).status_code == 204
    assert (await client.get(url.format(two["id"]), headers=h)).json()["id"] == g["id"]
    assert (await client.delete(f"/api/inventory/{two['id']}", headers=h, params={"reason": "Entered twice"})).status_code == 204
    assert states(await detail(client, h, row[0]["id"])) == {}


async def test_a_piece_without_an_inward_date_takes_the_day_it_was_entered(client, h, clock):
    from sqlalchemy import update

    from app.modules.inventory.models import Product
    g, noon = gst_bill(supplier(), "ND-1", clock.today, rate="3"), dt.datetime.combine(clock.today, dt.time(7), dt.timezone.utc)
    r = await client.post("/api/inventory", headers=h, json=await _piece_body(client, h, purchase_value="1000", inward_date=None))
    assert r.status_code == 201, r.text
    url = f"/api/inventory/{r.json()['id']}/gst-bill"
    await _db(lambda s: s.execute(update(Product).where(Product.id == r.json()["id"]).values(created_at=noon)))
    r = await client.put(url, headers=h, json={"gst_bill": g, "reason": "Bill came later"})
    assert r.status_code == 200, r.text
    (row,) = (await client.get(CREDIT, headers=h, params={"period": clock.period(0), "search": "ND-1"})).json()["items"]
    assert row["entry_date"] == str(clock.today)
    r = await client.put(url, headers=h, json={"gst_bill": None, "reason": "Entered by mistake"})
    assert r.status_code == 200 and r.json() is None, r.text


async def test_pieces_bought_for_an_order_with_a_gst_bill(client, h, clock):
    c, a = await _ctx(client, h), supplier()
    o = await order(client, h, c, delivery_date=str(clock.today + dt.timedelta(days=20)))
    g = gst_bill(a, "OR-1", clock.today, "3800", "3")
    b = await tag_body(c, o, gst_bill=g)

    async def tag(b, key):
        return await client.post("/api/orders/tag", headers={**h, "Idempotency-Key": f"order-{key}-{a}"}, json=b)
    r = await tag(b, "short")
    assert r.status_code == 422 and "with GST (3,914.00)" in r.json()["message"], r.text
    b["payments"] = [{"mode": "UPI", "amount": "3914.00"}]
    r = await tag({**b, "gst_bill": {**g, "taxable": "3700"}}, "value")
    assert r.status_code == 422 and "pieces' cost" in r.json()["message"], r.text
    r = await tag(b, "good")
    assert r.status_code in (200, 201), r.text
    (acq,) = (await get(client, h, o["id"]))["acquisitions"]
    assert (acq["total_cost"], acq["payments"][0]["amount"], acq["gst_bill"]["total"]) == ("3800.00", "3914.00", "3914.00")
    piece = (await client.get(f"/api/inventory/{r.json()['created'][0]['id']}", headers=h)).json()
    assert piece["purchase_value"] == "3800.00"                                    # the piece's cost is without GST
    url = f"{CREDIT}/of/bill/{acq['gst_bill']['id']}"
    d = (await client.get(url, headers=h)).json()
    assert (d["row"]["ref"], d["row"]["tax"]) == (o["order_no"], "114.00")
    r = await client.post(f"/api/orders/{o['id']}/acquisitions/{acq['id']}/undo", headers={**h, "Idempotency-Key": f"undo-{a}-x"},
                          json={"reason": "Wrong pieces"})
    assert r.status_code == 200, r.text
    assert (await client.get(url, headers=h)).json() is None


# ------------------------------------------------------------------ at the same moment, and the database itself
async def test_two_people_confirm_the_same_credit_at_once(client, h, clock):
    a, p = supplier(), clock.period(0)
    e = await expense(client, h, clock, gst_bill(a, "RACE", clock.today))
    await upload(client, h, p, content(p, [line(a, "RACE", clock.today)]))
    d = await credit_of(client, h, e)
    i = d["row"]["id"]
    got = await asyncio.gather(*(client.post(f"{CREDIT}/{i}/confirm", headers=h, json={"amount": {"cgst": "90", "sgst": "90"}})
                                 for _ in range(4)))
    assert sorted(r.status_code for r in got) == [200, 409, 409, 409], [r.text for r in got]
    assert states(await detail(client, h, i)) == {"claimed": "180.00"}
    await invariant(i)


async def test_confirming_races_the_filing_of_the_return(client, h, clock):
    """Either the credit is in the return, or the confirmation is refused: never confirmed for a filed month."""
    a, p = supplier(), clock.period(0)
    e = await expense(client, h, clock, gst_bill(a, "LATE", clock.today))
    await upload(client, h, p, content(p, [line(a, "LATE", clock.today)]))
    d = await credit_of(client, h, e)
    clock.go(1, 20)
    await file(client, h, p, reason="Filed by the accountant")
    m = (await client.get(f"/api/gst/months/{p}", headers=h)).json()
    filing = {"form": "GSTR3B", "arn": "AA360000000001", "filed_on": str(clock.today), "portal": ZERO, "version": m["version"],
              "tables": tables_of((await client.get(f"/api/gst/months/{p}/gstr3b", headers=h)).json()), "reason": "Filed by the accountant"}
    c, f = await asyncio.gather(
        client.post(f"{CREDIT}/{d['row']['id']}/confirm", headers=h, json={"amount": {"cgst": "90", "sgst": "90"}, "period": p}),
        client.post(f"/api/gst/months/{p}/filings", headers=h, json=filing))
    # Confirmed first: the figures typed for the return are out of date, so nothing is recorded.
    assert {c.status_code, f.status_code} in ({200, 409}, {409, 201}), (c.text, f.text)
    d = await credit_of(client, h, e)
    assert d["filed"]["claimed"]["total"] == "0.00" and states(d) == {"eligible" if c.status_code == 200 else "pending": "180.00"}
    assert states(d) == ({"claimed": "180.00"} if c.status_code == 200 else {"pending": "180.00"})


async def test_the_database_keeps_the_history(client, h, clock):
    e, d = await claimed(client, h, clock, "DB-1")
    await file_month(client, h, clock, 0)
    i = d["row"]["id"]
    for sql in (f"UPDATE itc_entries SET cgst = 1 WHERE document_id = {i}", f"DELETE FROM itc_entries WHERE document_id = {i}",
                f"UPDATE itc_entries SET status = 'withdrawn' WHERE document_id = {i}", f"DELETE FROM itc_documents WHERE id = {i}",
                "DELETE FROM gstr2b_documents", "UPDATE gstr2b_documents SET cgst = 1", "DELETE FROM gstr2b_imports", "DELETE FROM itc_matches",
                "DELETE FROM supplier_bills"):
        with pytest.raises(Exception, match="(?i)cannot|never|kept|final|refus|not"):
            await _db(lambda s, sql=sql: s.execute(text(sql)))
    await invariant(i)


async def test_random_steps_always_add_up(client, h, clock):
    """Any order of reversals, ends, blocks and amounts: the parts add up and nothing is given back twice."""
    rng = random.Random(20271)
    e, d = await claimed(client, h, clock, "RND", "10000")
    await file_month(client, h, clock, 0)
    i, bad = d["row"]["id"], 0
    for step in range(40):
        b = await invariant(i)
        free = b.now["claimed"].cgst + b.now["temporarily_reversed"].cgst
        part = str(D(rng.randint(0, int(free * 100))) / 100)
        kind = rng.choice(("reverse", "reverse", "end-reason", "end-reason", "block"))
        if kind == "end-reason":
            if not b.reasons:
                continue
            data = {"entry_id": rng.choice(b.reasons).id}
        elif kind == "block":
            data = {"cause": "personal", "given_back": rng.random() < 0.4, "amount": {"cgst": str(D(part) / 10 // D("0.01") * D("0.01")), "sgst": str(D(part) / 10 // D("0.01") * D("0.01"))}}
        else:
            data = {"cause": rng.choice(("supplier_not_filed", "not_received", "mistake")), "amount": {"cgst": part, "sgst": part}}
        r = await client.post(f"{CREDIT}/{i}/{kind}", headers=h, json={"reason": "Random step", **data})
        assert r.status_code in (200, 409), r.text
        bad += r.status_code == 409
        now = await invariant(i)
        assert now.now["temporarily_reversed"] == now.to_be_reversed
    assert bad < 30
    async def periods(s):
        return (await s.execute(select(ItcEntry).where(ItcEntry.document_id == i, ItcEntry.status == "planned"))).scalars().all()
    assert {x.period for x in await _db(periods)} <= {clock.period(1)}
