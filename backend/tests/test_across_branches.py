"""Work across branches (ERP-DEV-099, checkpoint 6): the sale stays with its bill's branch, the money with the branch that took it,
the goods with the branch that holds them. One test for each row of the approved table; limited coupons and the refusals of goods
of another branch are in test_branch_guard.py, the drawer of each branch in test_cash_book.py."""
import asyncio
import uuid
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.audit.models import AuditLog
from app.modules.customers.ledger import CustomerLedgerEntry
from app.modules.dealers.ledger import DealerLedgerEntry
from app.modules.inventory.models import Product
from app.modules.metal_stock.models import ShopMetalStock
from app.modules.orders.models import ProductOrderPayment
from app.modules.sales.models import Sale, SalePayment
from app.modules.schemes.models import SchemePayment
from app.modules.transfers import service as transfers
from tests._branches import at, db, login, two  # noqa: F401
from tests._transfers import arrive, piece, send
from tests.test_dealer_ledger import _dealer
from tests.test_dealer_transactions import _save as dealer_entry
from tests.test_dealer_transactions import cash as paid
from tests.test_dealer_transactions import metal, opening
from tests.test_product_orders import cash, get, ok, order, post as order_post, ready
from tests.test_purchase_returns import _purchase, _return, _tag_gm, block, tagged
from tests.test_purchase_transaction_type import _ctx, _h, gm_line
from tests.test_repair_orders import bill_repair, repair
from tests.test_sales import balance, bill, cancel, customer, save, saved, weight_pieces
from tests.test_sales_stage4 import collect, unpaid_bill
from tests.test_savings_scheme import chit, pay
from tests.test_savings_scheme_redemption import closed, ring, scheme_bill

pytestmark = pytest.mark.asyncio
STAFF = ["sale:collect", "sale:read", "sale:create", "customer:read", "order:read", "order:update", "order:cancel", "inventory:read"]


@pytest_asyncio.fixture
async def w(client, admin_token, two, monkeypatch):  # noqa: F811
    async def rate(session, day):
        return D("100")
    monkeypatch.setattr(transfers, "today_rate", rate)
    h = _h(admin_token)
    yield SimpleNamespace(h=h, one=at(h, two.one), other=at(h, two.two), b=two)


async def rows(model, *where):
    return (await db(lambda s: s.execute(select(model).where(*where).order_by(model.id)))).unique().scalars().all()


async def tag_of(pid) -> str:
    return await db(lambda s: s.scalar(select(Product.tag_number).where(Product.id == pid)))


# ------------------------------------------------------------------ a bill's balance
async def test_any_branch_collects_and_sees_only_what_it_needs(client, w):
    s, ids, cust, _ = await unpaid_bill(client, w.one)
    due = D(s["amount_due"])
    staff = await login(client, w.h, STAFF, w.b.two)
    assert (await client.get(f"/api/sales/{s['id']}", headers=staff.h)).status_code == 404
    open_bills = f"/api/sales/customer-balance/{cust}/open-bills"
    (b,) = (await client.get(open_bills, headers=staff.h)).json()
    assert set(b) == {"sale_id", "bill_no", "bill_date", "branch_name", "amount_due", "can_open"}
    assert (b["bill_no"], D(b["amount_due"]), b["can_open"]) == (s["bill_no"], due, False) and b["branch_name"]
    assert (await client.get(open_bills, headers=w.one)).json()[0]["can_open"] is True

    # the goods are handed over where they are
    r = await collect(client, staff.h, s["id"], cash("100"), deliver_product_ids=ids)
    assert r.status_code == 409 and "Only money can be collected here" in r.text
    r = await collect(client, at(w.h, "all"), s["id"], cash("100"))
    assert r.status_code == 422 and "Choose one branch" in r.text
    key = uuid.uuid4().hex
    r = await collect(client, staff.h, s["id"], cash("100"), key)
    assert r.status_code == 200, r.text
    paper = r.json()
    assert "items" not in paper and "bill_total" not in paper
    assert (paper["receipt_no"], paper["elsewhere"], paper["bill_branch"]) == (f"{s['bill_no']}/R{paper['event_no']}", True, b["branch_name"])
    assert (D(paper["due_before"]), D(paper["received"]), D(paper["due_after"])) == (due, 100, due - 100)
    again = await collect(client, staff.h, s["id"], cash("100"), key)                             # the same save twice is one
    assert again.json() == paper and again.headers["Idempotent-Replayed"] == "true"
    url = f"/api/sales/{s['id']}/receipts/{paper['event_no']}"
    assert (await client.get(url, headers=staff.h)).json() == paper == (await client.get(url, headers=w.one)).json()

    # money and entry at the collecting branch, the bill where it was; the audit names both
    (p,) = await rows(SalePayment, SalePayment.sale_id == s["id"])
    e = (await rows(CustomerLedgerEntry, CustomerLedgerEntry.source_type == "sale", CustomerLedgerEntry.source_id == s["id"]))[-1]
    assert (p.branch_id, e.branch_id) == (w.b.two, w.b.two)
    assert (await rows(Sale, Sale.id == s["id"]))[0].branch_id == w.b.one
    log = (await rows(AuditLog, AuditLog.entity_type == "sale", AuditLog.entity_id == s["id"], AuditLog.action == "collect"))[-1]
    assert (log.branch_id, log.actor_user_id, log.after["bill_branch"]) == (w.b.two, staff.user_id, b["branch_name"])

    # the balance is one; the bill opens only for people of its branch, also from the entry of the collecting branch
    history = f"/api/sales/customer-balance/{cust}/history"
    mine, full = [(await client.get(history, headers=h)).json() for h in (staff.h, w.one)]
    assert D(mine["balance"]) == D(full["balance"]) == -(due - 100) == await balance(client, w.other, cust)
    assert {x["sale_id"] for x in mine["entries"]} == {None} and {x["sale_id"] for x in full["entries"]} == {s["id"]}
    seen = (await client.get(f"/api/sales/{s['id']}", headers=w.one)).json()
    assert seen["payments"][0]["branch_name"] == "Second" and seen["branch_name"] == b["branch_name"]
    assert [x["several"] for x in (await client.get("/api/branches", headers=staff.h)).json()] == [True]

    third = await login(client, w.h, STAFF, w.b.one)
    other_bill, _, _, _ = await unpaid_bill(client, w.other)
    n = (await collect(client, w.other, other_bill["id"], cash("10"))).json()["payments"][0]["event_no"]
    assert (await client.get(f"/api/sales/{other_bill['id']}/receipts/{n}", headers=third.h)).status_code == 404


async def test_two_branches_cannot_collect_the_same_balance_twice(client, w):
    s, _, cust, _ = await unpaid_bill(client, w.one)
    got = await asyncio.gather(*(collect(client, h, s["id"], cash(s["amount_due"])) for h in (w.one, w.other)))
    assert sorted(r.status_code for r in got) == [200, 409], [r.text for r in got]
    assert await balance(client, w.one, cust) == 0
    assert (await client.get(f"/api/sales/customer-balance/{cust}/open-bills", headers=w.one)).json() == []


async def test_only_the_billing_branch_cancels_or_edits_a_bill(client, w):
    s, ids, cust, _ = await unpaid_bill(client, w.one)
    staff = await login(client, w.h, [*STAFF, "sale:cancel", "sale:edit"], w.b.two)
    for h, status in ((w.other, 409), (staff.h, 404)):                                          # also for the Admin
        assert (await cancel(client, h, s["id"])).status_code == status
        r = await client.post(f"/api/sales/{s['id']}/edit", headers={**h, "Idempotency-Key": uuid.uuid4().hex}, json={})
        assert r.status_code == status, r.text
    assert (await cancel(client, w.one, s["id"])).status_code == 200


# ------------------------------------------------------------------ orders and repairs
async def test_an_order_booked_at_one_branch_is_delivered_at_another(client, w):
    """Worked example 5: 5,000 advance at the booking branch, 18,000 bill at the other, which collects 13,000."""
    c = await _ctx(client, w.one)
    o = await ready(client, w.one, c, advance="5000")
    pid = o["items"][0]["pieces"][0]["product_id"]
    staff = await login(client, w.h, [*STAFF, "sale:cancel"], w.b.two)
    booked = await login(client, w.h, STAFF, w.b.one)
    body = bill(o["customer_id"], [], order_id=o["id"], lines=[{"product_id": pid, "order_price": "18000"}], payments=cash("13000"))
    body.pop("silver_rate")
    url = f"/api/orders/{o['id']}"

    async def others(h):
        r = await client.get("/api/orders", headers=h, params={"from_others": True, "search": o["order_no"]})
        assert r.status_code == 200, r.text
        return [x["id"] for x in r.json()["items"]]
    # before its piece arrived
    assert (await client.get(url, headers=staff.h)).status_code == 404 and await others(staff.h) == []
    assert (await save(client, staff.h, body)).status_code == 404
    ctx = (await client.get(f"{url}/delivery", headers=w.other)).json()
    assert "is delivered where all its pieces are" in ctx["blocked"]
    r = await save(client, w.other, body)
    assert r.status_code == 422 and "Stock Transfer" in r.text
    t = await send(client, w.one, w.b.two, piece(await tag_of(pid)))
    assert (await client.get(url, headers=staff.h)).status_code == 404                           # on the way it is not there yet
    assert "on the way" in (await client.get(f"{url}/delivery", headers=w.one)).json()["blocked"]
    await arrive(client, w.other, t)

    seen = (await client.get(url, headers=staff.h)).json()
    assert await others(staff.h) == [o["id"]] and await others(booked.h) == []
    assert (seen["branch_id"], seen["items"][0]["pieces"][0]["branch_name"]) == (w.b.one, "Second")
    r = await client.put(url, headers={**staff.h, "Idempotency-Key": uuid.uuid4().hex}, json={})
    assert r.status_code == 409
    r = await order_post(client, staff.h, f"/{o['id']}/release", {"product_id": pid, "reason": "Wrong piece"})
    assert r.status_code == 409 and "belongs to" in r.text                                       # its details stay with its branch
    assert (await client.get(f"{url}/delivery", headers=staff.h)).json()["blocked"] == ""
    assert "Second" in (await client.get(f"{url}/delivery", headers=w.one)).json()["blocked"]
    assert (await save(client, w.one, body)).status_code == 422                                   # the goods are not there any more
    s = await saved(client, staff.h, body)
    assert (D(s["bill_total"]), D(s["order_advance"]), D(s["amount_paid"]), D(s["amount_due"])) == (18000, 5000, 13000, 0)
    assert "-02-" in s["bill_no"] and (await get(client, w.one, o["id"]))["order_no"] == o["order_no"]
    assert (await rows(Sale, Sale.id == s["id"]))[0].branch_id == w.b.two
    assert [(p.branch_id, D(p.amount)) for p in await rows(SalePayment, SalePayment.sale_id == s["id"])] == [(w.b.two, 13000)]
    assert [(p.branch_id, D(p.amount)) for p in await rows(ProductOrderPayment, ProductOrderPayment.order_id == o["id"])] == [(w.b.one, 5000)]
    # the booking branch sees that it is delivered, not the bill
    done = (await client.get(url, headers=booked.h)).json()
    assert (done["status"], done["delivered_at"], done["bill"]["bill_no"], done["bill"]["id"], done["sale_id"]) == (
        "delivered", "Second", s["bill_no"], None, None)
    assert (await get(client, w.one, o["id"]))["sale_id"] == s["id"]
    # taken back where it was billed: the whole 18,000 leaves that drawer, the advance too, and the piece is stock there
    r = await cancel(client, staff.h, s["id"], settlement="refund", refunds=cash("18000"), items_returned=True)
    assert r.status_code == 200, r.text
    assert (await db(lambda x: x.scalar(select(Product.branch_id).where(Product.id == pid)))) == w.b.two


async def test_an_advance_is_taken_and_given_back_at_another_branch(client, w):
    c = await _ctx(client, w.one)
    o = await ready(client, w.one, c, advance="2000")
    staff = await login(client, w.h, STAFF, w.b.two)
    assert (await order_post(client, staff.h, f"/{o['id']}/advances", {"payments": cash("100")})).status_code == 404
    pid = o["items"][0]["pieces"][0]["product_id"]
    await arrive(client, w.other, await send(client, w.one, w.b.two, piece(await tag_of(pid))))
    o = await ok(client, staff.h, f"/{o['id']}/advances", {"payments": cash("300")})
    assert [p["branch_name"] for p in o["payments"]][-1] == "Second"
    o = await ok(client, staff.h, f"/{o['id']}/cancel", {"reason": "Not wanted any more", "settlement": "refund", "refunds": cash("2300")})
    assert o["status"] == "cancelled"
    paper = await client.get(f"/api/orders/{o['id']}/receipt", headers=staff.h)                   # the refund is printed there
    assert paper.status_code == 200 and paper.json()["kind"] == "cancellation", paper.text
    got = [(p.kind, p.branch_id, D(p.amount)) for p in await rows(ProductOrderPayment, ProductOrderPayment.order_id == o["id"])]
    assert got == [("advance", w.b.one, 2000), ("advance", w.b.two, 300), ("refund", w.b.two, 2300)]
    p = (await rows(Product, Product.id == pid))[0]
    assert (p.status, p.branch_id) == ("in_stock", w.b.two)                                       # normal stock where it is


async def test_a_repair_is_given_back_where_the_item_is(client, w):
    c = await _ctx(client, w.one)
    o = await repair(client, w.one, c)
    t = await send(client, w.one, w.b.two, {"kind": "repair", "order_id": o["id"], "value": "2500"})
    await arrive(client, w.other, t)
    staff = await login(client, w.h, STAFF, w.b.two)
    assert (await client.get(f"/api/orders/{o['id']}", headers=staff.h)).json()["item_at"] == "Second"
    for r in (await bill_repair(client, w.one, o), await order_post(client, w.one, f"/{o['id']}/cancel", {
            "reason": "Not wanted any more", "settlement": "refund", "refunds": cash("300")})):
        assert r.status_code == 409 and "is at Second" in r.text, r.text
    r = await bill_repair(client, staff.h, o, payments=cash("880"))
    assert r.status_code == 201, r.text
    assert D(r.json()["amount_due"]) == 0 and "-02-" in r.json()["bill_no"]


# ------------------------------------------------------------------ dealers, returns, exchange, schemes
async def test_a_dealer_has_one_balance_paid_from_any_branch_in_money_or_silver(client, w):
    dealer = await _dealer(client, w.one, credit_value="500", credit_metal="20")

    async def owed():
        return [D(x or 0) for x in (await db(lambda s: s.execute(select(
            func.sum(DealerLedgerEntry.value), func.sum(DealerLedgerEntry.metal)).where(
                DealerLedgerEntry.dealer_id == dealer)))).one()]
    before = await owed()
    await db(lambda s: s.execute(ShopMetalStock.__table__.update().where(ShopMetalStock.branch_id == w.b.two).values(balance=D("100"))))
    here = await db(lambda s: s.scalar(select(ShopMetalStock.balance).where(ShopMetalStock.branch_id == w.b.one)))
    await dealer_entry(client, w.other, dealer, [opening(value_by_money="200", metal_by_metal="5")], payments=[paid("200")],
                       metals=[metal("5.005", "99.9")], rate="95")
    after = await owed()
    assert (before[0] - after[0], before[1] - after[1]) == (200, 5)
    entry = (await rows(DealerLedgerEntry, DealerLedgerEntry.dealer_id == dealer))[-1]
    assert entry.branch_id == w.b.two
    left = await db(lambda s: s.scalar(select(ShopMetalStock.balance).where(ShopMetalStock.branch_id == w.b.one)))
    there = await db(lambda s: s.scalar(select(ShopMetalStock.balance).where(ShopMetalStock.branch_id == w.b.two)))
    assert left == here and D(there) < 100                                                        # the paying branch's silver


async def test_a_piece_goes_back_to_the_dealer_from_the_branch_that_holds_it(client, w):
    c = await _ctx(client, w.one)
    dealer = await _dealer(client, w.one, credit_value="500")
    p = await _purchase(client, w.one, c, dealer, [gm_line(c, pcs=2, gross="20")])
    pid, _ = await _tag_gm(client, w.one, p, [10, 10])
    await arrive(client, w.other, await send(client, w.one, w.b.two, piece(await tag_of(pid))))
    await _return(client, w.one, [block(dealer, [tagged(pid)])], status=422)
    r = await _return(client, w.other, [block(dealer, [tagged(pid)])])
    assert "-02-" in str(r) and (await rows(Product, Product.id == pid))[0].status == "returned"


async def test_goods_sold_at_one_branch_are_taken_back_at_another(client, w):
    c = await _ctx(client, w.one)
    cust = await customer(client, w.one)
    pid = (await weight_pieces(client, w.one, c))[0]
    await saved(client, w.one, bill(cust, [pid], payments=[]))
    tag = await tag_of(pid)
    new = (await weight_pieces(client, w.other, c))[0]
    s = await saved(client, w.other, bill(cust, [new], exchange=[{"own_product": True, "tag_number": tag, "purity_pct": "90"}]))
    x = (await client.get(f"/api/sales/{s['id']}", headers=w.other)).json()["exchange"][0]
    assert x["own_product"] and x["tag_number"] == tag
    piece_now = (await rows(Product, Product.id == pid))[0]
    assert (piece_now.branch_id, piece_now.status) == (w.b.two, "in_stock")
    assert (await rows(Sale, Sale.id == s["id"]))[0].branch_id == w.b.two
    # the exchange is cancelled: the piece is the customer's again, sold at the first branch
    r = await cancel(client, w.other, s["id"], items_returned=True, old_silver_returned=True, **({"settlement": "refund", "refunds": cash(s["amount_paid"])}
                                                                      if D(s["amount_paid"]) else {}))
    assert r.status_code == 200, r.text
    piece_now = (await rows(Product, Product.id == pid))[0]
    assert (piece_now.branch_id, piece_now.status) == (w.b.one, "sold")


async def test_a_scheme_is_paid_and_used_at_any_branch(client, w):
    """Worked example 4: 2,000 at each branch, each with its own receipt number and money."""
    c = await _ctx(client, w.one)
    cust = await customer(client, w.one, name="Scheme Buyer")
    ch = await chit(client, w.one, cust=cust)
    staff = await login(client, w.h, ["scheme:read", "scheme:collect", "sale:create", "sale:read"], w.b.two)
    for h in (w.one, w.other):
        assert (await pay(client, h, ch)).status_code == 201
    got = await rows(SchemePayment, SchemePayment.chit_id == ch["id"])
    assert [(p.branch_id, D(p.amount)) for p in got] == [(w.b.one, 2000), (w.b.two, 2000)]
    assert "-02-" in got[1].receipt_no and "-02-" not in got[0].receipt_no
    did = await closed(client, w.one, cust)
    pid = await ring(client, w.other, c)
    s = await saved(client, staff.h, scheme_bill(cust, [pid], did, payments=[]))
    assert D(s["scheme_paid"]) > 0 and (await rows(Sale, Sale.id == s["id"]))[0].branch_id == w.b.two


# ------------------------------------------------------------------ stock enquiry
async def test_the_stock_enquiry_shows_pieces_of_other_branches_without_cost(client, w):
    c = await _ctx(client, w.one)
    free, kept, sold = await weight_pieces(client, w.one, c, 3)
    o = await order(client, w.one, c)
    await ok(client, w.one, f"/{o['id']}/link", {"order_item_id": o["items"][0]["id"], "tag_number": await tag_of(kept)})
    cust = await customer(client, w.one)
    await saved(client, w.one, bill(cust, [sold]))
    tags = {k: await tag_of(k) for k in (free, kept, sold)}

    async def find(h, q):
        r = await client.get("/api/inventory/other-branches", headers=h, params={"search": q})
        return r.json()["items"] if r.status_code == 200 else r.status_code
    without = await login(client, w.h, STAFF, w.b.two)
    staff = await login(client, w.h, [*STAFF, "stock:other_branches"], w.b.two)
    assert await find(without.h, tags[free]) == 403 and await find(staff.h, "x") == 422
    (row,) = await find(staff.h, tags[free])
    assert set(row) == {"id", "tag_number", "name", "category", "subcategory", "purity", "pcs", "gross_wt", "net_wt", "branch_name",
                        "availability"}
    assert (row["availability"], D(row["net_wt"])) == ("available", 6) and row["branch_name"]
    assert (await find(staff.h, tags[kept]))[0]["availability"] == "reserved" and await find(staff.h, tags[sold]) == []
    assert await find(w.one, tags[free]) == []                                                    # its own stock is in the Inventory
    assert (await client.get(f"/api/inventory/{free}", headers=staff.h)).status_code == 404
    r = await save(client, staff.h, bill(cust, [free]))
    assert r.status_code == 422
    await send(client, w.one, w.b.two, piece(tags[free]))
    assert (await find(staff.h, tags[free]))[0]["availability"] == "in_transit"
    r = await client.get("/api/inventory/other-branches", headers=staff.h, params={"search": row["category"] or tags[kept], "sort_by": "net_wt",
                                                                                   "sort_dir": "desc", "page_size": 1})
    assert r.status_code == 200 and len(r.json()["items"]) == 1 <= r.json()["total"]
