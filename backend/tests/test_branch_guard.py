"""Every record of one branch stays with that branch (docs/INSTANCES_AND_BRANCHES.md §3).

* Every address with an id has a rule; a new one without a rule fails here.
* What one branch does changes no list, count or total of another, and none of its numbers is shown there.
* A record of a branch that is not the person's is answered like one that does not exist; one of another branch of the person
  opens, but is changed only while working there.
* Goods and documents of another branch are refused wherever they are named in a request.
"""
import re

import pytest

from app.common.dates import business_today
from app.main import app
from app.modules.branches import guard
from tests import _branch_records
from tests._branches import at, login, two  # noqa: F401
from tests.test_old_silver_process import _entry, _items
from tests.test_product_orders import ok as order_ok
from tests.test_product_orders import post as order_post
from tests.test_product_orders import tag_body
from tests.test_purchase_returns import _return, block, tagged, untagged
from tests.test_sales import bill, customer, exchange_row, save, saved
from tests.test_tagging_phase3 import _body, _tag

pytestmark = pytest.mark.asyncio
TODAY = business_today().isoformat()
ROUTES = [r for r in app.routes if hasattr(r, "dependant") and r.path.startswith("/api/")]
# Shared by all branches (people, prices, rules, one chit account per customer, the one GST registration) or about no record.
SHARED_LISTS = re.compile(r"/api/(health|auth|rbac|branches|employees|customers|dealers|metal-rates|product-|metal-standards|taxes|"
                          r"hsn-codes|expense-categories|expense-subcategories|branding|gst/|schemes/|coupons/(format|design|logo|"
                          r"lots|find|report)|whatsapp/(status|settings|webhook)|tag-print/(config|layout|physical|print-preview|"
                          r"requests/))")
ONE_DRAWER = {"/api/cash-book", "/api/cash-book/now", "/api/stock-transfers/purchases"}      # a drawer, a new transfer: one branch
# One balance, one credit and one set of dealers for the whole shop; Business Trends also says when it was worked out.
WHOLE_SHOP = {"/api/reports/dealer-ledger", "/api/reports/dealer-outstanding", "/api/reports/customer-outstanding",
              "/api/reports/customer-outstanding/credits", "/api/analytics/trends", "/api/analytics/forecast"}      # tests/test_branch_reports.py


@pytest.fixture
def h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture
def one(h, two):  # noqa: F811
    return at(h, two.one)


@pytest.fixture
def other(h, two):  # noqa: F811
    return at(h, two.two)


async def test_every_address_with_an_id_has_a_branch_rule():
    missing = [r.path for r in ROUTES if "{" in r.path and guard.rule_for(r.path.removeprefix("/api")) is None]
    assert missing == [], "add it to RECORDS or SHARED in app/modules/branches/guard.py"
    used = [guard.rule_for(r.path.removeprefix("/api")) for r in ROUTES if "{" in r.path]
    assert [r.path for r in guard.RECORDS if r not in used] == []                             # and no rule is left over
    assert [s for s in guard.SHARED if s not in used] == []
    real = {f"{m} {r.path.removeprefix('/api')}" for r in ROUTES for m in r.methods}
    named = [(r.path, x) for r in guard.RECORDS for x in r.anywhere | r.everyone]
    assert [x for path, x in named if f"{x.split(' ')[0]} {path}{x.split(' ')[1]}" not in real] == []          # each exception is an address


async def _lists(client, h) -> dict:
    """Every read address without an id that belongs to a branch, as this person sees it."""
    out = {}
    for r in ROUTES:
        if "{" in r.path or "GET" not in r.methods or SHARED_LISTS.match(r.path) or r.path in WHOLE_SHOP:
            continue
        names = {p.name for p in r.dependant.query_params}
        needs = {p.name for p in r.dependant.query_params if p.field_info.is_required()}
        if needs - {"date_from", "date_to"}:
            continue
        params = {k: v for k, v in (("date_from", TODAY), ("date_to", TODAY), ("page_size", 200)) if k in names}
        if r.path == "/api/shop-metal/movements":
            params["page_size"] = 100
        if r.path in ("/api/tag-print/candidates", "/api/tag-print/preview"):
            continue                                                                          # about named pieces
        if r.path == "/api/inventory/other-branches":
            continue                                                          # the enquiry about other branches, needs a search
        if r.path == "/api/reports/shop-header/logo":
            continue                                                          # a picture; there is none in the tests
        if r.path == "/api/stock-transfers/check":
            continue                          # Admin's comparison of all branches; it has the time of the check and only what is wrong
        answer = await client.get(r.path, headers=h, params=params)
        if r.path in ONE_DRAWER and h["X-Branch"] == "all":
            assert answer.status_code == 422 and "Choose one branch" in answer.text
            continue
        assert answer.status_code == 200, (r.path, answer.text)
        out[r.path] = answer.text
    return out


async def test_what_one_branch_does_changes_nothing_that_another_sees(client, h, one, other):
    before = await _lists(client, one)
    assert len(before) > 12
    made = await _branch_records.make(client, other)
    after = await _lists(client, one)
    assert {p for p in before if before[p] != after[p]} == set()
    there = await _lists(client, other)
    for number in made.numbers:
        assert not [p for p, text in after.items() if number in text], number
        assert [p for p, text in there.items() if number in text], number
    both = await _lists(client, at(h, "all"))
    assert all([p for p, text in both.items() if n in text] for n in made.numbers)


def _addresses(m) -> list[str]:
    """Reading each record of ``m``."""
    return [f"/api/purchases/{m.purchase['id']}", f"/api/purchases/{m.purchase['id']}/history", f"/api/inventory/{m.piece}",
            f"/api/inventory/{m.piece}/history", f"/api/inventory/asset/{m.tag}", f"/api/inventory/receipt/{m.purchase['receipt_no']}",
            f"/api/purchase-returns/{m.ret['id']}", f"/api/purchase-returns/batches/{m.ret['batch_id']}",
            f"/api/purchase-returns/lot?receipt_no={m.purchase['receipt_no']}",
            f"/api/dealer-transactions/{m.txn['id']}", f"/api/sales/{m.sold['id']}", f"/api/sales/{m.sold['id']}/invoice",
            f"/api/whatsapp/sales/{m.sold['id']}", f"/api/old-silver/batches/{m.melting['id']}", f"/api/expenses/{m.expense['id']}",
            f"/api/orders/{m.order['id']}", f"/api/orders/{m.order['id']}/receipt", f"/api/orders/by-number/{m.order['order_no']}",
            f"/api/schemes/payments/{m.chit['payments'][0]['id']}/receipt"]


async def test_a_record_of_another_branch_opens_only_for_the_people_of_that_branch(client, h, one, other, two):  # noqa: F811
    m = await _branch_records.make(client, other)
    codes = [p["code"] for p in (await client.get("/api/rbac/permissions", headers=h)).json()
             if p["code"] not in ("branch:all", "gst:read", "*")]
    outsider = await login(client, h, codes, two.one)
    insider = await login(client, h, codes, two.one, two.two)
    for url in _addresses(m):
        hidden = await client.get(url, headers=outsider.h)
        assert hidden.status_code == 404, (url, hidden.text)
        real = re.sub(r"/\d+(?=/|$)", "/99999999", url, count=1)
        if real != url and "/asset/" not in url:                                    # the very same answer as for an id that does not exist
            assert (await client.get(real, headers=outsider.h)).json() == hidden.json(), url
        there, here = await client.get(url, headers=at(insider.h, two.two)), await client.get(url, headers=at(insider.h, two.one))
        assert there.status_code == 200, (url, there.text)
        if "/lot?" not in url:
            assert here.json() == there.json(), url


async def test_a_record_is_changed_only_while_working_in_its_branch(client, h, one, other, two):  # noqa: F811
    m = await _branch_records.make(client, other)
    changes = [("POST", f"/api/sales/{m.due['id']}/cancel"), ("POST", f"/api/purchases/{m.purchase['id']}/cancel"),
               ("DELETE", f"/api/inventory/{m.piece}"), ("POST", f"/api/purchase-returns/{m.ret['id']}/cancel"),
               ("POST", f"/api/dealer-transactions/{m.txn['id']}/cancel"), ("POST", f"/api/expenses/{m.expense['id']}/cancel"),
               ("POST", f"/api/orders/{m.order['id']}/release"), ("POST", f"/api/old-silver/batches/{m.melting['id']}/cancel"),
               ("POST", f"/api/schemes/payments/{m.chit['payments'][0]['id']}/void")]
    for method, url in changes:
        r = await client.request(method, url, headers={**one, "Idempotency-Key": "x" * 20}, json={"reason": "Entered by mistake"})
        assert r.status_code == 409 and r.json()["details"] == {"belongs_to": two.two}, (url, r.text)
        assert "belongs to Second" in r.json()["message"]
        r = await client.request(method, url, headers=at(h, "all"), json={"reason": "Entered by mistake"})
        assert r.status_code == 422 and "Choose one branch" in r.text, url    # nothing is saved with all branches shown


async def test_goods_and_documents_of_another_branch_are_refused_in_every_form(client, h, one, other, two):  # noqa: F811
    m = await _branch_records.make(client, other)
    here = await _branch_records.make(client, one)
    outsider = await login(client, h, ["sale:create", "sale:read", "inventory:read"], two.one)
    # a bill
    r = await client.get("/api/sales/sellable", headers=one, params={"tag": m.tag})
    assert r.status_code == 409 and "is at Second" in r.json()["message"]
    r = await client.get("/api/sales/sellable", headers=outsider.h, params={"tag": m.tag})
    assert r.status_code == 404 and "Second" not in r.text
    r = await save(client, one, bill(here.customer, [m.piece]))
    assert r.status_code == 422 and "is at Second" in r.text
    r = await save(client, outsider.h, bill(here.customer, [m.piece]))
    assert r.status_code == 422 and "Second" not in r.text and m.tag not in r.text
    # a Purchase Return, of a tagged piece and of untagged goods
    line = m.purchase["items"][0]["id"]
    for item in (tagged(m.piece), untagged(line, 1, "10")):
        assert "Second" in str(await _return(client, one, [block(m.dealer, [item])], status=422))
    assert (await client.get("/api/purchase-returns/piece", headers=one, params={"tag": m.tag})).status_code == 422
    # melting old silver
    assert "is at Second" in str(await _entry(client, one, "melting", [m.waiting], status=422))
    # tagging a purchase or an order
    r = await _tag(client, one, _body(m.purchase, [{"gross_wt": "10", "sale_mc": "10"}]))
    assert r.status_code == 409 and "belongs to Second" in r.text
    r = await order_post(client, one, "/tag", await tag_body(m.c, m.order))
    assert r.status_code == 409 and "belongs to Second" in r.text
    r = await order_post(client, one, f"/{here.order['id']}/link", {"order_item_id": here.order["items"][0]["id"], "tag_number": m.tag})
    assert r.status_code == 409 and "is at Second" in r.text
    # delivering an order, and marking its items delivered
    r = await save(client, outsider.h, bill(m.customer, [m.piece], order_id=m.order["id"]))
    assert r.status_code == 404
    r = await client.post("/api/sales/deliver", headers={**one, "Idempotency-Key": "y" * 20},
                          json={"sale_item_ids": [m.due["items"][0]["id"]]})
    assert r.status_code == 404
    assert (await _items(client, other, [m.waiting]))[0]["process_status"] == "awaiting"
    assert (await client.get(f"/api/inventory/{m.piece}", headers=other)).json()["status"] == "in_stock"
    await order_ok(client, other, "/tag", await tag_body(m.c, m.order))                       # there it works


async def test_the_ledgers_name_the_branch_and_open_only_its_own_documents(client, h, one, other, two):  # noqa: F811
    m = await _branch_records.make(client, other)
    outsider = await login(client, h, ["sale:read", "customer:read", "dealer:read", "purchase:read"], two.one)
    url = f"/api/sales/customer-balance/{m.customer}/history"
    mine = (await client.get(url, headers=outsider.h)).json()
    full = (await client.get(url, headers=one)).json()
    assert mine["balance"] == full["balance"] and len(mine["entries"]) == len(full["entries"]) > 0
    assert {e["branch_name"] for e in mine["entries"]} == {"Second"}
    assert {e["sale_id"] for e in mine["entries"]} == {None} and m.due["id"] in {e["sale_id"] for e in full["entries"]}
    rows = (await client.get(f"/api/dealers/{m.dealer}/ledger", headers=outsider.h)).json()["items"]
    assert {(r["branch_name"], r["can_open"]) for r in rows} == {("Second", False)}
    rows = (await client.get(f"/api/dealers/{m.dealer}/ledger", headers=one)).json()["items"]
    assert {(r["branch_name"], r["can_open"]) for r in rows} == {("Second", True)}


async def test_a_bill_prints_the_address_it_was_saved_with(client, h, one, other, two):  # noqa: F811
    async def invoice(sale_id, who=other):
        r = (await client.get(f"/api/sales/{sale_id}/invoice", headers=who)).json()
        return r["invoice"]["seller"]["address"], r["settings"]["contact"]["phone1"], r["settings"]["physical"]["letterhead"]
    first = await _branch_records.make(client, other)
    shop = await invoice(first.due["id"])
    here = await _branch_records.make(client, one)
    assert await invoice(here.due["id"], one) == shop                                          # no address of its own: the shop's

    async def place(**kw):
        r = await client.put(f"/api/branches/{two.two}", headers=h, json={
            "name": "Second", "address_line1": "5 Lake Road", "address_line2": "", "city": "Hyderabad", "state_code": "36",
            "pincode": "500032", "phone": "9000000002", "email": "", **kw})
        assert r.status_code == 200, r.text
    await place(invoice_paper="plain")
    cust = await customer(client, other)
    new = await saved(client, other, bill(cust, [first.piece], exchange=[exchange_row()]))
    assert await invoice(new["id"]) == ("5 Lake Road, Hyderabad - 500032", "9000000002", False)
    assert (await invoice(first.due["id"]))[:2] == shop[:2]                                    # an old bill keeps its heading
    order = (await client.get(f"/api/orders/{first.order['id']}/receipt", headers=other)).json()
    assert order["seller"]["address"].startswith("5 Lake Road")
    head = [(await client.get("/api/reports/shop-header", headers=x)).json()["address"] for x in (one, other, at(h, "all"))]
    assert head == [shop[0], "5 Lake Road, Hyderabad - 500032", shop[0]]
    await place(address_line1="9 Hill Road", phone="9000000009", invoice_paper="shop")
    assert await invoice(new["id"]) == ("5 Lake Road, Hyderabad - 500032", "9000000002", shop[2])
    assert await invoice(here.due["id"], one) == shop
    ret = await _return(client, other, [block(first.dealer, [untagged(first.purchase["items"][0]["id"], 1, "10")])])
    assert ret["returns"][0]["document"]["shop"]["address"].startswith("9 Hill Road")
    r = await client.put(f"/api/branches/{two.two}", headers=h, json={"name": "Second", "state_code": "36", "phone": "9000000002"})
    assert r.status_code == 422 and "first address line" in r.text
    await place(address_line1="", city="", pincode="", phone="")


async def test_a_coupon_lot_can_be_limited_to_its_branch(client, h, one, other, two):  # noqa: F811
    from tests._coupons import coupons, lot, printed
    limited = await lot(client, other, 1, all_branches=False)
    free = await lot(client, other, 1)
    assert (limited["only_branch"], free["only_branch"]) == ("Second", None)
    await printed(client, other, limited["id"], 1)
    await printed(client, other, free["id"], 1)
    code, anywhere = [(await coupons(client, other, x["id"]))[0]["code"] for x in (limited, free)]
    m = await _branch_records.make(client, one)
    check = {"party_type": "customer", "b2b": False, "discount_mode": "none", "subtotal": "5000", "bill_date": TODAY}
    r = await client.post("/api/coupons/check", headers=one, json={"code": code, **check})
    assert r.status_code == 409 and "only at Second" in r.json()["message"]
    assert (await client.post("/api/coupons/check", headers=other, json={"code": code, **check})).status_code == 200
    r = await client.post("/api/coupons/bills", headers={**one, "Idempotency-Key": "z" * 20},
                          json={"code": anywhere, "bill": bill(m.customer, [m.piece], silver_rate="500")})
    assert r.status_code == 201, r.text
    outsider = await login(client, h, ["coupon:redeem", "sale:create", "coupon:cancel", "coupon:read"], two.two)
    r = await client.post("/api/coupons/check", headers=outsider.h, json={"code": anywhere, **check})
    assert r.status_code == 409 and "on a bill of " in r.json()["message"] and r.json()["message"].count("2627") == 0


async def test_labels_are_printed_only_where_the_piece_is(client, h, one, other, two):  # noqa: F811
    m = await _branch_records.make(client, other)
    r = await client.get("/api/tag-print/preview", headers=one, params={"tag_number": m.tag})
    assert r.status_code == 200
    outsider = await login(client, h, ["tag_print_settings:manage", "inventory:read"], two.one)
    for params in ({"tag_number": m.tag}, {"product_id": m.piece}):
        assert (await client.get("/api/tag-print/preview", headers=outsider.h, params=params)).status_code == 404
