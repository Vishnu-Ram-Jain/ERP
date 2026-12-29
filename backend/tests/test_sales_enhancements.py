"""Sales enhancements (owner approval 2026-12-12): ERP-DEV-067 employee on a bill, ERP-DEV-070
items added through Edit Bill, ERP-DEV-074 bill discount shared over the lines, ERP-DEV-075
own-product exchange (the shop's piece back into stock with its Tag Number)."""
import datetime as dt
from app.common.dates import business_today
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from tests import _employee
from tests._unique import uniq
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _db, _key, _set, bill, cancel, customer, piece_piece, saved, save, weight_pieces
from tests.test_sales_edit import edit, preview

pytestmark = pytest.mark.asyncio
D = Decimal


async def _employee_row(name: str, active: bool = True) -> int:
    from app.modules.branches.models import Branch
    from app.modules.employees.models import Employee

    async def q(s):
        branch = (await s.execute(select(Branch.id).order_by(Branch.id))).scalars().first()
        e = Employee(code=f"TSE-{uniq(6)}", name=name, contact_number="9000000998", branch_id=branch,
                     default_branch_id=branch, is_active=active, doj=dt.date(2026, 1, 1),
                     address1="Test address")
        s.add(e)
        await s.flush()
        return e.id
    return await _db(q)


async def _status(pid):
    from app.modules.inventory.models import Product
    return await _db(lambda s: s.scalar(select(Product.status).where(Product.id == pid)))


async def _detail(client, h, sid):
    r = await client.get(f"/api/sales/{sid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ ERP-DEV-067 employee
async def test_employee_is_required_saved_by_name_and_changed_by_an_edit(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, n=2)
    cust = await customer(client, h)
    r = await save(client, h, bill(cust, [a], employee_id=None))
    assert r.status_code == 422 and "employee_id" in r.json()["details"]["field_errors"]
    gone = await _employee_row("Left Employee", active=False)
    r = await save(client, h, bill(cust, [a], employee_id=gone))
    assert r.status_code == 422 and "active employee" in r.json()["details"]["field_errors"]["employee_id"]
    ctx = (await client.get("/api/sales/context", headers=h)).json()
    assert _employee.ID in {e["id"] for e in ctx["employees"]} and gone not in {e["id"] for e in ctx["employees"]}

    s = await saved(client, h, bill(cust, [a, b]))
    assert (s["employee_id"], s["employee_name"]) == (_employee.ID, _employee.NAME)
    # The name as saved stays when the employee is renamed.
    other = await _employee_row("Second Seller")
    from app.modules.employees.models import Employee
    await _db(lambda x: x.execute(update(Employee).where(Employee.id == other).values(name="Renamed Seller")))
    r = await edit(client, h, s, employee_id=other)
    assert r.status_code == 200, r.text
    assert r.json()["employee_name"] == "Renamed Seller"
    await _db(lambda x: x.execute(update(Employee).where(Employee.id == other).values(name="Renamed Again")))
    d = await _detail(client, h, s["id"])
    assert d["employee_name"] == "Renamed Seller"
    assert d["events"][-1]["details"]["employee"] == "Renamed Seller"
    rows = (await client.get("/api/sales", headers=h, params={"bill_no": s["bill_no"]})).json()["items"]
    assert rows[0]["employee_name"] == "Renamed Seller"
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()
    assert inv.get("invoice", inv)["employee_name"] == "Renamed Seller"


# ------------------------------------------------------------------ ERP-DEV-074 discount shares
async def test_bill_percent_discount_is_shared_over_the_lines(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    (w,) = await weight_pieces(client, h, c)              # 1,168.12
    pc = await piece_piece(client, h, c)                  # 500.00
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [w, pc], discount_mode="percent", discount_pct="2"))
    lines = s["items"]
    assert s["bill_discount"] == "33.36"
    assert [(i["discount_type"], i["discount_amount"], i["line_value"]) for i in lines] == [
        ("bill", "23.36", "1144.76"), ("bill", "10.00", "490.00")]
    assert sum(D(i["discount_amount"]) for i in lines) == D(s["bill_discount"])
    assert sum(D(i["line_value"]) for i in lines) == D(s["taxable_value"])      # GST base unchanged
    # Markup: the line values already carry the discount; the bill does not deduct it again.
    assert D(s["markup"]) == sum(D(i["markup"]) for i in lines)
    sold = (await client.get("/api/sales/items", headers=h, params={"bill_no": s["bill_no"]})).json()["items"]
    assert sorted((x["discount_type"], x["discount_amount"]) for x in sold) == [("bill", "10.00"), ("bill", "23.36")]
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()
    inv = inv.get("invoice", inv)
    assert [ln["discount"] for ln in inv["lines"]] == ["23.36", "10.00"]


async def test_final_amount_discount_is_shared_and_ends_the_bill_exactly(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    (w,) = await weight_pieces(client, h, c)
    pc = await piece_piece(client, h, c)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [w, pc], discount_mode="final", final_amount="1650"))
    assert s["bill_total"] == "1650.00"
    shares = [D(i["discount_amount"]) for i in s["items"]]
    assert sum(shares) == D(s["bill_discount"]) and all(i["discount_type"] == "bill" for i in s["items"])
    assert sum(D(i["line_value"]) for i in s["items"]) == D(s["taxable_value"])


# ------------------------------------------------------------------ ERP-DEV-070 add items
async def test_edit_adds_an_in_stock_piece_at_todays_rate_and_keeps_the_other_prices(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, n=2)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [a], discount_mode="percent", discount_pct="10",
                                    payments=[{"mode": "Cash", "amount": "100"}]))
    first = s["items"][0]
    p = await preview(client, h, s, add_lines=[{"product_id": b}], silver_rate="200")
    assert p["can_edit"] and p["silver_rate"] == "200.00" and [x["product_id"] for x in p["added"]] == [b]
    # 92.5 x 200 = 185.00/g; (6 + 0.3) x 185 = 1,165.50 + MC 90 = 1,255.50.
    assert p["added"][0]["sale_value"] == "1255.50"
    r = await edit(client, h, s, add_lines=[{"product_id": b, "delivered": False}], silver_rate="200")
    assert r.status_code == 200, r.text
    e = r.json()
    old, new = e["items"]
    assert (old["sale_value"], old["silver_rate"], old["line_rate"]) == (first["sale_value"], "185.00", "171.13")
    assert (new["sale_value"], new["silver_rate"], new["line_rate"], new["delivered"]) == (
        "1255.50", "200.00", "185.00", False)
    assert e["silver_rate"] == s["silver_rate"]                       # the header rate is kept
    assert e["subtotal"] == "2423.62" and e["bill_discount"] == "242.36"
    assert sum(D(i["discount_amount"]) for i in e["items"]) == D("242.36")
    assert D(e["amount_due"]) == D(e["net_payable"]) - D("100")       # the extra is due
    assert e["delivery_status"] == "partly_delivered"
    assert await _status(b) == "sold"
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()
    inv = inv.get("invoice", inv)
    assert [ln["silver_rate"] for ln in inv["lines"]] == ["185.00", "200.00"] and inv["revised_on"]
    assert inv["silver_rate"] == "185.00"                            # the one rate the invoice prints (owner 2026-12-24)


async def test_edit_add_refusals(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a, b = await weight_pieces(client, h, c, n=2)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [a], discount_mode="line",
                                    lines=[{"product_id": a, "discount_type": "pct", "discount_value": "0"}]))
    r = await edit(client, h, s, add_lines=[{"product_id": a}])
    assert r.status_code == 422 and "already on this bill" in r.text
    r = await edit(client, h, s, add_lines=[{"product_id": b}, {"product_id": b}])
    assert r.status_code == 422 and "more than once" in r.text
    r = await edit(client, h, s, add_lines=[{"product_id": b}], silver_rate="200")
    assert r.status_code == 422 and "line discount" in r.text            # a line-discount bill
    other = await saved(client, h, bill(cust, [b]))
    r = await edit(client, h, s, add_lines=[{"product_id": b, "discount_type": "pct", "discount_value": "0"}])
    assert r.status_code == 422 and other["bill_no"] in r.text            # sold on another bill


# ------------------------------------------------------------------ ERP-DEV-075 own-product exchange
async def test_own_product_exchange_lifecycle(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    (w,) = await weight_pieces(client, h, c)
    pc = await piece_piece(client, h, c)
    ann, ravi, sita = await customer(client, h), await customer(client, h), await customer(client, h)
    a = await saved(client, h, bill(ann, [w], discount_mode="percent", discount_pct="10"))
    line = a["items"][0]
    tag = line["tag_number"]
    assert line["line_value"] == "1051.31"                                # 1,168.12 - 116.81

    async def os_entries():
        today = business_today().isoformat()
        r = await client.get("/api/dashboard/summary", headers=h, params={"date_from": today, "date_to": today})
        assert r.status_code == 200, r.text
        e = r.json()["exchange"]
        return e["entries"], e["own_product_entries"], Decimal(e["own_product_value"])
    entries_before, own_before, own_value_before = await os_entries()

    look = await client.get("/api/sales/own-product", headers=h, params={"tag": tag})
    assert look.status_code == 200, look.text
    lk = look.json()
    assert (lk["source_value"], lk["net_wt"], lk["rate_per_g"], lk["source_bill_no"]) == (
        "1051.31", "6.000", "175.22", a["bill_no"])

    # Ravi (not the buyer) brings it back: value = 1,051.31 x 90 % = 946.18; no Silver Rate used.
    b = await saved(client, h, bill(ravi, [pc], silver_rate=None,
                                    exchange=[{"own_product": True, "tag_number": tag, "purity_pct": "90"}]))
    x = b["exchange"][0]
    assert (x["own_product"], x["status"], x["tag_number"], x["value"], x["rate_per_g"], x["source_value"]) == (
        True, "restocked", tag, "946.18", "175.22", "1051.31")
    assert b["exchange_value"] == "946.18"
    assert await _status(w) == "in_stock"                                 # the same asset, same Tag Number
    # not unprocessed old silver, but reported apart so the dashboard still reconciles (value + own = applied + excess)
    assert await os_entries() == (entries_before, own_before + 1, own_value_before + Decimal("946.18"))
    src = await _detail(client, h, a["id"])
    assert src["status"] == "active" and src["items"][0]["is_active"] and src["items"][0]["line_value"] == "1051.31"
    sold = (await client.get("/api/sales/items", headers=h, params={"tag_number": tag})).json()["items"]
    assert [r["bill_no"] for r in sold] == [a["bill_no"]]                 # the original sale stays

    # The original bill now stands: no cancel, the piece is not taken off, its value does not move.
    pv = (await client.get(f"/api/sales/{a['id']}/cancel-preview", headers=h)).json()
    assert not pv["can_cancel"] and any(b["bill_no"] in m for m in pv["blocked"])
    r = await edit(client, h, a, remove_product_ids=[w])
    assert r.status_code == 422 and "taken back" in r.text
    r = await edit(client, h, a, discount_pct="20")
    assert r.status_code == 422 and "taken back" in r.text
    # The same piece cannot be taken back twice while it is in stock.
    r = await save(client, h, bill(ravi, [], lines=[{"product_id": pc}],
                                   exchange=[{"own_product": True, "tag_number": tag, "purity_pct": "90"}]))
    assert r.status_code in (409, 422)

    # Sold again to Sita; then the exchange bill can no longer be reversed.
    c3 = await saved(client, h, bill(sita, [w]))
    sold = (await client.get("/api/sales/items", headers=h, params={"tag_number": tag})).json()["items"]
    assert sorted(r["bill_no"] for r in sold) == sorted([a["bill_no"], c3["bill_no"]])
    pv = (await client.get(f"/api/sales/{b['id']}/cancel-preview", headers=h)).json()
    assert not pv["can_cancel"] and any("no longer in stock" in m for m in pv["blocked"])
    # Sita's bill cancelled: the piece is back in stock, so the exchange bill can be cancelled,
    # and the piece goes back to sold on Ann's bill.
    r = await cancel(client, h, c3["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    r = await cancel(client, h, b["id"], items_returned=True, old_silver_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    assert r.json()["exchange"][0]["status"] == "cancelled"
    assert await _status(w) == "sold"
    assert (await _detail(client, h, a["id"]))["items"][0]["is_active"]
    pv = (await client.get(f"/api/sales/{a['id']}/cancel-preview", headers=h)).json()
    assert pv["can_cancel"], pv["blocked"]


async def test_own_product_refusals(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a1, a2 = await weight_pieces(client, h, c, n=2)
    cust = await customer(client, h)
    s = await saved(client, h, bill(cust, [a1, a2], lines=[{"product_id": a1, "delivered": False},
                                                            {"product_id": a2}]))
    t1, t2 = (i["tag_number"] for i in s["items"])
    r = await client.get("/api/sales/own-product", headers=h, params={"tag": t1})
    assert r.status_code == 409 and "not been delivered" in r.text
    r = await client.get("/api/sales/own-product", headers=h, params={"tag": "NO-SUCH-TAG"})
    assert r.status_code == 404
    (fresh,) = await weight_pieces(client, h, c)
    r = await save(client, h, bill(cust, [fresh], exchange=[
        {"own_product": True, "tag_number": t2, "purity_pct": "90"},
        {"own_product": True, "tag_number": t2, "purity_pct": "90"}]))
    assert r.status_code == 422 and "twice" in r.text
    r = await save(client, h, bill(cust, [fresh], exchange=[{"own_product": True, "tag_number": t2,
                                                             "purity_pct": "101"}]))
    assert r.status_code == 422
    # Nothing moved.
    assert await _status(a2) == "sold" and await _status(fresh) == "in_stock"
