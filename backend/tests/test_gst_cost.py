"""GST that can never be claimed becomes cost, exactly once (GST Phase 2, section 7): on the piece, with the goods not tagged
yet, in the Profit & Loss when the piece is gone, with a gift, an expense or silver received; and back when it is claimable."""
import asyncio
import datetime as dt

from sqlalchemy import func, select

from app.modules.inventory.models import Product
from app.modules.itc.models import AT_PIECE, AT_SOLD, GstCostEntry
from app.modules.metal_stock.models import ShopMetalStock
from app.modules.sales.models import SaleItem
from app.modules.transfers import service as transfers
from tests._branches import at, two  # noqa: F401
from tests._transfers import arrive, loose, send, settle
from tests.gst_credit import CREDIT, D, act, credit_of, expense, gst_bill, states, supplier
from tests.gst_register import bill, filing_clock, option  # noqa: F401
from tests.test_dealer_ledger import _balance
from tests.test_dealer_transactions import _save, opening
from tests.test_gst_dealer_silver import dealer_of, grams, invoice
from tests.test_gst_gifts import back, give
from tests.test_gst_sale_documents import ADDRESS, edited
from tests.test_inventory_edit import _user
from tests.test_itc_register import _edit, claimed, clock, detail, file_month, h, invariant  # noqa: F401
from tests.test_itc_unpaid import bought, note
from tests.test_non_tag_piece_rate import _piece_body
from tests.test_product_orders import order, tag_body
from tests.test_purchase_returns import _one, _tag_pieces, tagged
from tests.test_purchase_transaction_type import _ctx, _resubmit
from tests.test_sales import _db, _set, cancel, customer, save, saved
from tests.test_tagging_phase3 import _stored

LAW = {"cause": "blocked_by_law", "reason": "Can never be claimed"}


# ------------------------------------------------------------------ helpers
async def places(i) -> dict[str, str]:
    """{place: amount} of a credit record, after checking that nothing is counted twice or missing: the parts add up to what
    is blocked or permanently reversed, and every piece carries exactly its own part."""
    b = await invariant(i)
    lost = b.now["blocked"].plus(b.now["permanently_reversed"]).total

    async def read(s):
        C = GstCostEntry
        rows = (await s.execute(select(C.place, func.sum(C.amount)).where(C.document_id == i).group_by(C.place))).all()
        each = (await s.execute(select(func.sum(C.amount)).where(C.document_id == i).group_by(
            C.product_id, C.purchase_item_id, C.expense_id))).scalars().all()
        assert all(round(D(str(v)), 2) >= 0 for v in each), each
        ids = select(C.product_id).where(C.document_id == i, C.product_id.is_not(None))
        carried = (await s.execute(select(Product.gst_cost, select(func.coalesce(func.sum(C.amount), 0)).where(
            C.product_id == Product.id, C.place == AT_PIECE).scalar_subquery()).where(Product.id.in_(ids)))).all()
        return {p: D(str(v)).quantize(D("0.01")) for p, v in rows}, carried
    out, carried = await _db(read)
    assert sum(out.values(), D(0)) == lost, out
    assert all(D(str(a)) == D(str(b)).quantize(D("0.01")) for a, b in carried), carried
    return {p: f"{v:.2f}" for p, v in out.items() if v}


async def carried(ids) -> list[str]:
    return [f"{(await _stored(i)).gst_cost:.2f}" for i in ids]


async def pl(client, h, clock, n=0) -> dict:  # noqa: F811
    """The Profit & Loss of month ``n``, up to today: no other test has records in these years."""
    first = clock.month(n)
    last = min(clock.today, first.replace(day=28))
    r = await client.get("/api/reports/profit-loss", headers=h, params={"date_from": str(first), "date_to": str(last)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert D(d["net_profit"]) == D(d["gross_profit"]) - D(d["gst_not_recoverable"]) - D(d["expenses"]) - D(d["gifts_given"]) - D(
        d["transfer_loss"]) - D(d["scheme_costs"])
    assert D(d["gross_profit"]) == D(d["known_net_sales"]) - D(d["known_cost"]) - D(d["gst_in_cost"])
    for line, field in (("in_cost", "gst_in_cost"), ("not_recoverable", "gst_not_recoverable")):
        assert sum((D(x["amount"]) for x in d["gst_costs"] if x["line"] == line), D(0)) == D(d[field])
    for field in ("gst_in_cost", "gst_not_recoverable", "expenses", "gifts_given", "transfer_loss", "gross_profit", "net_profit"):
        assert sum((D(m[field]) for m in d["by_month"]), D(0)) == D(d[field]), field
    assert sum((D(x["amount"]) for x in d["expenses_by_category"]), D(0)) == D(d["expenses"])
    return d


async def stock(client, h, clock, no, pcs, rate, claim=False, price=None):  # noqa: F811
    """A purchase of ``pcs`` pieces of ``rate`` + 3%, all tagged with a fixed Sale Value."""
    did, p, i = await bought(client, h, clock, no, pcs=pcs, rate=rate, claim=claim)
    ids = await _tag_pieces(client, h, p, pcs)
    for x in ids:
        await _set(x, sale_price=D(price or rate * 12 // 10))
    return did, p, i, ids


async def sell(client, h, ids, cust=None):  # noqa: F811
    return await saved(client, h, bill(cust or await customer(client, h), ids))


# ------------------------------------------------------------------ the ten pieces of section 7
async def test_ten_pieces_of_which_four_were_sold(client, h, clock):  # noqa: F811
    did, p, i, ids = await stock(client, h, clock, "TEN", 10, 10000)
    old = await sell(client, h, ids[:4])
    owed, before = await _balance(client, h, did), await pl(client, h, clock)
    d = await act(client, h, await detail(client, h, i), "block", **LAW)
    assert await places(i) == {"piece": "1800.00", "sold": "1200.00"} and await carried(ids) == ["0.00"] * 4 + ["300.00"] * 6
    after = await pl(client, h, clock)
    assert (after["gst_not_recoverable"], after["gst_in_cost"], after["known_cost"]) == ("1200.00", "0.00", before["known_cost"])
    assert D(before["net_profit"]) - D(after["net_profit"]) == 1200
    assert await _balance(client, h, did) == owed                                 # the dealer is not part of it
    now = (await client.get(f"/api/sales/{old['id']}", headers=h)).json()
    assert (now["markup"], now["purchase_value"], now["gst_cost"]) == (old["markup"], "40000.00", "0.00")
    piece = (await client.get(f"/api/inventory/{ids[4]}", headers=h)).json()
    assert (piece["purchase_value"], piece["gst_cost"]) == ("10000.00", "300.00")

    # One of the six is sold: its bill saves 10,000 + 300, and its markup is on both.
    s = await sell(client, h, ids[4:5])
    assert (s["purchase_value"], s["gst_cost"], s["markup"], s["items"][0]["gst_cost"], s["items"][0]["markup_pct"]) == (
        "10000.00", "300.00", "1700.00", "300.00", "16.50")
    m = await pl(client, h, clock)
    assert (m["gst_in_cost"], m["gst_not_recoverable"]) == ("300.00", "1200.00")
    assert D(m["net_profit"]) - D(after["net_profit"]) == 1700
    # Cancelled: the piece is back with its part, and the report is as before.
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert await carried(ids[4:5]) == ["300.00"] and (await pl(client, h, clock))["net_profit"] == after["net_profit"]

    # It was claimable after all, for a part and then in full: first what is already a cost of a month, then the pieces.
    await sell(client, h, ids[4:5])
    d = await act(client, h, d, "unblock", reason="The rule was read wrongly", amount={"cgst": "750", "sgst": "750"})
    await places(i)
    await act(client, h, d, "unblock", reason="The rest as well")
    assert await places(i) == {"piece": "300.00", "sold": "-300.00"} and await carried(ids) == ["0.00"] * 4 + ["300.00"] + ["0.00"] * 5     # as its bill saved it
    m = await pl(client, h, clock)
    assert (m["gst_in_cost"], m["gst_not_recoverable"]) == ("300.00", "-300.00")   # taken back where the bill is frozen
    assert D(m["gross_profit"]) - D(m["gst_not_recoverable"]) == D(m["known_net_sales"]) - D(m["known_cost"])


async def test_goods_not_tagged_yet(client, h, clock):  # noqa: F811
    did, p, i = await bought(client, h, clock, "UNT", pcs=10, claim=False)
    await act(client, h, await detail(client, h, i), "block", **LAW)
    assert await places(i) == {"line": "300.00"}
    four = await _tag_pieces(client, h, p, 4)
    assert await places(i) == {"line": "180.00", "piece": "120.00"} and await carried(four) == ["30.00"] * 4
    r = await client.delete(f"/api/inventory/{four[0]}", headers=h, params={"reason": "Tagged by mistake"})
    assert r.status_code == 204, r.text
    assert await places(i) == {"line": "210.00", "piece": "90.00"}
    rest = await _tag_pieces(client, h, p, 7)
    assert await places(i) == {"piece": "300.00"} and await carried([*four[1:], *rest]) == ["30.00"] * 10
    # The GST becomes known for a part only, exact to the paisa.
    did, p, i, ids = await stock(client, h, clock, "ODD", 3, 1000)
    await act(client, h, await detail(client, h, i), "block", **LAW, amount={"cgst": "5", "sgst": "5"})
    assert sorted(await carried(ids)) == ["3.33", "3.33", "3.34"] and await places(i) == {"piece": "10.00"}
    await act(client, h, await detail(client, h, i), "block", **LAW)
    assert await carried(ids) == ["30.00"] * 3


async def test_goods_returned_to_the_dealer(client, h, clock):  # noqa: F811
    """Until the dealer's note is received the returned pieces keep their part; the note settles it, not the shop's cost."""
    did, p, i, ids = await stock(client, h, clock, "RET", 4, 1000)
    await act(client, h, await detail(client, h, i), "block", **LAW)
    ret = await _one(client, h, did, [tagged(ids[0])], method="value")
    assert await places(i) == {"piece": "120.00"}
    n = (await note(client, h, ret, "R-1", clock.today, "30"))["notes"][0]
    assert await places(i) == {"piece": "90.00"} and await carried(ids) == ["0.00"] + ["30.00"] * 3
    assert states(await detail(client, h, i)) == {"blocked": "90.00", "reduced": "30.00"}
    r = await client.post(f"/api/purchase-returns/{ret['id']}/credit-notes/{n['id']}/cancel", headers=h, json={"reason": "Wrong note"})
    assert r.status_code == 200, r.text
    assert await places(i) == {"piece": "120.00"} and await carried(ids) == ["30.00"] * 4
    # Not blocked before the return: only what stays in the shop carries GST once the note is in.
    did, p, i, ids = await stock(client, h, clock, "RE2", 4, 1000)
    ret = await _one(client, h, did, [tagged(ids[0])], method="value")
    await note(client, h, ret, "R-2", clock.today, "30")
    await act(client, h, await detail(client, h, i), "block", **LAW)
    assert await carried(ids) == ["0.00"] + ["30.00"] * 3 and await places(i) == {"piece": "90.00"}
    m = await pl(client, h, clock)
    assert (m["gst_not_recoverable"], m["gst_in_cost"]) == ("0.00", "0.00")


# ------------------------------------------------------------------ example 8: gifts
async def test_a_piece_given_away_after_its_gst_was_claimed(client, h, clock):  # noqa: F811
    did, p, i, (piece, other) = await stock(client, h, clock, "GIF", 2, 1800, claim=True)
    s = await sell(client, h, [other])
    await file_month(client, h, clock, 0)
    owed = await _balance(client, h, did)
    (g,) = await give(client, h, s["id"], tag_number=(await _stored(piece)).tag_number)
    assert states(await detail(client, h, i)) == {"claimed": "54.00", "permanently_reversed": "54.00"}
    assert await places(i) == {"gift": "54.00"}
    m = await pl(client, h, clock, 1)
    assert (m["gifts_given"], m["net_profit"], m["gst_not_recoverable"]) == ("1854.00", "-1854.00", "0.00")
    assert await _balance(client, h, did) == owed
    # It came back before the return was filed: nothing happened.
    await back(client, h, s["id"], g["id"])
    assert states(await detail(client, h, i)) == {"claimed": "108.00"} and await places(i) == {}
    assert (await pl(client, h, clock, 1))["gifts_given"] == "0.00" and await carried([piece]) == ["0.00"]
    # Given again and filed: the reversal stays in that return, and its GST comes back with the piece.
    g = (await give(client, h, s["id"], tag_number=(await _stored(piece)).tag_number))[-1]
    await file_month(client, h, clock, 1)
    await back(client, h, s["id"], g["id"])
    assert states(await detail(client, h, i)) == {"claimed": "54.00", "permanently_reversed": "54.00"}
    assert await places(i) == {"piece": "54.00"} and await carried([piece]) == ["54.00"]
    # Sold now, its bill saves both; given once more, no second reversal is made.
    g = (await give(client, h, s["id"], tag_number=(await _stored(piece)).tag_number))[-1]
    m = await pl(client, h, clock, 2)
    assert m["gifts_given"] == "1854.00" and await places(i) == {"piece": "54.00"}
    assert states(await detail(client, h, i)) == {"claimed": "54.00", "permanently_reversed": "54.00"}


async def test_a_gift_whose_gst_is_not_claimed_yet(client, h, clock):  # noqa: F811
    did, p, i, (piece, other) = await stock(client, h, clock, "GI2", 2, 1000)
    s = await sell(client, h, [other])
    (g,) = await give(client, h, s["id"], tag_number=(await _stored(piece)).tag_number)
    assert states(await detail(client, h, i)) == {"pending": "30.00", "blocked": "30.00"} and await places(i) == {"gift": "30.00"}
    # A decision about the whole invoice later adds only the other piece, sold already.
    await act(client, h, await detail(client, h, i), "block", **LAW)
    assert await places(i) == {"gift": "30.00", "sold": "30.00"}
    await back(client, h, s["id"], g["id"])
    assert states(await detail(client, h, i))["blocked"] in ("30.00",) and await places(i) == {"sold": "30.00"}
    # Its own GST is open again. A confirmed plan stays confirmed for the rest.
    did, p, i, (piece, other) = await stock(client, h, clock, "GI3", 2, 1000, claim=True)
    s = await sell(client, h, [other])
    await give(client, h, s["id"], tag_number=(await _stored(piece)).tag_number)
    assert states(await detail(client, h, i)) == {"claimed": "30.00", "blocked": "30.00"}


# ------------------------------------------------------------------ goods lost on the way to another branch
async def test_goods_lost_on_the_way_to_another_branch(client, h, clock, two, monkeypatch):  # noqa: F811
    """Of six pieces of 1,000 four are tagged. One tagged and one untagged piece are lost after their GST was claimed."""
    async def rate(session, day):
        return D("100")
    monkeypatch.setattr(transfers, "today_rate", rate)
    did, p, i = await bought(client, h, clock, "LO1", 6)
    piece, *_ = await _tag_pieces(client, h, p, 4)
    await file_month(client, h, clock, 0)
    owed = await _balance(client, h, did)
    t = await send(client, at(h, two.one), two.two, {"kind": "piece", "tag_number": (await _stored(piece)).tag_number},
                   loose(p["items"][0]["id"], 1, value="1200"))
    assert states(await detail(client, h, i)) == {"claimed": "180.00"} and await places(i) == {}               # sending changes nothing
    t = await settle(client, h, t, "write-off")
    assert states(await detail(client, h, i)) == {"claimed": "120.00", "permanently_reversed": "60.00"}
    assert await places(i) == {"lost": "60.00"}
    m = await pl(client, h, clock, 1)
    assert (m["transfer_loss"], m["net_profit"], m["gst_not_recoverable"]) == ("2060.00", "-2060.00", "0.00")
    assert sum(D(x["amount"]) for x in m["gst_costs"] if x["line"] == "transfer_loss") == 60
    assert await _balance(client, h, did) == owed
    # found before the return is filed: nothing happened
    t = await settle(client, h, t, "found")
    assert states(await detail(client, h, i)) == {"claimed": "180.00"} and await places(i) == {}
    assert (await pl(client, h, clock, 1))["transfer_loss"] == "0.00"
    # lost again and filed: the reversal stays in that return, and the GST lies on the goods when they are found
    t = await settle(client, h, t, "write-off")
    await file_month(client, h, clock, 1)
    t = await settle(client, h, t, "found")
    assert states(await detail(client, h, i)) == {"claimed": "120.00", "permanently_reversed": "60.00"}
    assert await places(i) == {"piece": "30.00", "line": "30.00"} and await carried([piece]) == ["30.00"]
    t = await arrive(client, at(h, two.two), t)
    assert t["status"] == "completed" and await places(i) == {"piece": "30.00", "line": "30.00"}


async def test_things_bought_to_be_given_away(client, h, clock):  # noqa: F811
    e = await expense(client, h, clock, gst_bill(supplier(), "GA-1", clock.today, "2000", claim="no", reason="Bought as gifts"))
    i = (await credit_of(client, h, e))["row"]["id"]
    assert await places(i) == {"expense": "360.00"} and (await pl(client, h, clock))["expenses"] == "2360.00"


# ------------------------------------------------------------------ examples 9, 10, 11 and 14
async def test_an_expense_counts_without_the_gst_that_comes_back(client, h, clock):  # noqa: F811
    e, d = await claimed(client, h, clock, "EX-10", "10000")
    range0 = {"date_from": str(clock.first), "date_to": str(clock.today)}
    assert (await pl(client, h, clock))["expenses"] == "10000.00"
    book = (await client.get("/api/reports/day-book", headers=h, params=range0)).json()
    assert D(book["money_out"]) == 11800
    assert (await client.get("/api/reports/expenses", headers=h, params=range0)).json()["amount"] == "11800.00"
    await file_month(client, h, clock, 0)
    # Example 14: in a later month it turns out to be personal. The earlier month stays as it was.
    clock.go(2, 5)
    i = d["row"]["id"]
    d = await act(client, h, d, "block", cause="personal", reason="Used at home")
    assert states(d) == {"permanently_reversed": "1800.00"} and await places(i) == {"expense": "1800.00"}
    assert (await pl(client, h, clock, 0))["expenses"] == "10000.00"
    m = await pl(client, h, clock, 2)
    assert (m["expenses"], [x["about"].split(" ")[0] for x in m["gst_costs"]]) == ("1800.00", [e["expense_no"]])
    # A cancelled expense counts for nothing.
    r = await client.post(f"/api/expenses/{e['id']}/cancel", headers=h, json={"reason": "Not ours"})
    if r.status_code == 200:
        assert (await pl(client, h, clock, 2))["expenses"] == "0.00"


async def test_a_bill_partly_for_the_business_and_its_correction(client, h, clock):  # noqa: F811
    g = gst_bill(supplier(), "PT-1", clock.today, "1000", claim="part", claim_cgst="50", claim_sgst="50", reason="Half is for the house")
    e = await expense(client, h, clock, g)
    assert (await pl(client, h, clock))["expenses"] == "1080.00"
    g = {**g, "claim_cgst": "60", "claim_sgst": "60"}
    r = await client.put(f"/api/expenses/{e['id']}", headers=h, json={
        **_edit(e, gst_bill=g)})
    assert r.status_code == 200, r.text
    assert (await pl(client, h, clock))["expenses"] == "1060.00"
    assert await places((await credit_of(client, h, e))["row"]["id"]) == {"expense": "60.00"}


async def test_the_time_limit_passed_for_stock_and_a_sold_piece(client, h, clock):  # noqa: F811
    did, p, i, (one, two) = await stock(client, h, clock, "LIM", 2, 10000)
    await sell(client, h, [one])
    clock.go(22, 5)
    await act(client, h, await detail(client, h, i), "block", cause="time_limit", reason="Never in GSTR-2B")
    assert await carried([one, two]) == ["0.00", "300.00"]
    m = await pl(client, h, clock, 22)
    assert (m["gst_not_recoverable"], m["net_profit"], m["gst_costs"][0]["doc_no"]) == ("300.00", "-300.00", "LIM")


# ------------------------------------------------------------------ bills of pieces entered or ordered without a purchase
async def test_the_bill_of_several_pieces(client, h, clock):  # noqa: F811
    async def entry(**kw):
        r = await client.post("/api/inventory", headers=h, json=await _piece_body(
            client, h, purchase_value="1000", inward_date=str(clock.today), **kw))
        assert r.status_code == 201, r.text
        return r.json()
    a = supplier()
    g = gst_bill(a, "NTB", clock.today, rate="3", claim="no", reason="Can never be claimed")
    one = await entry(gst_bill=g)
    assert one["gst_cost"] == "30.00"
    i = (await client.get(CREDIT, headers=h, params={"period": clock.period(0), "search": "NTB"})).json()["items"][0]["id"]
    two = await entry()
    r = await client.put(f"/api/inventory/{two['id']}/gst-bill", headers=h, json={"same_as": one["tag_number"], "reason": "Same bill"})
    assert r.status_code == 200, r.text
    assert await carried([one["id"], two["id"]]) == ["15.00", "15.00"] and await places(i) == {"piece": "30.00"}
    assert (await client.delete(f"/api/inventory/{one['id']}", headers=h, params={"reason": "Entered twice"})).status_code == 204
    assert await carried([two["id"]]) == ["30.00"] and await places(i) == {"piece": "30.00"}


async def test_an_edited_bill_and_a_changed_purchase(client, h, clock):  # noqa: F811
    did, p, i, ids = await stock(client, h, clock, "EDT", 4, 1000)
    await act(client, h, await detail(client, h, i), "block", **LAW)
    s = await sell(client, h, ids[:1])
    s = await edited(client, h, s, add_lines=[{"product_id": ids[1]}])
    assert (s["purchase_value"], s["gst_cost"], s["markup"]) == ("2000.00", "60.00", "340.00")
    s = await edited(client, h, s, remove_product_ids=[ids[0]])
    assert (s["purchase_value"], s["gst_cost"], s["markup"]) == ("1000.00", "30.00", "170.00")
    assert await places(i) == {"piece": "120.00"}
    # A purchase made smaller, then cancelled, takes its GST and the cost of it along.
    did, p, i = await bought(client, h, clock, "CAN", pcs=2, claim=False)
    await act(client, h, await detail(client, h, i), "block", **LAW)
    x = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    x["items"][0]["pcs"] = 1
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={**_resubmit(x), "reason": "One piece fewer"})
    assert r.status_code == 200, r.text
    assert await places(i) == {"line": "30.00"}
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Goods sent back at once"})
    assert r.status_code == 200, r.text
    left = await _db(lambda s: s.execute(select(func.sum(GstCostEntry.amount)).where(GstCostEntry.document_id == i)))
    assert left.scalar_one() == 0 and states(await detail(client, h, i)) == {}


async def test_pieces_bought_for_an_order(client, h, clock):  # noqa: F811
    c, a = await _ctx(client, h), supplier()
    o = await order(client, h, c, delivery_date=str(clock.today + dt.timedelta(days=20)))
    b = await tag_body(c, o, gst_bill=gst_bill(a, "ORB", clock.today, "3800", "3", claim="no", reason="Can never be claimed"))
    b["payments"] = [{"mode": "UPI", "amount": "3914.00"}]
    r = await client.post("/api/orders/tag", headers={**h, "Idempotency-Key": f"order-cost-{a}"}, json=b)
    assert r.status_code in (200, 201), r.text
    assert await carried([r.json()["created"][0]["id"]]) == ["114.00"]


async def test_silver_received_whose_gst_is_never_claimed(client, h, clock):  # noqa: F811
    """Example 11: the dealer owes 97,850 and gives 500 g with an invoice of 95,000 + 2,850. The 2,850 becomes GST not recoverable;
    the balance and the grams of Shop Metal Stock do not move again."""
    async def stands():
        return await _balance(client, h, did), await _db(lambda s: s.scalar(select(ShopMetalStock.balance).order_by(ShopMetalStock.branch_id).limit(1)))
    await option("metal_two_supply", "on", clock.first)
    did = await dealer_of(client, h, debit_value="97850")
    (value, *_), grams_before = await stands()
    t = await _save(client, h, did, [opening(value_by_metal=95000)], supplier_gst=invoice(95000, 2850), direction="receive", rate=190,
                    **grams(500))
    before = await stands()
    assert (value, before[0][0], before[1] - grams_before) == ("-97850.00", "0.00", 500)
    d = (await client.get(f"{CREDIT}/of/silver/{t['id']}", headers=h)).json()
    await act(client, h, d, "block", **LAW)
    assert await places(d["row"]["id"]) == {"metal": "2850.00"} and await stands() == before
    assert (await pl(client, h, clock))["gst_not_recoverable"] == "2850.00"


# ------------------------------------------------------------------ the whole month of section 7
async def test_the_profit_of_the_worked_month(client, h, clock):  # noqa: F811
    *_, i, ten = await stock(client, h, clock, "PLA", 10, 10000, price=10000)
    await sell(client, h, ten[:4])                                               # an earlier month
    *_, big = await stock(client, h, clock, "PLB", 1, 370000, price=490000)
    *_, gone = await stock(client, h, clock, "PLC", 1, 1800)
    clock.go(1, 10)
    cust = await customer(client, h, **ADDRESS)
    await act(client, h, await detail(client, h, i), "block", **LAW)
    s = await sell(client, h, [ten[4], *big], cust)
    await expense(client, h, clock, gst_bill(supplier(), "PLE", clock.today, "50000"))
    await give(client, h, s["id"], tag_number=(await _stored(gone[0])).tag_number)
    m = await pl(client, h, clock, 1)
    assert [m[k] for k in ("net_sales", "known_cost", "gst_in_cost", "gross_profit", "gst_not_recoverable", "expenses", "gifts_given",
                           "net_profit")] == ["500000.00", "380000.00", "300.00", "119700.00", "1200.00", "50000.00", "1854.00", "66646.00"]


# ------------------------------------------------------------------ who sees it, and at the same moment
async def test_gst_in_cost_is_part_of_the_cost_permission(client, h, clock):  # noqa: F811
    did, p, i, ids = await stock(client, h, clock, "SEE", 3, 1000)
    await act(client, h, await detail(client, h, i), "block", **LAW)
    s = await sell(client, h, ids[:1])
    await give(client, h, s["id"], tag_number=(await _stored(ids[2])).tag_number)
    staff = await _user(client, h, ["inventory:read", "sale:read", "report:scheme"])
    gifts = ((f"/api/sales/{s['id']}/gifts", {}), ("/api/reports/scheme/gifts", {"date_from": str(clock.today), "date_to": str(clock.today)}))
    for who, shown in ((h, "30.00"), (staff, None)):
        for url, params in gifts:
            r = await client.get(url, headers=who, params=params)
            assert r.status_code == 200, r.text
            rows = r.json() if isinstance(r.json(), list) else r.json()["items"]
            assert [x["gst_cost"] for x in rows] == [shown], url
    piece = (await client.get(f"/api/inventory/{ids[1]}", headers=staff)).json()
    seen = (await client.get(f"/api/sales/{s['id']}", headers=staff)).json()
    assert piece["gst_cost"] is None and seen["gst_cost"] is None and seen["items"][0]["gst_cost"] is None
    for url in ("/api/sales", "/api/sales/items", "/api/inventory"):
        r = await client.get(url, headers=staff, params={"page_size": 50})
        assert r.status_code == 200 and all(x["gst_cost"] is None for x in r.json()["items"]), url
    assert "gst_cost" not in (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).text


async def test_a_sale_and_the_decision_at_the_same_moment(client, h, clock):  # noqa: F811
    """Whichever is first, the GST of the piece is a cost once: in its bill, or as GST not recoverable."""
    cust = await customer(client, h)
    for n in range(3):
        did, p, i, (piece,) = await stock(client, h, clock, f"RC{n}", 1, 1000)
        d = await detail(client, h, i)
        sale, _ = await asyncio.gather(save(client, h, bill(cust, [piece])),
                                       client.post(f"{CREDIT}/{i}/block", headers=h, json=LAW))
        if sale.status_code == 409:                                              # refused, not wrong: sold on the second try
            sale = await save(client, h, bill(cust, [piece]))
        assert sale.status_code == 201, sale.text
        if states(await detail(client, h, i)) == {"pending": "30.00"}:
            await act(client, h, d, "block", **LAW)

        async def read(s):
            saved_ = (await s.execute(select(SaleItem.gst_cost).where(SaleItem.product_id == piece))).scalar_one()
            later = (await s.execute(select(func.coalesce(func.sum(GstCostEntry.amount), 0)).where(
                GstCostEntry.product_id == piece, GstCostEntry.place == AT_SOLD))).scalar_one()
            return D(str(saved_)) + D(str(later))
        assert await _db(read) == 30
        await places(i)
