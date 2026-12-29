"""Every report, the dashboard and Business Trends by branch (docs/INSTANCES_AND_BRANCHES.md §8): what the branches show adds up to
All branches, a person sees the figures of their own branch only, and what belongs to the whole shop is never divided."""
import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.common.dates import business_today
from app.modules.analytics import forecast
from app.modules.analytics.trends import clear_cache
from app.modules.inventory.models import Product
from app.modules.reports import gst_costs
from app.modules.reports.schemas import GstCostRow
from app.modules.transfers import service as transfers
from tests import _branch_records
from tests._branches import at, db, login, two  # noqa: F401
from tests._transfers import arrive, piece, send, settle
from tests.test_branches import ADD
from tests.test_dealer_ledger import _dealer
from tests.test_dealer_transactions import _save as dealer_entry
from tests.test_dealer_transactions import cash as paid
from tests.test_dealer_transactions import metal
from tests.test_expenses import added as expense_added
from tests.test_expenses import body as expense_body
from tests.test_expenses import category
from tests.test_product_orders import cash
from tests.test_purchase_returns import _purchase
from tests.test_purchase_transaction_type import _ctx, _h, gm_line
from tests.test_sales import bill, exchange_row, saved, weight_pieces
from tests.test_sales_stage4 import collect, unpaid_bill

pytestmark = pytest.mark.asyncio
TODAY = business_today().isoformat()
DAYS = {"date_from": TODAY, "date_to": TODAY}

# address -> (what to read of the answer, beside its question)
ADD_UP = {
    "/dashboard/summary": (("purchases", "stock", "sales", "exchange", "payments_by_mode", "shop_metal"), DAYS),
    "/reports/sales": (("revenue", "extra", "collections_total", "summary"), DAYS),
    "/reports/sales/bills": (("total", "totals"), DAYS),
    "/reports/employee-sales": (("totals", "incomplete_bills"), DAYS),
    "/reports/purchases": (("totals", "returns", "figures"), DAYS),
    "/reports/purchases/rows": (("count", "pcs", "gross_wt", "net_payable"), DAYS),
    "/reports/purchases/returns": (("count", "pcs", "purchase_value", "value_adjustment"), DAYS),
    "/reports/stock": (("summary", "total"), {}),
    "/reports/old-silver": (("summary", "total"), DAYS),
    "/reports/shop-metal": (("brought_forward", "metal_in", "metal_out", "adjustments", "transfers", "closing", "current", "movements"), DAYS),
    "/reports/expenses": (("count", "amount"), DAYS),
    "/reports/profit-loss": (("bills", "net_sales", "gst", "known_bills", "known_cost", "gst_in_cost", "gst_not_recoverable", "gross_profit",
                              "expenses", "gifts_given", "transfer_loss", "scheme_costs", "net_profit", "own_product_takebacks"), DAYS),
    "/reports/day-book": (("money_in", "money_out", "net", "count"), DAYS),
    "/reports/customer-outstanding": (("receivable", "bills", "overdue", "overdue_bills"), {}),
    "/reports/customer-outstanding/bills": (("total",), {}),
    "/reports/scheme/collections": (("total", "summary"), DAYS),
    "/reports/scheme/chits": (("total",), {"view": "active"}),
    "/reports/scheme/closures": (("total", "summary"), DAYS),
    "/reports/scheme/disbursements": (("total", "summary"), DAYS),
    "/reports/scheme/unused": (("total", "summary"), {}),
    "/reports/scheme/gifts": (("total", "summary"), DAYS),
    "/reports/scheme/liability": (("total", "summary"), {"as_of": TODAY}),
    "/schemes/dashboard": (None, DAYS),
}
NOT_A_SUM = ("pct", "rate", "average", "date", "as_of", "_id", "metal_value", "unrated", "valued")


def _figures(x, path="") -> dict[str, D]:
    """{path: number} of everything that can be added up."""
    if isinstance(x, dict):
        return {k: v for key, val in x.items() if not any(n in key for n in NOT_A_SUM) for k, v in _figures(val, f"{path}.{key}").items()}
    if isinstance(x, bool) or x is None or isinstance(x, list):
        return {}
    try:
        return {path: D(str(x))}
    except ArithmeticError:
        return {}


async def _read(client, h, url, params=None):
    r = await client.get(f"/api{url}", headers=h, params=params)
    assert r.status_code == 200, (url, r.text)
    return r.json()


@pytest_asyncio.fixture
async def w(client, admin_token, two, monkeypatch):  # noqa: F811
    async def rate(session, day):
        return D("100")
    monkeypatch.setattr(transfers, "today_rate", rate)
    clear_cache()
    h = _h(admin_token)
    yield SimpleNamespace(h=h, one=at(h, two.one), other=at(h, two.two), all=at(h, "all"), b=two)


async def _today(client, h, made):
    """A purchase of today and silver of the shop, which ``_branch_records`` does not make."""
    await _purchase(client, h, made.c, made.dealer, [gm_line(made.c, pcs=2, gross="20")], transaction_date=TODAY, credit_date=TODAY)
    r = await client.post("/api/shop-metal/adjustments", headers=h, json=ADD)
    assert r.status_code in (200, 201), r.text


async def _tag(pid) -> str:
    return await db(lambda s: s.scalar(select(Product.tag_number).where(Product.id == pid)))


async def test_the_reports_of_the_branches_add_up_to_all_branches(client, w):
    made = {h["X-Branch"]: await _branch_records.make(client, h) for h in (w.one, w.other)}
    first, _ = made.values()
    for h in (w.one, w.other):
        await _today(client, h, made[h["X-Branch"]])
    # each branch does something for the other: money, a piece that arrives, a piece on the way, goods that are lost
    assert (await collect(client, w.other, first.due["id"], cash("10"))).status_code == 200
    a, b, c = await weight_pieces(client, w.one, first.c, 3)
    await arrive(client, w.other, await send(client, w.one, w.b.two, piece(await _tag(a))))
    await send(client, w.one, w.b.two, piece(await _tag(b)))
    lost = await send(client, w.one, w.b.two, piece(await _tag(c)))
    await settle(client, w.one, lost, "write-off")
    empty = []
    for url, (keys, params) in ADD_UP.items():
        parts = [await _read(client, h, url, params) for h in (w.one, w.other, w.all)]
        one, other, both = [_figures(x if keys is None else {k: x[k] for k in keys}) for x in parts]
        assert one.keys() | other.keys() <= both.keys(), url
        for path, total in both.items():
            assert one.get(path, 0) + other.get(path, 0) == total, (url, path, one.get(path), other.get(path), total)
        empty += [url for part in (one, other) if not any(part.values())]
    assert set(empty) <= {"/reports/scheme/closures", "/reports/scheme/disbursements", "/reports/scheme/unused", "/reports/scheme/gifts"}


async def test_a_person_of_one_branch_sees_that_branch_only(client, w):
    made = await _branch_records.make(client, w.one)
    perms = ["sale:read", "purchase:read", "purchase_return:read", "inventory:read", "expense:read", "report:scheme", "scheme:read", "order:read",
             "dealer_transaction:read", "old_silver:read", "shop_metal:read", "report:profit_loss", "customer:read", "dealer:read"]
    staff = await login(client, w.h, perms, w.b.two)
    for url, (_, params) in ADD_UP.items():
        text = (await client.get(f"/api{url}", headers=staff.h, params=params)).text
        assert not [n for n in made.numbers if n in text], url
        for wanted in (w.b.one, "all"):
            r = await client.get(f"/api{url}", headers=at(staff.h, wanted), params=params)
            if wanted == "all":                                              # with one branch, all of theirs is that branch
                assert _figures(r.json()) == _figures(await _read(client, staff.h, url, params)), url
            else:
                assert r.status_code == 403, url
    several = await login(client, w.h, perms, w.b.one, w.b.two)
    assert (await client.get("/api/reports/sales", headers=at(several.h, "all"), params=DAYS)).status_code == 403
    assert (await client.get("/api/analytics/trends", headers=at(several.h, "all"), params=DAYS)).status_code == 403


async def test_the_sale_the_money_and_the_goods_are_each_at_their_own_branch(client, w):
    """Worked example 1: billed at the first branch, a part collected at the second."""
    async def now(h):
        s, d, p = [await _read(client, h, u, DAYS) for u in ("/reports/sales", "/reports/day-book", "/reports/profit-loss")]
        return [D(x) for x in (s["revenue"]["bill_total"], s["extra"]["received"], d["money_in"], p["net_sales"])]
    before = [await now(h) for h in (w.one, w.other)]
    s, _, cust, _ = await unpaid_bill(client, w.one)
    assert (await collect(client, w.other, s["id"], cash("600"))).status_code == 200
    after = [await now(h) for h in (w.one, w.other)]
    assert [[y - x for x, y in zip(a, b)] for a, b in zip(before, after)] == [
        [D(s["bill_total"]), 0, 0, D(s["taxable_value"])], [0, 600, 600, 0]]

    async def across(h, way="collected", **kw):
        return await _read(client, h, "/reports/across-branches", {**DAYS, "way": way, **kw})
    names = {b["id"]: b["name"] for b in await _read(client, w.h, "/branches")}
    for h in (w.one, w.other, w.all):
        r = (await across(h, search=s["bill_no"]))["rows"]
        assert [(x["doc_no"], D(x["amount"]), x["at"], x["of"], x["way"]) for x in r] == [
            (s["bill_no"], 600, names[w.b.two], names[w.b.one], "collected")]
    assert (await across(w.one, "paid", search=s["bill_no"]))["rows"] == []
    pair = next(p for p in (await across(w.all))["pairs"] if p["at"] == names[w.b.two])
    assert D(pair["net"]) == D(pair["collected"]) - D(pair["paid"]) and D(pair["collected"]) >= 600

    # who may not open the bill still sees whose money it is, and no link
    staff = await login(client, w.h, ["sale:read", "customer:read"], w.b.two)
    (row,) = (await across(staff.h, search=s["bill_no"]))["rows"]
    assert row["can_open"] is False
    (row,) = (await _read(client, staff.h, "/reports/day-book", {**DAYS, "search": s["bill_no"]}))["rows"]
    assert (row["can_open"], row["branch"]) == (False, "")
    (row,) = (await _read(client, w.all, "/reports/day-book", {**DAYS, "search": s["bill_no"]}))["rows"]
    assert (row["can_open"], row["branch"]) == (True, names[w.b.two])

    # what the customer owes is due at the branch of the bill; the balance is one
    due = [await _read(client, h, "/reports/customer-outstanding", {"search": "", "page_size": 200}) for h in (w.one, w.other, w.all)]
    mine = [next((r for r in d["rows"] if r["customer_id"] == cust), None) for d in due]
    left = D(s["amount_due"]) - 600
    assert (D(mine[0]["receivable"]), D(mine[0]["net_balance"]), mine[1], D(mine[2]["receivable"])) == (left, -left, None, left)
    assert [d["one_branch"] for d in due] == [True, True, False] and not mine[0]["mismatch"]


async def test_a_dealer_paid_for_a_purchase_of_another_branch(client, w):
    """Money and silver given at the second branch for the first branch's purchase: listed as paid for it, on both sides."""
    c = await _ctx(client, w.one)
    dealer = await _dealer(client, w.one)
    p = await _purchase(client, w.one, c, dealer, [gm_line(c, pcs=2, gross="20")])
    assert (await client.post("/api/shop-metal/adjustments", headers=w.other, json={**ADD, "pure_wt": "50"})).status_code in (200, 201)
    t = await dealer_entry(client, w.other, dealer, [{"target": "purchase", "purchase_id": p["id"], "value_by_money": "10", "metal_by_metal": "1"}],
                           payments=[paid("10")], metals=[metal("1.001", "99.9")], rate="95")
    names = {b["id"]: b["name"] for b in await _read(client, w.h, "/branches")}
    for h in (w.one, w.other, w.all):
        r = await _read(client, h, "/reports/across-branches", {**DAYS, "way": "paid", "search": t["txn_no"]})
        (row,) = r["rows"]
        assert (D(row["amount"]), D(row["grams"]), row["at"], row["of"]) == (10, 1, names[w.b.two], names[w.b.one])
        assert p["receipt_no"] in row["txn_type"]
    # its own branch's purchase is not listed
    own = await dealer_entry(client, w.one, dealer, [{"target": "purchase", "purchase_id": p["id"], "value_by_money": "10"}], payments=[paid("10")])
    assert (await _read(client, w.all, "/reports/across-branches", {**DAYS, "way": "paid", "search": own["txn_no"]}))["rows"] == []


async def test_a_credit_is_of_the_whole_shop(client, w):
    made = await _branch_records.make(client, w.one)
    await saved(client, w.one, bill(made.customer, await weight_pieces(client, w.one, made.c), exchange=[exchange_row(gross_wt="100")]))
    whole = await _read(client, w.all, "/reports/customer-outstanding", {"page_size": 200, "only": "credit"})
    assert D(whole["credit"]) > 0
    for h in (w.one, w.other):
        part = await _read(client, h, "/reports/customer-outstanding", {"page_size": 200, "only": "credit"})
        assert (part["credit"], part["total"]) == (whole["credit"], whole["total"])


async def test_a_dealer_has_one_balance_and_its_entries_name_their_branch(client, w):
    made = await _branch_records.make(client, w.other)
    params = {**DAYS, "dealer_id": made.dealer}
    ledgers = [await _read(client, h, "/reports/dealer-ledger", params) for h in (w.one, w.other, w.all)]
    assert ledgers[0] == ledgers[1] == ledgers[2]
    names = {b["id"]: b["name"] for b in await _read(client, w.h, "/branches")}
    (row,), (part,) = ledgers[0]["items"], ledgers[0]["by_branch"]
    assert part["branch"] == names[w.b.two]
    assert all(part[k] == row[k] for k in ("entries", "debit_value", "credit_value", "debit_metal", "credit_metal"))
    open_items = [(await _read(client, h, "/reports/dealer-outstanding", {"dealer_id": made.dealer}))["rows"] for h in (w.one, w.all)]
    assert open_items[0] == open_items[1]
    assert {i["branch"] for i in open_items[0][0]["items"] if i["target"] == "purchase"} == {names[w.b.two]}
    staff = await login(client, w.h, ["dealer:read"], w.b.one)
    (d,) = (await _read(client, staff.h, "/reports/dealer-outstanding", {"dealer_id": made.dealer}))["rows"]
    assert {i["can_open"] for i in d["items"] if i["target"] == "purchase"} == {False}
    line = (await _read(client, staff.h, "/reports/dealer-ledger/statement", params))["lines"][0]
    assert (line["branch"], line["can_open"]) == (names[w.b.two], False)


async def test_interest_of_the_one_registration_is_in_no_single_branch(client, w, monkeypatch):
    async def filed(session, out, date_from, date_to):
        out.interest.append((business_today(), D("120")))
        out.rows.append(GstCostRow(line=gst_costs.INTEREST, day=business_today(), amount=D("120"), about="Interest", supplier="Government", doc_no="A1"))
    monkeypatch.setattr(gst_costs, "_interest", filed)
    one, other, both = [await _read(client, h, "/reports/profit-loss", DAYS) for h in (w.one, w.other, w.all)]
    assert [(D(x["gst_interest"]), D(x["gst_interest_elsewhere"])) for x in (one, other, both)] == [(0, 120), (0, 120), (120, 0)]
    assert D(one["net_profit"]) + D(other["net_profit"]) - 120 == D(both["net_profit"])
    assert [any(r["line"] == "interest" for r in x["gst_costs"]) for x in (one, other, both)] == [False, False, True]


async def test_employees_are_shown_by_branch_when_branches_are_together(client, w):
    for h in (w.one, w.other):
        await _branch_records.make(client, h)
    one, other, both = [await _read(client, h, "/reports/employee-sales", DAYS) for h in (w.one, w.other, w.all)]
    assert one["by_branch"] == other["by_branch"] == []
    assert sum(D(r["net_sales"]) for r in both["by_branch"]) == D(both["totals"]["net_sales"])
    assert len({r["branch"] for r in both["by_branch"]}) == 2


async def test_business_trends_keep_the_branches_apart(client, w):
    async def read(h, **kw):
        t = await _read(client, h, "/analytics/trends", {**DAYS, **kw})
        return D(t["sales"]["net_sales"]["value"]), t["stock"]["pieces"], t["purchases"]["purchases"], t["customers"]["customer_bills"]
    for h in (w.one, w.other, w.other):
        await _today(client, h, await _branch_records.make(client, h))
    one, other, both = [await read(h) for h in (w.one, w.other, w.all)]                    # the second and third are not the first's figures
    assert tuple(a + b for a, b in zip(one, other)) == both and one != other and all(one) and all(other)
    assert [await read(h) for h in (w.one, w.other, w.all)] == [one, other, both]
    # a customer who bought at the other branch before is not new to the shop
    s, _, cust, _ = await unpaid_bill(client, w.one)
    from app.modules.sales.models import Sale
    await db(lambda x: x.execute(Sale.__table__.update().where(Sale.id == s["id"]).values(bill_date=business_today() - dt.timedelta(days=5))))
    before = (await _read(client, w.other, "/analytics/trends", {**DAYS, "refresh": True}))["customers"]
    c = (await _branch_records.make(client, w.other)).c
    await saved(client, w.other, bill(cust, await weight_pieces(client, w.other, c)))
    after = (await _read(client, w.other, "/analytics/trends", {**DAYS, "refresh": True}))["customers"]
    assert after["returning"] == before["returning"] + 1


async def test_the_forecast_keeps_the_branches_apart(client, w):
    """Weeks and stock of a branch are its own, also from the figures kept for five minutes."""
    from app.modules.sales.models import Sale
    monday = business_today() - dt.timedelta(days=business_today().weekday() + 21)

    async def read(h):
        f = await _read(client, h, "/analytics/forecast")
        week = next(x for x in f["weekly"] if x["week_start"] == monday.isoformat())
        rows = f["stock"]["rows"]
        return D(week["sales"]), week["bills"], sum(r["in_stock"] for r in rows), sum(r["reserved"] for r in rows)
    for h in (w.one, w.other, w.other):
        made = await _branch_records.make(client, h)
        await db(lambda s: s.execute(Sale.__table__.update().where(Sale.id.in_([made.sold["id"], made.due["id"]])).values(bill_date=monday)))
    forecast.clear_cache()
    one, other, both = [await read(h) for h in (w.one, w.other, w.all)]                    # the second and third are not the first's figures
    assert tuple(a + b for a, b in zip(one, other)) == both and one != other and all(one[:3]) and all(other[:3])
    assert [await read(h) for h in (w.one, w.other, w.all)] == [one, other, both]


async def test_the_title_says_whose_figures_they_are(client, w):
    names = {b["id"]: b["name"] for b in await _read(client, w.h, "/branches")}
    assert [(await _read(client, h, "/reports/shop-header"))["scope"] for h in (w.one, w.other, w.all)] == [
        names[w.b.one], names[w.b.two], "All branches"]


async def test_with_one_branch_nothing_is_said_about_branches(client, admin_token):
    h = _h(admin_token)
    assert (await _read(client, h, "/reports/shop-header"))["scope"] == ""
    assert (await _read(client, h, "/reports/dealer-ledger", DAYS))["by_branch"] == []
    assert (await _read(client, h, "/reports/across-branches", DAYS))["pairs"] == []
    assert not [n for n in (await _read(client, h, "/reports/profit-loss", DAYS))["notes"] if "branch of the bill" in n]


async def test_admins_comparison_has_the_goods_and_the_money_of_every_branch(client, w):
    made = await _branch_records.make(client, w.one)
    a, b = await weight_pieces(client, w.one, made.c, 2)
    await send(client, w.one, w.b.two, piece(await _tag(a)))
    await settle(client, w.one, await send(client, w.one, w.b.two, piece(await _tag(b))), "write-off")
    r = await _read(client, w.one, "/stock-transfers/check")
    assert not [p for p in r["problems"] if p["check"] in ("Total", "Money")], r["problems"]
    goods = {g["place"]: g["pieces"] for g in r["goods"]}
    assert goods["On the way"] >= 1 and goods["Written off"] >= 1 and len(goods) >= 4
    assert "Cash" in {m["mode"] for m in r["money"]} and all(m["branches"] == m["shop"] for m in r["money"])
    # a piece that disappeared from the transfer is seen
    await db(lambda s: s.execute(Product.__table__.update().where(Product.id == a).values(status="in_stock")))
    r = await _read(client, w.one, "/stock-transfers/check")
    assert {"Total", "State"} <= {p["check"] for p in r["problems"]}
    await db(lambda s: s.execute(Product.__table__.update().where(Product.id == a).values(status="in_transit")))


async def test_the_dashboard_knows_a_drawer_below_zero(client, w):
    from tests.test_cash_book import _forget_openings, fill
    await _forget_openings()
    await fill(client, w.other, 100)
    assert await _read(client, w.other, "/cash-book/below-zero") == []
    e = await expense_added(client, w.other, expense_body(await category(client, w.other), amount="150", payments=cash("150")))
    assert e["expense_no"]
    (low,) = await _read(client, w.all, "/cash-book/below-zero")
    assert D(low["cash"]) == -50 and await _read(client, w.one, "/cash-book/below-zero") == []
    await _forget_openings()
