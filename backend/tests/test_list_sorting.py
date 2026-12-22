"""Every list column sorts on a header click (owner 2026-12-20). The keys below are the list screens'
column keys (frontend DataColumn ``key``): each must be a sort the server knows (a column, a sort-only
expression or a real column of the list's table), in both directions. A key the server does not know
would leave the list in its default order while the header shows it sorted."""
import pytest

from app.common import list_query
from tests.test_purchase_transaction_type import _h

LISTS = {
    "/api/purchases": "transaction_date invoice_no dealer contact receipt_no original_receipt_no product_type metal_rate "
                      "cat_sub floor_sec received_type gross_wt net_wt tot_piece_rate pure_wt bill_value settle_pure_wt "
                      "total_cost_value tax_amount total_with_tax pay_amount payment_mode updated_at",
    "/api/customers": "name email mobile customer_type no_of_sales sales_value last_purchase_date txn_value credit_value "
                      "debit_value home_country address pincode id_proof code crm_status is_active enquiry_source "
                      "referred_by referrer_name referrer_mobile referral_count referral_points referral_value religion "
                      "dob anniversary_date enroll_date created_by_name",
    "/api/sales/items": "bill_date bill_no party_type party_name tag_number item_name category_name subcategory_name purity "
                        "net_wt sale_value discount_amount discount_type employee_name purchase_value markup "
                        "payment_status delivered delivered_at",
    "/api/sales": "status bill_date bill_no party_type party_name party_mobile items bill_total exchange_value net_payable "
                  "amount_paid credit_used amount_due due_date payment_status delivery_status purchase_value markup "
                  "employee_name created_by_name",
    "/api/purchase-returns": "return_date return_no dealer contact_number receipt_nos method total_pcs gross_wt pure_wt "
                             "purchase_value settle_metal settle_amount due ledger version remark created_by_name",
    "/api/dealer-transactions": "txn_date txn_no dealer direction value_settled metal_settled money_total metal_total "
                                "conversion_rate version remark created_by_name",
    "/api/dealers": "unique_id name short_code type metal_type contact_number enroll_date address1 id_proof balance_value "
                    "balance_metal credit_value debit_value min_debit_value max_debit_value min_credit_value "
                    "max_credit_value landline credit_metal debit_metal state district taluk dealer_tax smith_tax "
                    "bill_adjust_type",
    "/api/inventory": "inward_date tag_number stock_status receipt_number transaction_type age_days name pcs pcs_rate "
                      "sale_price purchase_value dealer gross_wt less_wt net_wt pure_wt avail_wt product_type category "
                      "subcategory purity net_mc mc sale_mc wastage sale_wastage total_amount inward_type floor section "
                      "weight_range rfid_tag_number huid added_by_name purchase_order_number order_type likes wish "
                      "brand description placeholder1 placeholder2 product_video",
    "/api/employees": "name mobile code branch address designation doj",
}


@pytest.fixture
def unknown_keys(monkeypatch):
    """The sort keys the server did not recognise during the test."""
    seen: list[str] = []
    real = list_query.sort_expression

    def spy(key, columns, sorts=None, model=None):
        out = real(key, columns, sorts, model)
        if key and out is None and not (sorts and key in sorts):
            seen.append(key)
        return out
    monkeypatch.setattr(list_query, "sort_expression", spy)
    return seen


@pytest.mark.parametrize("url", list(LISTS))
async def test_every_list_column_sorts(client, admin_token, unknown_keys, url):
    h = _h(admin_token)
    for key in LISTS[url].split():
        for direction in ("asc", "desc"):
            r = await client.get(url, headers=h, params={"sort_by": key, "sort_dir": direction, "page_size": 5})
            assert r.status_code == 200, (url, key, r.text)
    assert unknown_keys == [], url


async def test_cost_columns_do_not_sort_without_cost_access(client, admin_token):
    """Purchase Value and Markup sort only for holders of sale:view_cost: the order would give them away."""
    from tests.test_inventory_edit import _user
    h = await _user(client, _h(admin_token), ["sale:read", "inventory:read"])
    refused: list[str] = []
    real = list_query.sort_expression

    def spy(key, columns, sorts=None, model=None):
        out = real(key, columns, sorts, model)
        if key and sorts and key in sorts and sorts[key] is None:
            refused.append(key)
        return out
    list_query.sort_expression = spy
    try:
        for url, key in (("/api/sales", "markup"), ("/api/sales/items", "purchase_value"),
                         ("/api/sales/items", "markup_pct"), ("/api/inventory", "purchase_value")):
            r = await client.get(url, headers=h, params={"sort_by": key, "page_size": 5})
            assert r.status_code == 200, (url, r.text)
    finally:
        list_query.sort_expression = real
    assert refused == ["markup", "purchase_value", "markup_pct", "purchase_value"]


async def test_balance_and_count_sorts_follow_the_values(client, admin_token):
    """Sort-only expressions order rows by the figures the rows show."""
    from decimal import Decimal as D
    h = _h(admin_token)
    for url, key, field in (("/api/dealers", "balance_value", "balance_value"),
                            ("/api/customers", "no_of_sales", "no_of_sales"),
                            ("/api/customers", "credit_value", "credit_value")):
        for direction in ("asc", "desc"):
            r = await client.get(url, headers=h, params={"sort_by": key, "sort_dir": direction, "page_size": 200})
            vals = [D(str(x[field])) for x in r.json()["items"]]
            assert vals == sorted(vals, reverse=direction == "desc"), (url, key, direction)


# ---------------------------------------------------------------- server-paged reports and lists
# Paged reports and the long lists sort on the server too (owner 2026-12-20): filter, sort, then page.
from app.common.dates import business_today  # noqa: E402
import datetime as _dt  # noqa: E402
PERIOD = {"date_from": (business_today() - _dt.timedelta(days=360)).isoformat(), "date_to": business_today().isoformat()}
REPORTS = {
    "/api/reports/sales/bills": (PERIOD, "date no party ptype emp by items gw nw pw sub disc tax gst bt ex np paid cu "
                                         "due pay del pv mk"),
    "/api/reports/purchases/rows": (PERIOD, "date no dealer inv bm pt pcs gw pw rate mc pv gst np paid ov om st"),
    "/api/reports/purchases/returns": (PERIOD, "date no dealer ref tags pcs gw pw pv m mb ma va st"),
    "/api/reports/day-book": (PERIOD, "day src type doc party mode ref in out user status"),
    "/api/reports/customer-outstanding": ({}, "name code mobile bills rec cr net oldest due od days last mm"),
    "/api/reports/customer-outstanding/credits": ({}, "date cust mob no src cr used"),
    "/api/reports/customer-outstanding/bills": ({}, "date no cust mob np paid cu due dd bucket days"),
    "/api/reports/stock": ({}, "tag name src ref dealer in back pt cat sub sec pur gw nw pw pmc pv smc age bucket"),
    "/api/reports/old-silver": (PERIOD, "date bill cust kind tag cat gw lw nw pur pw val st ref"),
    "/api/reports/shop-metal": (PERIOD, "date src mv ref gw pur in out run user rem"),
    "/api/expenses": ({}, "created_at expense_date expense_no category paid_to description bill_no modes amount status "
                          "created_by_name"),
    "/api/old-silver/items": ({}, "bill_date bill_no party_name category gross_wt purity_pct pure_wt value status "
                                  "process"),
    "/api/old-silver/batches": ({}, "batch_date batch_no item_count gross_wt pure_wt recovered_pure_wt melting_pct "
                                    "loss_wt tagged_count status"),
    "/api/shop-metal/movements": ({}, "movement_date source reference gross_wt purity_pct pure_wt balance_after reason "
                                      "created_by_name"),
}


@pytest.mark.parametrize("url", list(REPORTS))
async def test_every_paged_report_column_sorts_on_the_server(client, admin_token, unknown_keys, url):
    h = _h(admin_token)
    params, keys = REPORTS[url]
    for key in keys.split():
        for direction in ("asc", "desc"):
            r = await client.get(url, headers=h, params={**params, "sort_by": key, "sort_dir": direction, "page_size": 5})
            assert r.status_code == 200, (url, key, r.text)
    assert unknown_keys == [], url


async def test_report_cost_columns_do_not_sort_without_cost_access(client, admin_token):
    from tests.test_inventory_edit import _user
    h = await _user(client, _h(admin_token), ["sale:read", "inventory:read"])
    refused: list[str] = []
    real = list_query.sort_expression

    def spy(key, columns, sorts=None, model=None):
        out = real(key, columns, sorts, model)
        if key and sorts and key in sorts and sorts[key] is None:
            refused.append(key)
        return out
    list_query.sort_expression = spy
    try:
        for url, key in (("/api/reports/sales/bills", "mk"), ("/api/reports/sales/bills", "pv"),
                         ("/api/reports/stock", "pv"), ("/api/reports/stock", "pmc")):
            r = await client.get(url, headers=h, params={**PERIOD, "sort_by": key, "page_size": 5})
            assert r.status_code == 200, (url, r.text)
            assert all(x.get("markup") is None and x.get("purchase_value") is None
                       for x in r.json().get("items") or r.json().get("rows") or [])
    finally:
        list_query.sort_expression = real
    assert refused == ["mk", "pv", "pv", "pmc"]


async def _pages(client, h, url, params, size):
    """Every page of a sorted request, in order (as the screen and "Download All" read them)."""
    out, page = [], 1
    while True:
        r = await client.get(url, headers=h, params={**params, "page": page, "page_size": size})
        assert r.status_code == 200, r.text
        body = r.json()
        rows = body.get("items") if "items" in body else body["rows"]
        out += rows
        if len(out) >= body["total"] or not rows:
            return out, body
        page += 1


async def test_sorted_pages_cover_every_row_once_with_empties_last(client, admin_token):
    """Synthetic expenses, many ties: each sorted page continues the last one, no row repeats or goes missing,
    empty values come last both ways, and the totals do not depend on the order."""
    import uuid
    from decimal import Decimal as D
    from tests.test_expenses import added, body, category
    h = _h(admin_token)
    cid = await category(client, h)
    tag = uuid.uuid4().hex[:8]
    amounts = ["50", "20", "50", "75.5", "20", "50", "10", "99", "20", "50", "10", "75.5", "60", "50", "20", "5",
               "50", "88", "20", "50", "33"]
    for n, a in enumerate(amounts):
        await added(client, h, body(cid, amount=a, paid_to=f"P{tag}", bill_no="" if n % 4 == 0 else f"B{n:02d}",
                                    payments=[{"mode": "Cash" if n % 2 else "UPI", "amount": a}]))
    base = {"category_id": cid}
    _rows, plain = await _pages(client, h, "/api/expenses", base, 50)
    for direction in ("asc", "desc"):
        rows, last = await _pages(client, h, "/api/expenses", {**base, "sort_by": "amount", "sort_dir": direction}, 4)
        assert len(rows) == len(amounts) == len({r["id"] for r in rows})
        vals = [D(r["amount"]) for r in rows]
        assert vals == sorted(vals, reverse=direction == "desc")
        assert last["totals"] == plain["totals"]
        rows, _ = await _pages(client, h, "/api/expenses", {**base, "sort_by": "bill_no", "sort_dir": direction}, 4)
        bills = [r["bill_no"] for r in rows]
        filled = [b for b in bills if b]
        assert bills == filled + [""] * (len(bills) - len(filled)) and len(filled) == 15
        assert filled == sorted(filled, reverse=direction == "desc")
    # The same expenses in the Day Book report, sorted by Money out over pages of 4.
    q = {**PERIOD, "search": f"P{tag}", "source": "expense"}
    _r, plain = await _pages(client, h, "/api/reports/day-book", q, 50)
    for direction in ("asc", "desc"):
        rows, last = await _pages(client, h, "/api/reports/day-book", {**q, "sort_by": "out", "sort_dir": direction}, 4)
        assert len(rows) == len(amounts) == len({r["key"] for r in rows})
        outs = [D(r["money_out"]) for r in rows]
        assert outs == sorted(outs, reverse=direction == "desc")
        assert (last["money_in"], last["money_out"], last["count"]) == (plain["money_in"], plain["money_out"], plain["count"])


async def test_dealer_ledger_sort_keeps_each_entry_balance(client, admin_token):
    """Dealer Details -> Transactions: a header sort orders the entries only; every entry keeps the running
    balance of its place in posting order, and brought forward, totals and closing stay the same."""
    from decimal import Decimal as D
    from tests.test_dealer_ledger import _dealer
    from tests.test_dealer_transactions import _save, cash, opening
    h = _h(admin_token)
    did = await _dealer(client, h, credit_value="1000")
    for amount in ("100", "300", "200", "300"):
        await _save(client, h, did, [opening(value_by_money=amount)], payments=[cash(amount)])
    url = f"/api/dealers/{did}/ledger"
    plain, base = await _pages(client, h, url, {}, 50)
    running = {r["key"]: (r["running_value"], r["running_metal"]) for r in plain}
    assert [D(str(r["running_value"])) for r in plain] == [D("900"), D("600"), D("400"), D("100")]
    totals = ("brought_forward_value", "debit_value", "credit_value", "closing_value", "current_value")
    for key in ("dr_value", "running_value", "posting_date", "doc"):
        for direction in ("asc", "desc"):
            rows, last = await _pages(client, h, url, {"sort_by": key, "sort_dir": direction}, 2)
            assert {r["key"]: (r["running_value"], r["running_metal"]) for r in rows} == running
            assert len(rows) == len(plain) and [last[t] for t in totals] == [base[t] for t in totals]
            if key == "running_value":
                vals = [D(str(r["running_value"])) for r in rows]
                assert vals == sorted(vals, reverse=direction == "desc")
    # The default (no sort) is posting order, and the statement is unaffected.
    assert [r["key"] for r in plain] == [r["key"] for r in (await _pages(client, h, url, {}, 2))[0]]
