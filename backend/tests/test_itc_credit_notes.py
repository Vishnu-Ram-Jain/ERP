"""The dealer's own credit and debit notes (GST Phase 2, section 6): their GST comes off the dealer's balance once and off the
credit of the invoice once, in the month the note is received, whichever of the note and its GSTR-2B line comes first."""
import asyncio

import pytest

from tests.gst_credit import D, act, compared, content, half, line, states, supplier, upload
from tests.gst_register import filing_clock  # noqa: F401
from tests.test_dealer_ledger import _balance
from tests.test_dealer_transactions import URL as TXN
from tests.test_dealer_transactions import _save, cash
from tests.test_itc_register import ZERO, clock, detail, file_month, h, invariant  # noqa: F401
from tests.test_itc_unpaid import API, bought, note, pay, problems, set_option
from tests.test_gst_returns import file
from tests.test_purchase_returns import _cancel, _one, untagged
from tests.test_purchase_transaction_type import _resubmit
from tests.test_sales import _db

NOTES = "/api/purchase-returns/{}/credit-notes"


async def owed(client, h, did) -> str:  # noqa: F811
    return (await _balance(client, h, did))[0]


async def gave_back(client, h, did, p, qty, **kw):  # noqa: F811
    return await _one(client, h, did, [untagged(p["items"][0]["id"], qty)], method="value", **kw)


# ------------------------------------------------------------------ example 7
async def test_a_partial_return_with_two_notes(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "P-1")
    await file_month(client, h, clock, 0)
    assert await owed(client, h, did) == "103000.00"
    ret = await gave_back(client, h, did, p, 40)
    assert await owed(client, h, did) == "63000.00"
    out = await note(client, h, ret, "K-1", clock.today, "800")
    assert (out["received_tax"], out["still_waiting"], out["waiting"]) == ("800.00", "400.00", False)
    assert await owed(client, h, did) == "62200.00"
    one = clock.period(1)
    d = await detail(client, h, i)
    assert states(d) == {"claimed": "2200.00", "reduced": "800.00"}
    # In the register of the month: the note received, and what is still missing of the return.
    r = (await client.get(f"{API}/registers/dealer-credit-notes", headers=h, params={"period": one, "page_size": 100})).json()["items"]
    mine = sorted((x["state"], x["tax"]) for x in r if x["return_no"] == ret["return_no"])
    assert mine == [("received", "800.00"), ("waiting", "400.00")]
    # Reversed by hand: its table in the return waits for the accountant, and nobody can pass over that.
    assert await problems(client, h, one) == ["note_table"]
    clock.go(2, 20)
    await file(client, h, one, reason="Filed by the accountant")
    refused = await file(client, h, one, "GSTR3B", portal=ZERO, status=409)
    assert "awaits the accountant's confirmation" in refused["message"]
    await set_option(client, h, "note_table", "4b2", clock.today, 422)
    await set_option(client, h, "note_table", "4b2", clock.today, confirmed_by="The accountant", confirmed_on=str(clock.today))
    await file(client, h, one, "GSTR3B", portal=ZERO)
    # The GSTR-2B shows the note a month later: matched, and nothing is lowered a second time.
    two, gstin = clock.period(2), d["row"]["supplier_gstin"]
    await upload(client, h, two, content(two, [line(gstin, "K-1", clock.month(1).replace(day=20), D(80000) / 3, 800, typ="C")], mark="K1"))
    row = (await compared(client, h, two, search="K-1"))["K-1"]
    assert (row["result"], row["already_reversed"]) in (("later", "800.00"), ("exact", "800.00")) and "already reversed" in row["portal_action"]
    d = await detail(client, h, i)
    assert (states(d), d["filed"]["reduced"]["total"]) == ({"claimed": "2200.00", "reduced": "800.00"}, "800.00")
    await note(client, h, ret, "K-2", clock.today, "400")
    assert await owed(client, h, did) == "61800.00"
    assert states(await detail(client, h, i)) == {"claimed": "1800.00", "reduced": "1200.00"}
    await invariant(i)


async def test_a_note_before_the_claim_and_one_in_the_same_gstr2b(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "Q-1", claim=False)
    ret = await gave_back(client, h, did, p, 40)
    await note(client, h, ret, "Q-CN", clock.today, "1200")
    d = await detail(client, h, i)
    assert states(d) == {"pending": "1800.00", "reduced": "1200.00"}
    zero, gstin = clock.period(0), d["row"]["supplier_gstin"]
    await upload(client, h, zero, content(zero, [line(gstin, "Q-1", clock.today, 100000, 3000),
                                                 line(gstin, "Q-CN", clock.today, 40000, 1200, typ="C")], mark="Q1"))
    rows = await compared(client, h, zero, search=gstin)
    assert (rows["Q-1"]["result"], rows["Q-CN"]["result"], rows["Q-CN"]["already_reversed"]) == ("exact", "exact", "0")
    d = await detail(client, h, i)
    assert d["can_confirm"]["total"] == "1800.00"
    d = await act(client, h, d, "confirm", amount=half("1800"))
    assert states(d) == {"claimed": "1800.00", "reduced": "1200.00"}
    assert await problems(client, h, zero) == []


# ------------------------------------------------------------------ the dealer's account
async def test_the_gst_of_a_note_on_a_paid_purchase_is_owed_by_the_dealer(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "O-1")
    await pay(client, h, did, p, 103000)
    ret = await gave_back(client, h, did, p, 40)
    await note(client, h, ret, "O-CN", clock.today, "1200")
    assert await owed(client, h, did) == "-41200.00"
    r = (await client.get(f"/api/purchase-returns/{ret['id']}", headers=h)).json()
    assert (r["due_value"], r["goods_due_value"]) == ("41200.00", "40000.00")
    n = (await client.get(NOTES.format(ret["id"]), headers=h)).json()["notes"][0]
    t = await _save(client, h, did, [{"target": "purchase_return", "purchase_return_id": ret["id"], "value_by_money": "41200"}],
                    direction="receive", payments=[cash(41200)])
    assert await owed(client, h, did) == "0.00"
    # Settled money cannot lose its note.
    url = f"{NOTES.format(ret['id'])}/{n['id']}/cancel"
    r = await client.post(url, headers=h, json={"reason": "Wrong note entered"})
    assert r.status_code == 409 and t["txn_no"] in r.json()["message"], r.text
    r = await client.post(f"{TXN}/{t['id']}/cancel", headers=h, json={"version": 1, "reason": "The cheque came back"})
    assert r.status_code == 200, r.text
    r = await client.post(url, headers=h, json={"reason": "Wrong note entered"})
    assert r.status_code == 200, r.text
    assert await owed(client, h, did) == "-40000.00"
    # The claim, not filed yet, was lowered by the note: the rest waits for a new confirmation.
    assert states(await detail(client, h, i)) == {"claimed": "1800.00", "pending": "1200.00"}
    await _cancel(client, h, ret)
    assert await owed(client, h, did) == "0.00"
    await invariant(i)


async def test_a_note_number_is_used_once_per_dealer_and_year(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "D-1")
    a, b = await gave_back(client, h, did, p, 10), await gave_back(client, h, did, p, 10)
    await note(client, h, a, "SAME/1", clock.today, "300")
    out = await note(client, h, b, "same/1", clock.today, "300", status=409)
    assert "already entered in this financial year" in out["message"]
    assert await owed(client, h, did) == "82700.00" and states(await detail(client, h, i))["reduced"] == "300.00"


async def test_a_note_received_after_the_return_is_filed_goes_to_an_open_month(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "L-1")
    await file_month(client, h, clock, 0)
    ret = await gave_back(client, h, did, p, 40)
    r = await client.post(NOTES.format(ret["id"]), headers=h, json={
        "note_no": "L-CN", "note_date": str(clock.month(0).replace(day=25)), "received_on": str(clock.month(0).replace(day=28)),
        "taxable": "40000", **half("1200"), "reason": "It came before the goods left"})
    assert r.status_code == 201, r.text
    d = await detail(client, h, i)
    assert d["entries"][-1]["period"] == clock.period(1) and d["filed"]["claimed"]["total"] == "3000.00"
    assert states(d) == {"claimed": "1800.00", "reduced": "1200.00"}


# ------------------------------------------------------------------ example 6: a changed price
async def test_a_lower_price_is_an_amendment_with_its_note(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "A-1")
    await file_month(client, h, clock, 0)
    url = f"/api/purchases/{p['id']}/dealer-notes"
    body = {"kind": "CN", "note_no": "A-CN", "note_date": str(clock.today), "taxable": "5000", **half("150")}
    r = await client.post(url, headers=h, json=body)
    assert r.status_code == 409 and "Amend the purchase to the new price first" in r.json()["message"], r.text
    p["items"][0]["piece_rate"] = "950"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={
        **_resubmit(p), "supplier_invoice_date": p["supplier_invoice_date"], "reason": "The dealer lowered the price"})
    assert r.status_code == 200, r.text
    assert await owed(client, h, did) == "97850.00"
    assert (await client.get(url, headers=h)).json()["can_credit"] == "150.00"
    r = await client.post(url, headers=h, json=body)
    assert r.status_code == 201, r.text
    assert await owed(client, h, did) == "97850.00"                              # the note moves no money
    d = await detail(client, h, i)
    assert (d["row"]["tax"], states(d)["claimed"], states(d)["reduced"]) == ("3000.00", "2850.00", "150.00")
    r = await client.post(url, headers=h, json={**body, "note_no": "A-CN2"})       # the same reduction is not taken twice
    assert r.status_code == 409, r.text
    # While the note stands, the purchase is not cancelled.
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Goods sent back at once"})
    assert r.status_code == 409 and "A-CN" in r.json()["message"], r.text
    n = (await client.get(url, headers=h)).json()["notes"][0]
    r = await client.post(f"{url}/{n['id']}/cancel", headers=h, json={"reason": "Entered with a wrong date"})
    assert r.status_code == 200 and r.json()["can_credit"] == "150.00", r.text
    d = await detail(client, h, i)                                               # more is claimed than the purchase carries: listed
    assert (d["row"]["tax"], states(d), d["row"]["state"]) == ("2850.00", {"claimed": "3000.00"}, "decide")


async def test_a_higher_price_brings_a_debit_note_with_its_own_credit(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "H-1")
    await file_month(client, h, clock, 0)
    p["items"][0]["piece_rate"] = "1100"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={
        **_resubmit(p), "supplier_invoice_date": p["supplier_invoice_date"], "reason": "The dealer raised the price"})
    assert r.status_code == 200, r.text
    url = f"/api/purchases/{p['id']}/dealer-notes"
    r = await client.post(url, headers=h, json={"kind": "DN", "note_no": "H-DN", "note_date": str(clock.today), "taxable": "10000", **half("300")})
    assert r.status_code == 201 and r.json()["can_debit"] == "0.00", r.text
    d = await detail(client, h, i)
    assert (d["row"]["tax"], states(d)) == ("3000.00", {"claimed": "3000.00"})
    rows = (await client.get(f"{API}/input-credit", headers=h, params={"search": "H-DN"})).json()["items"]
    assert [(x["source"], x["doc_type"], x["tax"], x["pending"]) for x in rows] == [("note", "DN", "300.00", "300.00")]
    assert await owed(client, h, did) == "113300.00"


# ------------------------------------------------------------------ notes recorded before Phase 2
async def test_an_old_note_is_posted_only_by_a_person(client, h, clock):  # noqa: F811
    from app.modules.gst.dealer_models import PurchaseReturnCreditNote as N
    did, p, i = await bought(client, h, clock, "Z-1")
    ret = await gave_back(client, h, did, p, 40)

    async def old(s):
        n = N(purchase_return_id=ret["id"], kind="CN", dealer_id=did, fy="0001", note_no="OLD-1", note_date=clock.today, received_on=clock.today,
              taxable=D(40000), cgst=D(600), sgst=D(600), igst=D(0), reason="", created_by=1, updated_by=1)
        s.add(n)
        await s.flush()
        return n.id
    nid = await _db(old)
    out = (await client.get(NOTES.format(ret["id"]), headers=h)).json()
    assert [n["posted"] for n in out["notes"]] == [False] and await owed(client, h, did) == "63000.00"
    assert states(await detail(client, h, i)) == {"claimed": "3000.00"}
    done = await asyncio.gather(*(client.post(f"{NOTES.format(ret['id'])}/{nid}/post", headers=h) for _ in range(2)))
    assert sorted(r.status_code for r in done) == [200, 409], [r.text for r in done]
    assert await owed(client, h, did) == "61800.00"
    assert states(await detail(client, h, i)) == {"claimed": "1800.00", "reduced": "1200.00"}


async def test_two_notes_entered_at_once_count_once(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "Y-1")
    ret = await gave_back(client, h, did, p, 40)
    body = {"note_no": "Y-CN", "note_date": str(clock.today), "taxable": "40000", **half("1200")}
    done = await asyncio.gather(*(client.post(NOTES.format(ret["id"]), headers=h, json=body) for _ in range(3)))
    assert sorted(r.status_code for r in done) == [201, 409, 409], [r.text for r in done]
    assert await owed(client, h, did) == "61800.00"
    assert states(await detail(client, h, i)) == {"claimed": "1800.00", "reduced": "1200.00"}


@pytest.mark.parametrize("change", [{"igst": "10"}, {"sgst": "599"}, {"received_on": "2000-01-01"}, {"taxable": "50000"}])
async def test_a_note_that_cannot_be_right_saves_nothing(client, h, clock, change):  # noqa: F811
    did, p, i = await bought(client, h, clock, f"W-{next(iter(change))}")
    ret = await gave_back(client, h, did, p, 40)
    r = await client.post(NOTES.format(ret["id"]), headers=h, json={
        "note_no": "W-CN", "note_date": str(clock.today), "taxable": "40000", **half("1200"), **change})
    assert r.status_code == 422, r.text
    assert await owed(client, h, did) == "63000.00" and states(await detail(client, h, i)) == {"claimed": "3000.00"}
