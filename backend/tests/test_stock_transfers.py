"""Stock Transfer (ERP-DEV-099, checkpoint 4): goods move between branches, their origin and cost never do. After every test the
comparison of all branches with what was purchased finds nothing."""
import asyncio
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text, update

from app.core.database import engine
from app.modules.dealers.ledger import DealerLedgerEntry
from app.modules.inventory.models import Product
from app.modules.metal_stock.models import ShopMetalStock
from app.modules.transfers import service
from tests._branches import at, db, login, two  # noqa: F401
from tests._transfers import REASON, URL, arrive, call_back, dispatch, draft, loose, piece, post, problems, send, settle, silver, untagged_at
from tests.test_dealer_ledger import _dealer
from tests.test_old_silver_process import _entry, _exchange_bill
from tests.test_product_orders import order, post as order_post
from tests.test_purchase_returns import _purchase, _return, _tag_gm, block, tagged, untagged
from tests.test_purchase_transaction_type import _ctx, _h, gm_line, piece_line
from tests.test_repair_orders import bill_repair, item
from tests.test_sales import bill, cancel, customer, exchange_row, save, saved
from tests.test_tagging_phase3 import _body, _stored, _tag

pytestmark = pytest.mark.asyncio
RATE = D("100")


@pytest_asyncio.fixture
async def w(client, admin_token, two, monkeypatch):  # noqa: F811
    """A purchase of 10 pieces, 100 g, cost 9,300: 4 pieces of 10 g are tagged at Main, 6 pieces and 60 g are not."""
    async def rate(session, day):
        return RATE
    monkeypatch.setattr(service, "today_rate", rate)
    h = _h(admin_token)
    one, other = at(h, two.one), at(h, two.two)
    c = await _ctx(client, one)
    dealer = await _dealer(client, one, credit_value="500")
    p = await _purchase(client, one, c, dealer, [gm_line(c, pcs=10, gross="100")])
    ids = await _tag_gm(client, one, p, [10, 10, 10, 10])
    tags = [(await _stored(i)).tag_number for i in ids]
    before = await problems(client, one)
    yield SimpleNamespace(h=h, one=one, other=other, c=c, dealer=dealer, p=p, line=p["items"][0]["id"], ids=ids, tags=tags, b=two)
    assert await problems(client, one) == before


async def pl(client, h):
    from app.common.dates import business_today
    day = str(business_today())
    r = await client.get("/api/reports/profit-loss", headers=h, params={"date_from": day, "date_to": day})
    assert r.status_code == 200, r.text
    return r.json()


async def in_metal(branch):
    return D(str(await db(lambda s: s.scalar(select(ShopMetalStock.balance).where(ShopMetalStock.branch_id == branch)))))


async def fill_metal(branch, grams):
    await db(lambda s: s.execute(update(ShopMetalStock).where(ShopMetalStock.branch_id == branch).values(balance=D(grams))))


# ------------------------------------------------------------------ tagged pieces
async def test_pieces_move_with_their_cost_and_origin(client, w):
    ledger = await db(lambda s: s.scalar(select(func.count(DealerLedgerEntry.id))))
    d = await draft(client, w.one, w.b.two, *(piece(t) for t in w.tags[:3]), carried_by="Ravi")
    assert (d["status"], d["transfer_no"], d["pieces"]) == ("draft", None, 3)
    assert (await _stored(w.ids[0])).status == "in_stock"                       # a draft moves nothing
    t = await dispatch(client, w.one, d)
    assert t["status"] == "in_transit" and t["transfer_no"].startswith("ST") and t["left_pcs"] == 3
    before = [await _stored(i) for i in w.ids[:3]]
    assert {(p.status, p.branch_id) for p in before} == {("in_transit", w.b.one)}
    # it cannot be sold, returned, voided or sent again
    cust = await customer(client, w.one)
    assert "on the way" in (await save(client, w.one, bill(cust, [w.ids[0]]))).text
    await _return(client, w.one, [block(w.dealer, [tagged(w.ids[0])])], status=422)
    assert (await client.delete(f"/api/inventory/{w.ids[0]}", headers=w.one, params={"reason": "Wrongly tagged"})).status_code == 409
    assert "on the way to another branch" in (await post(client, w.one, "", {"to_branch_id": w.b.two, "lines": [piece(w.tags[0])]}, status=422))["message"]
    # two arrive, one stays on the way
    lines = {ln["tag_number"]: ln["id"] for ln in t["lines"]}
    t = await arrive(client, w.other, t, *((lines[x], 0, None) for x in w.tags[:2]))
    assert (t["status"], t["left_pcs"], [ln["status"] for ln in t["lines"]]) == ("in_transit", 1, ["completed", "completed", "in_transit"])
    now = [await _stored(i) for i in w.ids[:3]]
    assert [(p.status, p.branch_id) for p in now] == [("in_stock", w.b.two)] * 2 + [("in_transit", w.b.one)]
    for a, b in zip(before, now):
        assert all(getattr(a, f) == getattr(b, f) for f in ("purchase_value", "gross_wt", "net_wt", "purity_id", "dealer_id", "purchase_item_id",
                                                             "tag_number", "tagged_branch_id", "receipt_number", "gst_cost"))
    # the arrived piece is sold there, at its own cost
    sold = await saved(client, w.other, bill(cust, [w.ids[0]]))
    assert D(sold["items"][0]["purchase_value"]) == before[0].purchase_value
    # nobody receives the same piece twice
    r = await arrive(client, w.other, t, (lines[w.tags[0]], 0, None), status=409)
    assert "nothing of it is on the way" in r["message"]
    t = await arrive(client, w.other, t)
    assert t["status"] == "completed"
    assert await db(lambda s: s.scalar(select(func.count(DealerLedgerEntry.id)))) == ledger + 0


async def test_the_call_back_gives_stock_back_only_after_the_goods_are_seen(client, w):
    t = await send(client, w.one, w.b.two, piece(w.tags[0]), piece(w.tags[1]))
    person = await login(client, w.h, ["stock_transfer:read", "stock_transfer:call_back", "stock_transfer:receive"], w.b.one, w.b.two)
    mine, theirs = at(person.h, w.b.one), at(person.h, w.b.two)
    assert (await arrive(client, mine, t, back=True, status=403))["message"].startswith("Call the goods back first")
    t = await call_back(client, mine, t)
    assert t["status"] == "coming_back" and (await _stored(w.ids[0])).status == "in_transit"
    assert "was called back" in (await arrive(client, theirs, t, status=403))["message"]
    t = await arrive(client, mine, t, (t["lines"][0]["id"], 0, None), back=True)
    assert ((await _stored(w.ids[0])).status, (await _stored(w.ids[1])).status) == ("in_stock", "in_transit")
    # the other one is found at the receiving branch after all: a person who settles differences takes it in there
    t = await arrive(client, w.other, t)
    assert t["status"] == "completed" and (await _stored(w.ids[1])).branch_id == w.b.two
    assert (await call_back(client, w.one, t, status=409))["message"]


async def test_the_same_save_twice_is_one(client, w):
    body = {"to_branch_id": w.b.two, "lines": [piece(w.tags[0])]}
    a, b = await post(client, w.one, "", body, key="k" * 20), await post(client, w.one, "", body, key="k" * 20)
    assert a["id"] == b["id"]
    await post(client, w.one, "", {**body, "remark": "another"}, key="k" * 20, status=409)
    sent = [await dispatch(client, w.one, a, key="d" * 20) for _ in (1, 2)]
    assert sent[0]["transfer_no"] == sent[1]["transfer_no"] and len(sent[1]["events"]) == 1
    rows = [{"line_id": a["lines"][0]["id"]}]
    got = [await post(client, w.other, f"/{a['id']}/receive", {"version": sent[0]["version"], "lines": rows}, key="r" * 20) for _ in (1, 2)]
    assert got[0] == got[1] and [e["kind"] for e in got[1]["events"]] == ["sent", "received"]


async def test_two_transfers_cannot_take_the_same_piece_and_two_people_cannot_receive_it_twice(client, w):
    a, b = await draft(client, w.one, w.b.two, piece(w.tags[0])), await draft(client, w.one, w.b.two, piece(w.tags[0]))
    done = await asyncio.gather(*(client.post(f"{URL}/{t['id']}/dispatch", headers={**w.one, "Idempotency-Key": f"race-dispatch-{t['id']}"},
                                              json={"version": 1}) for t in (a, b)))
    assert sorted(r.status_code for r in done) in ([200, 409], [200, 422])
    t = next(r.json() for r in done if r.status_code == 200)
    rows = {"version": t["version"], "lines": [{"line_id": t["lines"][0]["id"]}]}
    done = await asyncio.gather(*(client.post(f"{URL}/{t['id']}/receive", headers={**w.other, "Idempotency-Key": f"race-receive-{t['id']}-{n}"},
                                              json=rows) for n in (1, 2)))
    assert sorted(r.status_code for r in done) == [200, 409]


# ------------------------------------------------------------------ what the form offers
async def test_the_form_offers_only_what_is_here_and_free(client, w):
    async def offered(h, kind, q="", status=200):
        r = await client.get("/api/stock-transfers/goods", headers=h, params={"kind": kind, "q": q})
        assert r.status_code == status, r.text
        return r.json()
    no = w.p["receipt_no"]
    assert [(x["tag_number"], x["weight"]) for x in await offered(w.one, "piece", w.tags[0])] == [(w.tags[0], "10.000")]
    assert [(x["purchase_item_id"], x["pieces"], x["weight"], x["needs_value"]) for x in await offered(w.one, "untagged", no)] == [(w.line, 6, "60.000", False)]
    assert "No posted purchase" in (await offered(w.other, "untagged", no, 422))["message"]
    await offered(w.other, "piece", w.tags[0], 422)
    _, [x] = await _exchange_bill(client, w.one, w.c, [exchange_row()])
    o = await repair(client, w, approx_wt=None)
    await fill_metal(w.b.one, "25.5")
    assert x in [i["old_silver_item_id"] for i in await offered(w.one, "old_silver")]
    assert [(i["needs_value"], i["purchase_ref"]) for i in await offered(w.one, "repair") if i["order_id"] == o["id"]] == [(True, o["order_no"])]
    assert [i["weight"] for i in await offered(w.one, "metal")] == ["25.500"]
    t = await send(client, w.one, w.b.two, piece(w.tags[0]), loose(w.line, 4, 40), silver("25.5"), {"kind": "old_silver", "old_silver_item_id": x},
                   {"kind": "repair", "order_id": o["id"], "value": "900"})
    assert "on the way to another branch" in (await offered(w.one, "piece", w.tags[0], 422))["message"]
    assert [(i["pieces"], i["weight"]) for i in await offered(w.one, "untagged", no)] == [(2, "20.000")]
    assert x not in [i["old_silver_item_id"] for i in await offered(w.one, "old_silver")] and not await offered(w.one, "metal")
    assert o["id"] not in [i["order_id"] for i in await offered(w.one, "repair")]
    await arrive(client, w.other, t)
    assert [(i["pieces"], i["weight"]) for i in await offered(w.other, "untagged", no)] == [(4, "40.000")]
    assert x in [i["old_silver_item_id"] for i in await offered(w.other, "old_silver")]
    assert o["id"] in [i["order_id"] for i in await offered(w.other, "repair")]


# ------------------------------------------------------------------ untagged goods
async def test_both_branches_tag_the_goods_of_one_line(client, w):
    """The table of the approved design, with 10 pieces."""
    assert await untagged_at(client, w.h, w.b.one, w.p) == (6, 60)
    t = await send(client, w.one, w.b.two, loose(w.line, 4, 40))
    assert await untagged_at(client, w.h, w.b.one, w.p) == (2, 20)
    # not there yet: nothing to tag, and Main cannot tag what it sent
    body = lambda n: _body(w.p, [{"gross_wt": "10", "sale_mc": "10"}] * n)  # noqa: E731
    assert (await _tag(client, w.other, body(1))).status_code in (404, 409)
    assert (await _tag(client, w.one, body(3))).status_code in (409, 422)
    t = await arrive(client, w.other, t, (t["lines"][0]["id"], 3, 30))
    assert await untagged_at(client, w.h, w.b.two, w.p) == (3, 30)
    r = await _tag(client, w.other, body(2))
    assert r.status_code == 201, r.text
    new = await _stored(r.json()["created"][0]["id"])
    assert (new.branch_id, new.tagged_branch_id, new.purchase_value, new.dealer_id) == (w.b.two, w.b.two, (await _stored(w.ids[0])).purchase_value,
                                                                                        w.dealer)
    assert (await _tag(client, w.other, body(2))).status_code in (409, 422)
    assert await untagged_at(client, w.h, w.b.two, w.p) == (1, 10) and await untagged_at(client, w.h, w.b.one, w.p) == (2, 20)
    # it is offered for tagging there, with what is there
    r = await client.get("/api/inventory/receipt-suggestions", headers=w.other, params={"q": w.p["receipt_no"]})
    assert w.p["receipt_no"] in r.text
    # a tagged piece moves back; it can be voided only where it was tagged
    back = await arrive(client, w.one, await send(client, w.other, w.b.one, piece(new.tag_number)))
    assert back["status"] == "completed"
    r = await client.delete(f"/api/inventory/{new.id}", headers=w.one, params={"reason": "Wrongly tagged"})
    assert r.status_code == 409 and "tagged at Second" in r.text
    await arrive(client, w.other, await send(client, w.one, w.b.two, piece(new.tag_number)))
    assert (await client.delete(f"/api/inventory/{new.id}", headers=w.other, params={"reason": "Wrongly tagged"})).status_code == 204
    assert await untagged_at(client, w.h, w.b.two, w.p) == (2, 20)
    # untagged goods are returned to the dealer from the branch that holds them, never more than it holds
    await _return(client, w.other, [block(w.dealer, [untagged(w.line, 3, "30")])], status=422)
    await _return(client, w.other, [block(w.dealer, [untagged(w.line, 1, "10")])])
    assert await untagged_at(client, w.h, w.b.two, w.p) == (1, 10) and await untagged_at(client, w.h, w.b.one, w.p) == (2, 20)


async def test_goods_still_to_tag_are_the_same_line_by_line_and_added_up_by_the_database(client, w):
    """The Stock report adds up the lines that never left their branch in one request; ``line_use`` is the rule."""
    from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
    from app.modules.transfers import balances
    from app.modules.transfers.models import StockTransferLine

    async def both(s, branch):
        sent = select(StockTransferLine.purchase_item_id).where(StockTransferLine.purchase_item_id.is_not(None))
        lines = list((await s.execute(select(PurchaseItem).join(Purchase, PurchaseItem.purchase_id == Purchase.id).where(
            Purchase.is_deleted.is_(False), Purchase.status == STATUS_POSTED, PurchaseItem.is_deleted.is_(False),
            PurchaseItem.id.not_in(sent)))).scalars())
        use = (await balances.line_use(s, lines, branch_id=branch)).values()
        by_line = sum(max(u.pending_qty, 0) for u in use), sum((max(u.pending_g, D(0)) for u in use), D(0))
        added_up = await balances.pending_never_sent(s, [branch])
        assert added_up == by_line
        return added_up

    async def now():
        return await db(lambda s: both(s, w.b.one)), await db(lambda s: both(s, w.b.two))
    (qty, grams), second = await now()                                                   # 4 of 10 pieces, 40 of 100 g are tagged
    await _return(client, w.one, [block(w.dealer, [untagged(w.line, 2, "20.005")])])     # some of the rest goes back to the dealer
    assert await now() == ((qty - 2, grams - D("20.005")), second)
    p = await _purchase(client, w.one, w.c, w.dealer, [piece_line(w.c, pcs=4, rate="250"), gm_line(w.c, pcs=3, gross="30.001")])
    assert await now() == ((qty + 5, grams + D("9.996")), second)                        # goods bought by the piece have no weight to tag
    await _tag_gm(client, w.one, p, ["10", "10", "10.001"], idx=1)
    assert await now() == ((qty + 2, grams - D("20.005")), second)                       # tagged completely
    await send(client, w.one, w.b.two, loose(w.line, 1, "10"))
    assert await now() == ((qty - 2, grams - D("60")), second)                           # a line that was sent is counted by itself


async def test_two_branches_tag_at_the_same_moment(client, w):
    await arrive(client, w.other, await send(client, w.one, w.b.two, loose(w.line, 3, 30)))
    body = _body(w.p, [{"gross_wt": "10", "sale_mc": "10"}] * 3)
    done = await asyncio.gather(*(_tag(client, h, body) for h in (w.one, w.other, w.one, w.other)))
    assert sorted(r.status_code for r in done)[:2] == [201, 201] and all(r.status_code >= 409 for r in done if r.status_code != 201)
    assert {(await _stored(r.json()["created"][0]["id"])).branch_id for r in done if r.status_code == 201} == {w.b.one, w.b.two}


@pytest.mark.parametrize("pieces,grams,word", [(7, 70, "only 6"), (4, "60", "no weight"), (6, "50", "no piece"), (4, 0, "gross weight")])
async def test_pieces_without_weight_or_weight_without_pieces_cannot_be_sent(client, w, pieces, grams, word):
    r = await post(client, w.one, "", {"to_branch_id": w.b.two, "lines": [loose(w.line, pieces, grams)]}, status=422)
    assert word in r["message"].replace("\n", " "), r


async def test_goods_bought_by_the_piece_move_by_number_and_need_a_value(client, w):
    p = await _purchase(client, w.one, w.c, w.dealer, [piece_line(w.c, pcs=4, rate="250")])
    line = p["items"][0]["id"]
    assert "value of one piece" in (await post(client, w.one, "", {"to_branch_id": w.b.two, "lines": [loose(line, 3)]}, status=422))["message"]
    t = await send(client, w.one, w.b.two, loose(line, 3, value="400"))
    assert (t["lines"][0]["challan_value"], t["lines"][0]["sent_wt"]) == ("1200.00", "0.000")
    t = await arrive(client, w.other, t, (t["lines"][0]["id"], 2, None))
    assert (await untagged_at(client, w.h, w.b.two, p))[0] == 2 and (await untagged_at(client, w.h, w.b.one, p))[0] == 1
    assert "only 1 are on the way" in (await arrive(client, w.other, t, (t["lines"][0]["id"], 2, None), status=409))["message"]
    t = await settle(client, w.one, t, "write-off")
    assert (t["status"], t["events"][-1]["cost_value"]) == ("completed", "250.00")


# ------------------------------------------------------------------ the scales (S1)
@pytest.mark.parametrize("sent,limit", [("10", "0.050"), ("50", "0.050"), ("300", "0.300"), ("5000", "1.000")])
async def test_the_limit_of_the_scales(sent, limit):
    assert service.allowed(D(sent)) == D(limit)


async def test_less_weight_stays_on_the_way_until_it_is_accepted_or_written_off(client, w):
    t = await send(client, w.one, w.b.two, loose(w.line, 4, 40))
    line = t["lines"][0]["id"]
    assert "stay on the way without any weight" in (await arrive(client, w.other, t, (line, 3, 40), status=422))["message"]
    t = await arrive(client, w.other, t, (line, 4, "39.960"))
    ln = t["lines"][0]
    assert (t["status"], ln["received_wt"], ln["left_pcs"], ln["left_wt"], ln["can_accept_difference"]) == ("in_transit", "39.960", 0, "0.040", True)
    assert await untagged_at(client, w.h, w.b.two, w.p) == (4, D("39.960"))
    cost = await pl(client, w.one)
    t = await settle(client, w.one, t, "difference")
    assert (t["status"], t["lines"][0]["difference_wt"], t["events"][-1]["reason"]) == ("completed", "0.040", REASON)
    assert (await pl(client, w.one))["transfer_loss"] == cost["transfer_loss"]                 # no loss is booked
    # more than the limit is no difference of the scales: it is found, or lost
    t = await send(client, w.one, w.b.two, loose(w.line, 2, 20))
    t = await arrive(client, w.other, t, (t["lines"][0]["id"], 2, "19.900"))
    assert "Only a difference of up to 0.050 g" in (await settle(client, w.one, t, "difference", status=409))["message"]
    t = await settle(client, w.one, t, "write-off")
    assert t["status"] == "completed" and D(t["events"][-1]["cost_value"]) == D("9.30")        # 0.1 g of a line of 100 g for 9,300


async def test_more_weight_is_never_stock(client, w):
    t = await send(client, w.one, w.b.two, loose(w.line, 4, 40))
    line = t["lines"][0]["id"]
    assert "call the goods back" in (await arrive(client, w.other, t, (line, 4, "40.051"), status=409))["message"]
    assert "5 pieces were counted" in (await arrive(client, w.other, t, (line, 5, 40), status=409))["message"]
    t = await arrive(client, w.other, t, (line, 4, "40.050"))
    assert (t["status"], t["lines"][0]["received_wt"]) == ("completed", "40.000")
    assert [(e["kind"], e["weight"], e["measured_wt"]) for e in t["events"][1:]] == [
        ("received", "40.000", "40.050"), ("surplus", "0.050", "40.050")]
    assert await untagged_at(client, w.h, w.b.two, w.p) == (4, 40)


async def test_pure_silver_moves_in_grams(client, w):
    """The example of the approved design."""
    await fill_metal(w.b.one, "500"), await fill_metal(w.b.two, "0")
    try:
        assert "only 500.000 g" in (await post(client, w.one, "", {"to_branch_id": w.b.two, "lines": [silver("500.001")]}, status=422))["message"]
        t = await send(client, w.one, w.b.two, silver(100))
        assert (await in_metal(w.b.one), await in_metal(w.b.two), t["left_wt"]) == (400, 0, "100.000")
        t = await arrive(client, w.other, t, (t["lines"][0]["id"], 0, "99.950"))
        assert (await in_metal(w.b.two), t["left_wt"], t["status"]) == (D("99.950"), "0.050", "in_transit")
        t = await settle(client, w.one, t, "difference")
        assert (await in_metal(w.b.one), await in_metal(w.b.two), t["status"]) == (400, D("99.950"), "completed")
        t = await arrive(client, w.one, await call_back(client, w.one, await send(client, w.one, w.b.two, silver(50))), back=True)
        assert (await in_metal(w.b.one), t["status"]) == (400, "completed")
        t = await settle(client, w.one, await send(client, w.one, w.b.two, silver(5)), "write-off")
        assert t["events"][-1]["cost_value"] is None and await in_metal(w.b.one) == 395
    finally:
        await fill_metal(w.b.one, "0"), await fill_metal(w.b.two, "0")


# ------------------------------------------------------------------ losses
async def test_a_loss_costs_once_at_the_sending_branch_and_can_be_taken_back(client, w):
    p = await _stored(w.ids[0])
    before = await pl(client, w.one)
    t = await send(client, w.one, w.b.two, piece(w.tags[0]), loose(w.line, 2, 20))
    t = await settle(client, w.other, t, "write-off")
    assert t["status"] == "completed" and (await _stored(w.ids[0])).status == "lost"
    costs = [D(e["cost_value"]) for e in t["events"] if e["kind"] == "written_off"]
    assert costs == [p.purchase_value, 2 * p.purchase_value]
    after = await pl(client, w.one)
    assert D(after["transfer_loss"]) - D(before["transfer_loss"]) == sum(costs) == D(before["net_profit"]) - D(after["net_profit"])
    assert (await pl(client, w.other))["transfer_loss"] == before["transfer_loss"] or D((await pl(client, w.other))["transfer_loss"]) == 0
    await settle(client, w.one, t, "write-off", status=409)                                     # never twice
    # the lost goods cannot be tagged, and the rest of the line keeps its cost
    assert await untagged_at(client, w.h, w.b.one, w.p) == (4, 40)
    # found: on the way again, not in stock, until a branch takes them in
    t = await settle(client, w.one, t, "found")
    assert t["status"] == "in_transit" and (await _stored(w.ids[0])).status == "in_transit"
    assert (await pl(client, w.one))["transfer_loss"] == before["transfer_loss"]
    assert await untagged_at(client, w.h, w.b.one, w.p) == (4, 40)
    t = await arrive(client, w.other, t)
    assert t["status"] == "completed" and (await _stored(w.ids[0])).branch_id == w.b.two
    assert await untagged_at(client, w.h, w.b.two, w.p) == (2, 20)


async def test_all_costs_of_a_line_add_up_when_some_of_it_was_lost(client, w):
    t = await settle(client, w.one, await send(client, w.one, w.b.two, loose(w.line, 1, "10.003")), "write-off")
    lost = D(t["events"][-1]["cost_value"])
    ids = await _tag_gm(client, w.one, w.p, ["9.999", "9.999", "9.999", "10", "10"])
    pieces = [(await _stored(i)).purchase_value for i in (*w.ids, *ids)]
    assert sum(pieces) + lost == D(w.p["items"][0]["sub_total"])


async def test_a_lost_piece_kept_for_an_order_frees_the_order(client, w):
    o = await order(client, w.one, w.c)
    r = await order_post(client, w.one, f"/{o['id']}/link", {"order_item_id": o["items"][0]["id"], "tag_number": w.tags[0]})
    assert r.status_code in (200, 201), r.text
    t = await send(client, w.one, w.b.two, piece(w.tags[0]))
    seen = (await client.get(f"/api/orders/{o['id']}", headers=w.one)).json()
    assert w.tags[0] in str(seen)                                                                # it travels with its reservation
    await settle(client, w.one, t, "write-off")
    seen = (await client.get(f"/api/orders/{o['id']}", headers=w.one)).json()
    assert seen["status"] == "in_progress" and "piece_lost" in str(seen)


# ------------------------------------------------------------------ the purchase behind the goods
async def test_an_amendment_reaches_a_piece_on_the_way_and_never_goes_below_what_was_sent(client, w):
    from tests.test_purchase_returns import _amend_purchase_raw
    t = await send(client, w.one, w.b.two, piece(w.tags[0]), loose(w.line, 4, 40))
    d = (await client.get(f"/api/purchases/{w.p['id']}", headers=w.one)).json()
    old = (await _stored(w.ids[0])).purchase_value
    d["items"][0]["rate_per_gram"] = "110"
    r = await _amend_purchase_raw(client, w.one, d)
    assert r.status_code == 200, r.text
    assert (await _stored(w.ids[0])).purchase_value == (await _stored(w.ids[1])).purchase_value > old
    d = r.json()
    d["items"][0]["pcs"], d["items"][0]["gross_wt"] = 7, "70"
    d["items"][0]["net_wt"] = "0"
    r = await _amend_purchase_raw(client, w.one, d)
    assert r.status_code == 409 and "cannot be less than 8 piece(s), 80.000 g" in r.text, r.text
    assert [ln["cost_as_sent"] for ln in t["lines"]][0] == str(old)                              # the paper keeps the figures of its day


async def test_a_purchase_is_cancelled_only_when_everything_is_back(client, w):
    async def cancelled():
        return await client.post(f"/api/purchases/{w.p['id']}/cancel", headers=w.one, json={"reason": "Entered by mistake"})
    t = await send(client, w.one, w.b.two, piece(w.tags[0]), loose(w.line, 4, 40))
    r = await cancelled()
    assert r.status_code == 409 and "4 piece(s), 40.000 g on the way" in r.text and f"{w.tags[0]}: on the way" in r.text, r.text
    t = await arrive(client, w.other, t)
    r = await cancelled()
    assert r.status_code == 409 and "at Second" in r.text
    await arrive(client, w.one, await send(client, w.other, w.b.one, piece(w.tags[0]), loose(w.line, 4, 40)))
    assert (await cancelled()).status_code == 200


# ------------------------------------------------------------------ old silver and repair items
async def test_old_silver_moves_whole_and_is_processed_where_it_is(client, w):
    b, [x, y] = await _exchange_bill(client, w.one, w.c, [exchange_row(), exchange_row(gross_wt="5", less_wt="0")])
    t = await send(client, w.one, w.b.two, {"kind": "old_silver", "old_silver_item_id": x}, {"kind": "old_silver", "old_silver_item_id": y})
    await _entry(client, w.one, "melting", [x], status=422)
    r = await cancel(client, w.one, b["id"], settlement="refund", items_returned=True, old_silver_returned=True)
    assert r.status_code == 409 and "on the way to another branch" in r.text, r.text
    t = await arrive(client, w.other, t, (t["lines"][0]["id"], 0, t["lines"][0]["sent_wt"]))
    await _entry(client, w.one, "melting", [x], status=422)
    assert (await _entry(client, w.other, "melting", [x]))["status"] == "pending"
    before = await pl(client, w.one)
    t = await settle(client, w.one, t, "write-off", t["lines"][1]["id"])
    assert D((await pl(client, w.one))["transfer_loss"]) - D(before["transfer_loss"]) == D(t["lines"][1]["cost_as_sent"]) > 0


async def repair(client, w, **kw):
    return await order(client, w.one, w.c, items=[await item(w.c, description="Anklet clasp", qty=1, estimate="1000", **kw)], advance="300",
                       order_type="repair")


async def test_a_repair_item_is_the_customers_and_never_a_loss_of_stock(client, w):
    o = await repair(client, w, approx_wt=None)
    line = {"kind": "repair", "order_id": o["id"]}
    assert "value of the item" in (await post(client, w.one, "", {"to_branch_id": w.b.two, "lines": [line]}, status=422))["message"]
    t = await send(client, w.one, w.b.two, {**line, "value": "2500"})
    paper = (await client.get(f"{URL}/{t['id']}/challan", headers=w.other)).json()["challan"]
    assert paper["lines"][0]["owner"] == o["customer_name"] and "property of that customer" in str(paper["notes"])
    r = await bill_repair(client, w.one, o)
    assert r.status_code == 409 and "on the way between two branches" in r.text, r.text
    assert "belongs to the customer" in (await settle(client, w.one, t, "write-off", status=409))["message"]
    before = await pl(client, w.one)
    body = {"version": t["version"], "line_id": t["lines"][0]["id"]}
    await post(client, w.one, f"/{t['id']}/settle-repair", body, status=422)                     # neither paid nor explained
    t = await post(client, w.one, f"/{t['id']}/settle-repair", {**body, "compensation": {"amount": "2000", "mode": "Cash"}})
    assert t["status"] == "completed"
    more = {"version": t["version"], "line_id": body["line_id"], "compensation": {"amount": "500", "mode": "UPI"}}
    t = await post(client, w.one, f"/{t['id']}/settle-repair", more)
    after = await pl(client, w.one)
    assert D(after["expenses"]) - D(before["expenses"]) == 2500 and after["transfer_loss"] == before["transfer_loss"]
    assert {"category": "Customer compensation", "amount": "2500.00"} in [
        {**x, "amount": str(D(x["amount"]) - sum(D(y["amount"]) for y in before["expenses_by_category"] if y["category"] == x["category"]))}
        for x in after["expenses_by_category"]]
    assert (await bill_repair(client, w.one, o)).status_code == 409
    # cancelling one payment keeps it settled, cancelling both opens it again
    paid = [e["expense_id"] for e in t["events"] if e["expense_id"]]
    for n, i in enumerate(paid):
        x = (await client.get(f"/api/expenses/{i}", headers=w.one)).json()
        r = await client.post(f"/api/expenses/{i}/cancel", headers=w.one, json={"version": x["version"], "reason": "Paid by mistake"})
        assert r.status_code == 200, r.text
        t = (await client.get(f"{URL}/{t['id']}", headers=w.one)).json()
        assert t["status"] == ("completed" if n == 0 else "in_transit")
    assert (await pl(client, w.one))["expenses"] == before["expenses"]
    t = await arrive(client, w.other, t)
    r = await bill_repair(client, w.one, o)
    assert r.status_code == 409 and "is at Second" in r.text
    await arrive(client, w.one, await send(client, w.other, w.b.one, {**line, "value": "2500"}))
    assert (await bill_repair(client, w.one, o)).status_code == 201


async def test_a_lost_repair_item_without_compensation_needs_a_reason_and_the_order_can_be_cancelled(client, w):
    o = await repair(client, w, approx_wt="12.5")
    t = await send(client, w.one, w.b.two, {"kind": "repair", "order_id": o["id"]})
    assert t["lines"][0]["challan_value"] == "1250.00"
    r = await order_post(client, w.one, f"/{o['id']}/cancel", {"reason": "Customer asked", "settlement": "credit"})
    assert r.status_code == 409 and "on the way" in r.text
    t = await post(client, w.one, f"/{t['id']}/settle-repair", {"version": t["version"], "line_id": t["lines"][0]["id"], "reason": REASON})
    assert t["status"] == "completed"
    t = await settle(client, w.one, t, "found")
    assert t["status"] == "in_transit"
    t = await post(client, w.one, f"/{t['id']}/settle-repair", {"version": t["version"], "line_id": t["lines"][0]["id"], "reason": REASON})
    r = await order_post(client, w.one, f"/{o['id']}/cancel", {"reason": "Customer asked", "settlement": "credit"})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ paper, requests, people
async def test_the_challan_never_changes_and_has_no_cost(client, w):
    t = await send(client, w.one, w.b.two, piece(w.tags[0]), loose(w.line, 2, 20), vehicle_no="TS09AB1234", remark="For the weekend")
    paper = (await client.get(f"{URL}/{t['id']}/challan", headers=w.one)).json()["challan"]
    assert (paper["title"], paper["number"], paper["totals"]["pieces"], len(paper["number"]) <= 16) == ("Delivery Challan", t["transfer_no"], 3, True)
    # the piece: 10 g x 92.5 % x 100 + Sale MC 10 per gram; the 20 g untagged: their pure weight x 100 + 10 of the 50 making charge
    assert [ln["value"] for ln in paper["lines"]] == ["1025.00", "1860.00"] and "not a sale" in paper["notes"][0]
    assert paper["value_rule"] == 2 and "sale value" in paper["notes"][2]
    text_ = str(paper).lower()
    assert "cost" not in text_ and "dealer" not in text_
    await arrive(client, w.other, t)
    assert (await client.get(f"{URL}/{t['id']}/challan", headers=w.other)).json()["challan"] == paper
    for change in ("UPDATE stock_transfers SET transfer_no='X' WHERE id=:i", "UPDATE stock_transfer_lines SET sent_pcs=9 WHERE transfer_id=:i",
                   "UPDATE stock_transfer_lines SET cost_as_sent=1 WHERE transfer_id=:i", "DELETE FROM stock_transfer_events WHERE transfer_id=:i",
                   "UPDATE stock_transfer_events SET pieces=9 WHERE transfer_id=:i"):
        with pytest.raises(Exception):
            async with engine.begin() as c:
                await c.execute(text(change), {"i": t["id"]})


async def _value(client, w, *lines) -> list[str]:
    """The challan value of each line of a draft: what sending it now would print."""
    return [ln["challan_value"] for ln in (await draft(client, w.one, w.b.two, *lines))["lines"]]


async def test_a_tagged_piece_has_the_value_the_sales_screen_gives_it(client, w):
    from app.modules.inventory.models import Product

    async def change(pid, **kw):
        await db(lambda s: s.execute(update(Product).where(Product.id == pid).values(**kw)))
    cust = await customer(client, w.one)
    for twin, kw in zip(w.ids[1:], ({"sale_wastage": D("5"), "sale_wastage_type": "%"}, {"sale_wastage": D("0"), "sale_mc": D("500"), "sale_mc_type": "/pcs"}, {"sale_price": D("1234.50")})):
        for i in (w.ids[0], twin):
            await change(i, **kw)
        [value] = await _value(client, w, piece(w.tags[0]))
        sold = await saved(client, w.one, bill(cust, [twin], silver_rate=str(RATE)))
        assert value == sold["items"][0]["sale_value"], kw
    assert value == "1234.50"
    await change(w.ids[0], sale_price=None, purity_id=None)
    r = await post(client, w.one, "", {"to_branch_id": w.b.two, "lines": [piece(w.tags[0])]}, status=422)
    assert "The challan needs its Sale Value" in r["message"] and w.tags[0] in r["message"]


async def test_untagged_goods_have_the_value_of_their_purchase(client, w, monkeypatch):
    """The owner's example: 100 g, 60 % + 5 % wastage, making charge 10 per gram, 155.60 per gram."""
    async def rate(session, day):
        return D("155.60")
    monkeypatch.setattr(service, "today_rate", rate)
    p = await _purchase(client, w.one, w.c, w.dealer, [
        gm_line(w.c, pcs=10, gross="100", purity="60", calc_type="Wastage", touch_pct="0", wastage="5", wst_type="%", mc="10", mc_units="gm"),
        gm_line(w.c, pcs=10, gross="100", purity="60", calc_type="Touch in %", touch_pct="65", mc="0")])
    a, b = (ln["id"] for ln in p["items"])
    assert await _value(client, w, loose(a, 10, 100), loose(b, 10, 100)) == ["11114.00", "10114.00"]
    assert await _value(client, w, loose(a, 5, 50)) == ["5557.00"]


async def test_the_form_suggests_the_purchases_with_goods_in_this_branch(client, w):
    no = w.p["receipt_no"]

    async def found(h, q=no):
        r = await client.get(f"{URL}/purchases", headers=h, params={"q": q})
        assert r.status_code == 200, r.text
        return {x["receipt_no"]: (x["pieces"], x["weight"]) for x in r.json()}
    assert (await found(w.one))[no] == (6, "60.000") and (await found(w.one, no[2:].lower()))[no] == (6, "60.000")
    assert 1 <= len(await found(w.one, "")) <= 10                                               # nothing typed: the latest ones
    assert no not in await found(w.other) and await found(w.one, "no such purchase") == {}
    t = await send(client, w.one, w.b.two, loose(w.line, 4, 40))
    assert (await found(w.one))[no] == (2, "20.000") and no not in await found(w.other)
    await arrive(client, w.other, t)
    assert (await found(w.other))[no] == (4, "40.000")
    await send(client, w.one, w.b.two, loose(w.line, 2, 20))
    assert no not in await found(w.one)                                                          # nothing is left here
    reader = await login(client, w.h, ["stock_transfer:read"], w.b.one)
    assert (await client.get(f"{URL}/purchases", headers=reader.h)).status_code == 403


async def test_goods_without_weight_need_no_rate_and_keep_their_cost(client, w, monkeypatch):
    async def none(session, day):
        return None
    monkeypatch.setattr(service, "today_rate", none)
    p = await _purchase(client, w.one, w.c, w.dealer, [piece_line(w.c, pcs=4, rate="250")])
    t = await send(client, w.one, w.b.two, loose(p["items"][0]["id"], 2, value="300"))
    assert [(ln["challan_value"], ln["cost_as_sent"]) for ln in t["lines"]] == [("600.00", "500.00")]


async def test_no_rate_no_challan(client, w, monkeypatch):
    async def none(session, day):
        return None
    monkeypatch.setattr(service, "today_rate", none)
    d = await draft(client, w.one, w.b.two, piece(w.tags[0]))
    assert "No 99.9 silver rate" in (await dispatch(client, w.one, d, status=422))["message"]
    assert (await _stored(w.ids[0])).status == "in_stock"


async def test_a_request_is_answered_by_the_other_branch(client, w):
    t = await post(client, w.other, "/requests", {"from_branch_id": w.b.one, "note": "Ten anklets, please"})
    assert (t["status"], t["from_branch"], t["to_branch"]) == ("requested", "Manikonda", "Second")

    async def tabs(h):
        out = {}
        for tab in ("to_send", "to_receive", "on_the_way"):
            got = (await client.get(URL, headers=h, params={"tab": tab, "page_size": 200})).json()
            out[tab] = t["id"] in [x["id"] for x in got["items"]]
        return [k for k, there in out.items() if there]

    async def number(h):
        return (await client.get(f"{URL}/waiting", headers=h)).json()["to_receive"]
    # it is to receive for the branch that asked, and to send for the other; only goods that were sent are counted
    waiting_there = await number(w.other)
    assert (await tabs(w.one), await tabs(w.other)) == (["to_send"], ["to_receive"])
    r = await client.put(f"{URL}/{t['id']}", headers=w.one, json={"version": 1, "to_branch_id": w.b.two, "lines": [piece(w.tags[0])]})
    assert r.status_code == 200 and r.json()["status"] == "draft", r.text
    r = await client.put(f"{URL}/{t['id']}", headers=w.one, json={"version": 2, "to_branch_id": w.b.two, "lines": [piece(w.tags[1])]})
    d = r.json()
    assert [ln["tag_number"] for ln in d["lines"]] == [w.tags[1]]
    assert (await tabs(w.one), await tabs(w.other)) == (["to_send"], ["to_receive"]) and await number(w.other) == waiting_there
    await arrive(client, w.other, d, status=409)                                                 # nothing was sent yet
    await post(client, w.other, f"/{t['id']}/cancel", {"version": d["version"], "reason": REASON}, status=409)
    await dispatch(client, w.one, t, status=409)                                                 # an old screen
    d = await dispatch(client, w.one, d)
    assert (await tabs(w.one), await tabs(w.other)) == (["on_the_way"], ["to_receive"]) and await number(w.other) == waiting_there + 1
    await post(client, w.one, f"/{t['id']}/cancel", {"version": d["version"], "reason": REASON}, status=409)
    counts = (await client.get(f"{URL}/waiting", headers=w.other)).json()
    assert counts["to_receive"] >= 1 and [b["name"] for b in counts["branches"]] == ["Manikonda", "Second"]


async def test_who_may_do_what_and_who_sees_it(client, w):
    t = await send(client, w.one, w.b.two, piece(w.tags[0]))
    reader = await login(client, w.h, ["stock_transfer:read", "stock_transfer:receive"], w.b.two)
    seen = (await client.get(f"{URL}/{t['id']}", headers=reader.h)).json()
    assert seen["lines"][0]["cost_as_sent"] is None and t["lines"][0]["cost_as_sent"] is not None
    for path in ("write-off", "difference", "found"):
        await settle(client, reader.h, t, path, status=403)
    await call_back(client, reader.h, t, status=403)
    assert (await client.get(f"{URL}/check", headers=reader.h)).status_code == 403
    await post(client, reader.h, "", {"to_branch_id": w.b.one, "lines": [piece(w.tags[0])]}, status=403)
    assert (await arrive(client, w.one, t, status=409))["message"].startswith("Only the receiving branch")
    assert (await arrive(client, reader.h, t))["status"] == "completed"


async def test_the_comparison_names_what_is_wrong(client, w):
    t = await send(client, w.one, w.b.two, piece(w.tags[0]))
    await db(lambda s: s.execute(update(Product).where(Product.id == w.ids[0]).values(status="in_stock")))
    found = await problems(client, w.one)
    assert [x for x in found if w.tags[0] in x["problem"] or x["check"] == "State"], found
    await db(lambda s: s.execute(update(Product).where(Product.id == w.ids[0]).values(status="in_transit")))
    await arrive(client, w.other, t)


async def test_a_branch_with_goods_on_the_way_is_not_closed(client, w):
    from app.modules.branches import manage
    from app.modules.branches.models import Branch
    t = await send(client, w.one, w.b.two, piece(w.tags[0]))
    left = await db(lambda s: _blockers(s, manage, Branch, w.b.two), w.b.one)
    assert any("transfer" in x for x in left), left
    await arrive(client, w.other, t)


async def _blockers(s, manage, model, branch_id):
    return await manage.blockers(s, await s.get(model, branch_id))
