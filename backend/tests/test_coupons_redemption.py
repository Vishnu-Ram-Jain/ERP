"""Coupons on sales bills (ERP-DEV-094 phase 9): checking, using, reversing. The owner's example runs through most of
them: items of 3,000 and 2,000, a coupon of 500, GST 3 %: 4,500 taxable, 135 GST, 4,635 to pay."""
import asyncio
import datetime as dt
from decimal import Decimal as D

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select, update
from sqlalchemy.exc import DBAPIError

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal, engine
from app.modules.coupons import hooks, lots, redemption
from app.modules.coupons.models import Coupon, CouponRedemption
from app.modules.customers.ledger import CustomerLedgerEntry
from app.modules.inventory.models import Product
from app.modules.sales.models import Sale, SaleEvent, SaleItem, SalePayment
from tests import _coupons as cp
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import (
    _key, balance, bill, cancel, customer, exchange_row, piece_piece, save, saved, weight_pieces,
)
from tests.test_sales_edit import edit, preview

pytestmark = pytest.mark.asyncio


def cash(amount):
    return [{"mode": "Cash", "amount": amount}]


class Shop:
    """A customer, items of 3,000 and 2,000, and a lot of three 500 coupons, two of them printed."""


@pytest_asyncio.fixture
async def shop(client, admin_token):
    s = Shop()
    s.h = _h(admin_token)
    s.c = await _ctx(client, s.h)
    s.customer = await customer(client, s.h)
    s.a = await piece_piece(client, s.h, s.c, price="3000", purchase_value="2000")
    s.b = await piece_piece(client, s.h, s.c, price="2000", purchase_value="1500")
    s.lot = await cp.lot(client, s.h, 3)
    await cp.printed(client, s.h, s.lot["id"], 2)
    s.coupons = await cp.stored(s.lot["id"])
    s.code = s.coupons[0].code
    return s


async def redeem(client, h, code, body, key=None):
    return await client.post("/api/coupons/bills", headers={**h, "Idempotency-Key": key or _key()},
                             json={"code": code, "bill": body})


async def check(client, h, code, subtotal="5000", **kw):
    return await client.post("/api/coupons/check", headers=h, json={
        "code": code, "subtotal": subtotal, "bill_date": cp.TODAY.isoformat(), "party_type": "customer", **kw})


async def used(client, shop, **kw) -> dict:
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a, shop.b], **kw))
    assert r.status_code == 201, r.text
    return r.json()


async def rows(model, *where) -> list:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(model).where(*where).order_by(model.id))).unique().scalars())


async def everything() -> dict:
    """How many rows the tables of a sale hold, and what is in stock: unchanged by anything refused. The record of the
    refusal itself is the one thing that is added (test_refused_codes_are_recorded)."""
    async with AsyncSessionLocal() as s:
        out = {m.__tablename__: (await s.execute(select(func.count()).select_from(m))).scalar_one()
               for m in (Sale, SaleItem, SalePayment, SaleEvent, CustomerLedgerEntry, CouponRedemption)}
        out["audit"] = (await s.execute(select(func.count()).select_from(AuditLog).where(
            AuditLog.action != "coupon.refused"))).scalar_one()
        out["stock"] = sorted((await s.execute(select(Product.id).where(Product.status == "in_stock"))).scalars())
        return out


async def status(client, shop, n=0) -> str:
    return (await cp.coupons(client, shop.h, shop.lot["id"]))[n]["status"]


def field(r) -> str:
    assert r.status_code == 422, r.text
    return r.json()["details"]["field_errors"]["coupon"]


# ================================================================= using a coupon
async def test_the_accountants_example(client, shop):
    offer = await check(client, shop.h, shop.code.lower().replace("-", " "))      # typed carelessly
    assert offer.status_code == 200, offer.text
    assert (offer.json()["code"], D(offer.json()["amount"])) == (shop.code, 500)

    s = await used(client, shop, payments=cash("4635"))
    assert (s["subtotal"], s["line_discount"], s["bill_discount"], s["taxable_value"]) == (
        "5000.00", "500.00", "0.00", "4500.00")
    assert (s["cgst"], s["sgst"], s["bill_total"], s["net_payable"]) == ("67.50", "67.50", "4635.00", "4635.00")
    assert (s["amount_paid"], s["amount_due"], s["payment_status"]) == ("4635.00", "0.00", "paid")
    assert [(i["discount_amount"], i["line_value"]) for i in s["items"]] == [("300.00", "2700.00"), ("200.00", "1800.00")]
    assert [i["markup"] for i in s["items"]] == ["700.00", "300.00"] and s["markup"] == "1000.00"
    # The coupon is never a payment.
    assert [(p["mode"], p["amount"]) for p in s["payments"]] == [("Cash", "4635.00")]
    inv = (await client.get(f"/api/sales/{s['id']}/invoice", headers=shop.h)).json()["invoice"]
    assert (inv["taxable_value"], inv["bill_total"]) == ("4500.00", "4635.00")

    use, = await rows(CouponRedemption, CouponRedemption.sale_id == s["id"])
    assert (use.coupon_id, use.amount, use.eligible_amount) == (shop.coupons[0].id, D(500), D(5000))
    assert use.customer_id == shop.customer and use.employee_id == s["employee_id"] and use.reversed_at is None
    log, = await cp.audit("coupon.redeem", use.coupon_id)
    assert log.after["bill_no"] == s["bill_no"] and shop.code not in str(log.after)
    assert await status(client, shop) == "redeemed"
    counts = (await cp.reload(client, shop.h, shop.lot["id"]))["counts"]
    assert (counts["printed"], counts["redeemed"], counts["valid"], counts["remaining"]) == (2, 1, 1, 1)
    history = (await client.get(f"/api/coupons/{use.coupon_id}/history", headers=shop.h)).json()
    assert history[-1]["what"] == f"Used on bill {s['bill_no']}: ₹500.00 off ₹5,000.00"


async def test_part_payment_in_several_modes(client, shop):
    s = await used(client, shop, payments=[{"mode": "UPI", "amount": "3000"}, {"mode": "Credit Card", "amount": "500"}])
    assert (s["net_payable"], s["amount_paid"], s["amount_due"], s["payment_status"]) == (
        "4635.00", "3500.00", "1135.00", "partly_paid")
    assert await balance(client, shop.h, shop.customer) == D("-1135.00")          # only the due, no coupon entry
    assert len(await rows(CustomerLedgerEntry, CustomerLedgerEntry.customer_id == shop.customer)) == 1


async def test_calculated_prices_igst_and_customer_balance(client, shop):
    w = await weight_pieces(client, shop.h, shop.c, n=2)
    await saved(client, shop.h, bill(shop.customer, [w[0]], exchange=[exchange_row()]))      # leaves a credit of 202.84
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [w[1]], supply="inter",
                                                     payments=[{"mode": "Customer Balance", "amount": "100"}]))
    assert r.status_code == 201, r.text
    s = r.json()
    assert (s["subtotal"], s["taxable_value"], s["igst"], s["bill_total"]) == ("1168.12", "668.12", "20.04", "688.16")
    assert (s["credit_used"], s["amount_due"]) == ("100.00", "588.16")


async def test_shares_add_up_to_the_paisa(client, shop):
    third = await piece_piece(client, shop.h, shop.c, price="999.99")
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a, third, shop.b]))
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["line_discount"] == "500.00" and sum(D(i["discount_amount"]) for i in s["items"]) == 500


async def on_bill(client, h, sale_id):
    r = await client.get(f"/api/coupons/by-bill/{sale_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_saved_bill_names_its_coupon(client, shop):
    s = await used(client, shop)
    seller, printer = await _user(client, shop.h, ["sale:read"]), await _user(client, shop.h, ["sale:create", "coupon:print"])
    for h in (shop.h, seller, printer):
        assert await on_bill(client, h, s["id"]) == {"code": shop.code}
    nobody = await _user(client, shop.h, ["coupon:read", "coupon:redeem"])        # may not see the bill itself either
    assert (await client.get(f"/api/coupons/by-bill/{s['id']}", headers=nobody)).status_code == 403
    assert (await client.get(f"/api/coupons/by-bill/{s['id']}")).status_code == 401
    # Taking an item back keeps the coupon on the bill, with the rest of its amount.
    e = await edit(client, shop.h, s, remove_product_ids=[shop.b], items_returned=True)
    assert e.status_code == 200 and e.json()["line_discount"] == "300.00"
    assert await on_bill(client, seller, s["id"]) == {"code": shop.code}
    # A cancelled bill still names it; the coupon may work again, so only its printers see the whole code.
    assert (await cancel(client, shop.h, s["id"], items_returned=True)).status_code == 200
    assert await on_bill(client, printer, s["id"]) == {"code": shop.code}
    hidden = (await on_bill(client, seller, s["id"]))["code"]
    assert hidden != shop.code and hidden.endswith(shop.code[-2:]) and "•" in hidden
    # Bills without a coupon, with and without line discounts, and no bill at all.
    line = {"product_id": shop.a, "discount_type": "amount", "discount_value": "100"}
    for b in (bill(shop.customer, [], lines=[line], discount_mode="line"), bill(shop.customer, [shop.b])):
        assert await on_bill(client, shop.h, (await saved(client, shop.h, b))["id"]) is None
    assert await on_bill(client, shop.h, 999_999) is None


REPORTS = ("reports/sales", "reports/profit-loss", "reports/day-book", "reports/customer-outstanding", "reports/employee-sales",
           "dashboard/summary")


async def figures(client, h) -> dict:
    """Every figure of the reports a sale moves, added up by its place in the report."""
    out: dict[str, D] = {}

    def walk(path, v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k not in ("rows", "items", "id", "key") and not k.endswith(("_id", "_pct", "page")) and "average" not in k:
                    walk(f"{path}.{k}", x)
        elif isinstance(v, list):
            for x in v:
                walk(path, x)
        elif not isinstance(v, bool):
            try:
                out[path] = out.get(path, D(0)) + D(str(v))
            except ArithmeticError:
                pass
    day = cp.TODAY.isoformat()
    for name in REPORTS:
        r = await client.get(f"/api/{name}", headers=h, params={"date_from": day, "date_to": day})
        assert r.status_code == 200, r.text
        walk(name, r.json())
    return out


async def test_reports_count_the_coupon_as_a_discount(client, shop):
    """A coupon bill moves every report exactly as the same bill with the same discounts typed in by hand."""
    async def effect(make):
        before = await figures(client, shop.h)
        s = await make()
        after = await figures(client, shop.h)
        return s, {k: after[k] - before.get(k, D(0)) for k in after if after[k] != before.get(k, D(0))}

    kw = {"payments": [{"mode": "Cash", "amount": "2000"}, {"mode": "UPI", "amount": "500"}], "exchange": silver("1000")}
    twins = [await piece_piece(client, shop.h, shop.c, price=p, purchase_value=v) for p, v in (("3000", "2000"), ("2000", "1500"))]
    other = await customer(client, shop.h, name="Twin")
    s, coupon = await effect(lambda: used(client, shop, **kw))
    _, typed = await effect(lambda: saved(client, shop.h, bill(other, [], discount_mode="line", lines=[
        {"product_id": p, "discount_type": "amount", "discount_value": v} for p, v in zip(twins, ("300", "200"))], **kw)))
    assert coupon == typed
    assert coupon["reports/sales.revenue.discount"] == 500 and coupon["reports/sales.revenue.taxable"] == 4500
    assert coupon["reports/sales.revenue.gst"] == 135 and coupon["reports/profit-loss.net_sales"] == 4500
    assert coupon["reports/profit-loss.gross_profit"] == 1000                     # 4,500 less a cost of 3,500
    assert coupon["reports/day-book.money_in"] == 2500                            # the money received, nothing else
    assert (s["net_payable"], s["amount_due"]) == ("3635.00", "1135.00")
    assert await balance(client, shop.h, shop.customer) == D("-1135.00") == await balance(client, shop.h, other)
    book = (await client.get("/api/reports/day-book", headers=shop.h, params={
        "date_from": cp.TODAY.isoformat(), "date_to": cp.TODAY.isoformat(), "search": s["bill_no"]})).json()
    assert sorted((x["mode"], x["money_in"]) for x in book["rows"]) == [("Cash", "2000.00"), ("UPI", "500.00")]


# ================================================================= refusals
async def test_coupons_that_cannot_be_used(client, shop, monkeypatch):
    body = bill(shop.customer, [shop.a, shop.b])

    async def refused(code, status_code, text):
        before = await everything()
        for r in (await check(client, shop.h, code), await redeem(client, shop.h, code, body)):
            assert r.status_code == status_code and text in r.json()["message"], r.text
        assert await everything() == before

    await refused("SLV-2222-2222", 404, "No coupon has this code")
    await refused("---", 404, "No coupon has this code")
    await refused(shop.coupons[2].code, 409, "never confirmed as printed")
    await cp.request(client, shop.h, shop.lot["id"], 1)                           # in a print nobody answered
    await refused(shop.coupons[2].code, 409, "never confirmed as printed")
    r = await client.post(f"/api/coupons/{shop.coupons[1].id}/cancel", headers=shop.h, json={"reason": cp.REASON})
    assert r.status_code == 200, r.text
    await refused(shop.coupons[1].code, 409, "was cancelled")
    later = await cp.lot(client, shop.h, 1, valid_from=(cp.TODAY + dt.timedelta(days=1)).isoformat())
    await cp.printed(client, shop.h, later["id"], 1)
    await refused((await cp.stored(later["id"]))[0].code, 409, "valid only from")
    reprint = await cp.request(client, shop.h, shop.lot["id"], coupon_ids=[shop.coupons[0].id], reason=cp.REASON)
    await refused(shop.code, 409, "reprint nobody has answered")
    assert (await cp.answer(client, shop.h, reprint["id"], "none", note="Not opened")).status_code == 200
    monkeypatch.setattr(redemption, "business_today", lambda: cp.UNTIL + dt.timedelta(days=1))
    await refused(shop.code, 409, f"expired on {cp.UNTIL:%d-%m-%Y}")
    monkeypatch.undo()
    assert await status(client, shop) == "valid"


async def test_today_and_the_bill_date_must_be_in_the_validity(client, shop, monkeypatch):
    yesterday = (cp.TODAY - dt.timedelta(days=1)).isoformat()
    body = bill(shop.customer, [shop.a, shop.b], bill_date=yesterday)
    for r in (await check(client, shop.h, shop.code, bill_date=yesterday), await redeem(client, shop.h, shop.code, body)):
        assert r.status_code == 409 and "bill date is outside" in r.json()["message"]
    monkeypatch.setattr(redemption, "business_today", lambda: cp.UNTIL)           # the last day still counts
    assert (await check(client, shop.h, shop.code)).status_code == 200


@pytest.mark.parametrize("price, accepted", [("499", False), ("500", False), ("500.01", True)])
async def test_the_coupon_must_be_below_the_subtotal(client, shop, price, accepted):
    piece = await piece_piece(client, shop.h, shop.c, price=price)
    before = await everything()
    c = await check(client, shop.h, shop.code, subtotal=price)
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [piece]))
    if accepted:
        assert c.status_code == 200 and r.status_code == 201
        assert (r.json()["taxable_value"], r.json()["bill_total"]) == ("0.01", "0.01")
    else:
        assert "must be less than the Subtotal" in field(c) and field(r) == field(c)
        assert await everything() == before


async def test_minimum_bill(client, shop):
    lot = await cp.lot(client, shop.h, 1, min_bill="2000")
    await cp.printed(client, shop.h, lot["id"], 1)
    code = (await cp.stored(lot["id"]))[0].code
    low = await piece_piece(client, shop.h, shop.c, price="1999.99")
    assert "at least 2,000.00" in field(await check(client, shop.h, code, subtotal="1999.99"))
    assert "at least 2,000.00" in field(await redeem(client, shop.h, code, bill(shop.customer, [low])))
    assert (await redeem(client, shop.h, code, bill(shop.customer, [shop.b]))).status_code == 201


async def test_dealers_and_b2b_bills(client, shop):
    before = await everything()
    r = await redeem(client, shop.h, shop.code, bill(shop.c["dealer"], [shop.a], party="dealer"))
    assert "not for dealers" in field(r)
    assert "not for dealers" in field(await check(client, shop.h, shop.code, party_type="dealer"))
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a], b2b=True, buyer_gstin="36AABCU9603R1ZW"))
    assert "B2B" in field(r) and "B2B" in field(await check(client, shop.h, shop.code, b2b=True))
    assert await everything() == before


async def test_never_on_a_product_order_bill(client, shop):
    """Owner 2026-12-22: an order's delivery bill takes no discounts, so no coupon either."""
    from tests import test_product_orders as po
    o = await po.ready(client, shop.h, shop.c, cust=shop.customer)
    ctx = (await client.get(f"/api/orders/{o['id']}/delivery", headers=shop.h)).json()
    piece = ctx["lines"][0]["product_id"]
    body = bill(shop.customer, [], order_id=o["id"], lines=[{"product_id": piece, "order_price": "6000"}])
    body.pop("silver_rate")
    before = await everything()
    assert field(await redeem(client, shop.h, shop.code, body)) == "A coupon cannot be used on a Product Order bill."
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [piece]))           # its piece, as an ordinary bill
    assert r.status_code in (409, 422) and o["order_no"] in r.text, r.text
    assert await everything() == before and await status(client, shop) == "valid"
    assert (await po.get(client, shop.h, o["id"]))["status"] == "ready"
    r = await po.deliver(client, shop.h, o, ["6000"], payments=po.cash("4000"))           # without the coupon it is delivered
    assert r.status_code == 201, r.text


async def test_never_with_another_discount(client, shop):
    before = await everything()
    lines = [{"product_id": shop.a, "discount_type": "pct", "discount_value": "0"}]
    for kw in ({"discount_mode": "percent", "discount_pct": "1"}, {"discount_mode": "final", "final_amount": "4000"},
               {"discount_mode": "line", "lines": lines}, {"lines": lines}):
        assert "another discount" in field(await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a], **kw)))
        if "discount_mode" in kw:
            assert "another discount" in field(await check(client, shop.h, shop.code, discount_mode=kw["discount_mode"]))
    # A second coupon has no place in the request at all.
    r = await client.post("/api/coupons/bills", headers={**shop.h, "Idempotency-Key": _key()}, json={
        "code": shop.code, "code2": shop.coupons[1].code, "bill": bill(shop.customer, [shop.a])})
    assert r.status_code == 422 and await everything() == before


def silver(value):
    return [{"gross_wt": "1", "purity_pct": "80", "rate_per_g": value}]


async def test_old_silver_may_cover_the_bill_but_not_exceed_it(client, shop):
    before = await everything()
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a, shop.b], exchange=silver("4635.01")))
    assert "0.01 more than the bill after the coupon" in field(r)
    for kw in ({"excess_settlement": "cash", "excess_payout_mode": "Cash"}, {"excess_settlement": "credit"}):
        assert "more than the bill" in field(await redeem(client, shop.h, shop.code, bill(
            shop.customer, [shop.a, shop.b], exchange=silver("6000"), **kw)))
    assert await everything() == before and await status(client, shop) == "valid"
    s = await used(client, shop, exchange=silver("4635"))
    assert (s["taxable_value"], s["net_payable"], s["exchange_excess"], s["payment_status"]) == (
        "4500.00", "0.00", "0.00", "paid")


async def test_old_silver_below_the_bill(client, shop):
    s = await used(client, shop, exchange=silver("4000"), payments=cash("635"))
    assert (s["bill_total"], s["exchange_value"], s["net_payable"], s["amount_due"]) == (
        "4635.00", "4000.00", "635.00", "0.00")


async def test_permissions(client, shop):
    body = bill(shop.customer, [shop.a])
    for codes, allowed in ((["sale:create", "sale:read"], False), (["coupon:redeem"], False),
                           (["coupon:redeem", "sale:create"], True)):
        h = await _user(client, shop.h, codes)
        assert (await check(client, h, shop.code)).status_code == (200 if allowed else 403)
        assert (await redeem(client, h, shop.code, body)).status_code == (201 if allowed else 403)


# ================================================================= what is recorded
async def last_audit() -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(func.max(AuditLog.id)))).scalar_one() or 0


async def test_refused_codes_are_recorded(client, shop):
    h = await _user(client, shop.h, ["coupon:redeem", "sale:create"])
    me = (await client.get("/api/auth/me", headers=h)).json()["id"]
    start, body = await last_audit(), bill(shop.customer, [shop.a, shop.b])

    async def new() -> list[AuditLog]:
        return await rows(AuditLog, AuditLog.id > start, AuditLog.action == "coupon.refused")
    # A code nobody issued: who, when, why, and only its last two characters.
    assert (await check(client, h, "slv 2222 2234")).status_code == 404
    assert (await redeem(client, h, "SLV-2222-2234", body)).status_code == 404
    one, two = await new()
    assert one.after == two.after == {"code": "•" * 9 + "34", "reason": "No coupon has this code. Check the code and enter it again."}
    assert (one.actor_user_id, one.entity_type, one.entity_id) == (me, "coupon", None) and one.created_at
    # A coupon that exists but cannot be used is named by its lot and number.
    unprinted = shop.coupons[2]
    assert (await redeem(client, h, unprinted.code, body)).status_code == 409
    log = (await new())[-1]
    assert (log.entity_id, log.after) == (unprinted.id, {
        "lot_no": shop.lot["lot_no"], "serial": 3, "reason": "This coupon was never confirmed as printed, so it cannot be used."})
    # A bill the coupon does not fit, a refused payment and an accepted coupon are no refused codes.
    assert (await check(client, h, shop.code, subtotal="400")).status_code == 422
    assert (await redeem(client, h, shop.code, bill(shop.customer, [shop.a], b2b=True, buyer_gstin="36AABCU9603R1ZW"))).status_code == 422
    assert (await redeem(client, h, shop.code, {**body, "payments": cash("9999")})).status_code == 422
    assert (await check(client, h, shop.code)).status_code == 200
    s = await redeem(client, h, shop.code, body)
    assert s.status_code == 201 and len(await new()) == 3
    # Used already: the attempt shows in the coupon's history, with the bill that used it.
    assert (await check(client, h, shop.code)).status_code == 409
    history = (await client.get(f"/api/coupons/{shop.coupons[0].id}/history", headers=shop.h)).json()
    refused, = [x for x in history if x["what"] == "Refused on a bill"]
    assert refused["note"] == f"This coupon was already used on bill {s.json()['bill_no']}. A coupon works once."
    assert refused["by"] and refused["at"]


async def test_every_action_is_recorded_without_the_code(client, shop):
    """One coupon lot through everything a person can do to it: each action leaves its record, with who did it."""
    h, start = shop.h, await last_audit()
    me = (await client.get("/api/auth/me", headers=h)).json()["id"]
    fmt = (await client.get("/api/coupons/format", headers=h)).json()
    new = {k: fmt[k] for k in ("prefix", "random_length", "charset", "separator", "group_size")}
    new["random_length"] = 9 if fmt["random_length"] != 9 else 10
    if new["charset"] == "digits":
        new["random_length"] = 11 if fmt["random_length"] != 11 else 12
    r = await client.put("/api/coupons/format", headers=h, json={**new, "base_version": fmt["version"]})
    assert r.status_code == 200, r.text
    d = (await client.get("/api/coupons/design", headers=h)).json()
    r = await client.put("/api/coupons/design", headers=h, json={"base_version": d["version"], "design": {
        **d["design"], "terms": d["design"]["terms"] + "."}})
    assert r.status_code == 200, r.text

    lot = await cp.lot(client, h, 4)
    await cp.printed(client, h, lot["id"], 2)                                     # request, handover, outcome
    used_one, spoiled, *_ = await cp.stored(lot["id"])
    s = await redeem(client, h, used_one.code, bill(shop.customer, [shop.a]))
    assert s.status_code == 201, s.text
    assert (await check(client, h, used_one.code)).status_code == 409
    assert (await cancel(client, h, s.json()["id"], items_returned=True)).status_code == 200
    terms = {k: v for k, v in cp.body(amount="600").items() if k != "quantity"}
    for method, path, body in (
            ("POST", f"/{spoiled.id}/cancel", {"reason": cp.REASON}),
            ("PUT", f"/lots/{lot['id']}/note", {"note": "For the counter"}),
            ("PUT", f"/lots/{lot['id']}/terms", {**terms, "base_version": 1, "expected_count": 2, "reason": cp.REASON}),
            ("POST", f"/lots/{lot['id']}/cancel-remaining", {"expected_count": 2, "reason": cp.REASON})):
        r = await client.request(method, f"/api/coupons{path}", headers=h, json=body)
        assert r.status_code == 200, (path, r.text)

    logs = await rows(AuditLog, AuditLog.id > start, AuditLog.action.like("coupon%"))
    assert sorted(x.action for x in logs) == sorted([
        "coupon_format.update", "coupon_design.update", "coupon_lot.generate", "coupon_print.request", "coupon_print.handover",
        "coupon_print.outcome", "coupon.redeem", "coupon.refused", "coupon.use_reversed", "coupon.cancel", "coupon_lot.note",
        "coupon_lot.terms", "coupon_lot.cancel_remaining"])
    assert {x.actor_user_id for x in logs} == {me} and all(x.created_at for x in logs)
    everything_said = " ".join(f"{x.before} {x.after}" for x in await rows(AuditLog, AuditLog.id > start))
    for c in await cp.stored(lot["id"]):
        assert c.code not in everything_said and c.code_key not in everything_said


# ================================================================= once only
async def test_two_employees_use_the_same_coupon_at_once(client, shop):
    codes = ["coupon:redeem", "sale:create", "sale:read"]
    one, two = await _user(client, shop.h, codes), await _user(client, shop.h, codes)
    other = await customer(client, shop.h, name="Second")
    a, b = await asyncio.gather(redeem(client, one, shop.code, bill(shop.customer, [shop.a])),
                                redeem(client, two, shop.code, bill(other, [shop.b])))
    assert sorted((a.status_code, b.status_code)) == [201, 409], (a.text, b.text)
    won, lost = (a, b) if a.status_code == 201 else (b, a)
    assert f"already used on bill {won.json()['bill_no']}" in lost.json()["message"]
    assert len(await rows(CouponRedemption, CouponRedemption.coupon_id == shop.coupons[0].id)) == 1
    # The refused bill left nothing behind: its piece is still for sale, its customer owes nothing.
    piece, party = (shop.b, other) if won is a else (shop.a, shop.customer)
    assert await balance(client, shop.h, party) == 0
    refused, = await cp.audit("coupon.refused", shop.coupons[0].id)               # the loser's attempt is on record
    assert won.json()["bill_no"] in refused.after["reason"]
    assert (await save(client, shop.h, bill(party, [piece]))).status_code == 201


async def test_the_database_itself_refuses_a_second_use(client, shop, monkeypatch):
    s = await used(client, shop)
    piece = await piece_piece(client, shop.h, shop.c, price="900")
    before = await everything()

    async def missed(*_):
        return None
    monkeypatch.setattr(redemption, "_check_coupon", missed)                      # as if the program had not noticed
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [piece]))
    assert r.status_code == 409 and f"already used on bill {s['bill_no']}" in r.json()["message"]
    assert await everything() == before
    # Nor can its record be changed or removed.
    use, = await rows(CouponRedemption, CouponRedemption.sale_id == s["id"])
    table = CouponRedemption.__table__
    for stmt in (update(table).where(table.c.id == use.id).values(amount=D(1)), table.delete().where(table.c.id == use.id)):
        async with AsyncSessionLocal() as db:
            with pytest.raises(DBAPIError):
                await db.execute(stmt)


async def test_saving_twice_uses_the_coupon_once(client, shop):
    key, body = _key(), bill(shop.customer, [shop.a, shop.b], payments=cash("1000"))
    first = await redeem(client, shop.h, shop.code, body, key)
    before = await everything()
    again = await redeem(client, shop.h, shop.code, body, key)
    assert (first.status_code, again.status_code) == (201, 201) and again.json() == first.json()
    assert again.headers["Idempotent-Replayed"] == "true" and "Idempotent-Replayed" not in first.headers
    # The same key for anything else is refused: another body, another coupon, the bill without its coupon.
    for r in (await redeem(client, shop.h, shop.code, {**body, "remark": "changed"}, key),
              await redeem(client, shop.h, shop.coupons[1].code, body, key), await save(client, shop.h, body, key)):
        assert r.status_code == 409 and r.json()["code"] == "idempotency_conflict", r.text
    assert await everything() == before
    # A bill saved without a coupon cannot be repeated with one.
    c, plain = await piece_piece(client, shop.h, shop.c, price="900"), _key()
    assert (await save(client, shop.h, bill(shop.customer, [c]), plain)).status_code == 201
    r = await redeem(client, shop.h, shop.coupons[1].code, bill(shop.customer, [c]), plain)
    assert r.status_code == 409 and r.json()["code"] == "idempotency_conflict"
    assert await status(client, shop, 1) == "valid"
    r = await client.post("/api/coupons/bills", headers=shop.h, json={"code": shop.code, "bill": body})
    assert r.status_code == 422 and "Idempotency-Key" in r.json()["message"]


async def test_a_repeat_after_the_bill_was_edited_still_returns_it(client, shop):
    key, body = _key(), bill(shop.customer, [shop.a, shop.b])
    first = (await redeem(client, shop.h, shop.code, body, key)).json()
    assert (await edit(client, shop.h, first, remove_product_ids=[shop.b], items_returned=True)).status_code == 200
    again = await redeem(client, shop.h, shop.code, body, key)
    assert again.status_code == 201 and again.json()["id"] == first["id"] and again.json()["bill_total"] == "2781.00"


async def test_the_same_save_sent_twice_at_once(client, shop):
    key, body = _key(), bill(shop.customer, [shop.a, shop.b])
    a, b = await asyncio.gather(*(redeem(client, shop.h, shop.code, body, key) for _ in range(2)))
    assert (a.status_code, b.status_code) == (201, 201) and a.json()["id"] == b.json()["id"]
    assert len(await rows(CouponRedemption, CouponRedemption.sale_id == a.json()["id"])) == 1


# ================================================================= all or nothing
async def broken(*_, **__):
    raise RuntimeError("disk full")


async def test_a_failed_save_leaves_no_bill_and_a_usable_coupon(client, shop, monkeypatch):
    before = await everything()
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a, shop.b], payments=cash("5000")))
    assert r.status_code == 422 and "more than the Net Payable (4,635.00)" in r.json()["message"]
    assert await everything() == before

    monkeypatch.setattr(redemption, "record_audit", broken)                       # the very last step before the commit
    with pytest.raises(RuntimeError, match="disk full"):
        await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a, shop.b], payments=cash("4635")))
    monkeypatch.undo()
    assert await everything() == before and await status(client, shop) == "valid"
    assert (await used(client, shop))["bill_total"] == "4635.00"


async def test_a_price_that_changes_while_saving(client, shop, monkeypatch):
    before = await everything()

    async def stale(*_):
        return [D("3000.00"), D("2100.00")]
    monkeypatch.setattr(redemption, "_sale_values", stale)
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a, shop.b]))
    assert r.status_code == 409 and "price of an item changed" in r.json()["message"]
    assert await everything() == before


# ================================================================= cancelling and editing the bill
async def test_cancelling_the_bill_gives_the_coupon_back(client, shop):
    s = await used(client, shop, payments=cash("3000"))
    r = await cancel(client, shop.h, s["id"], items_returned=True, settlement="refund", refunds=cash("3000"))
    assert r.status_code == 200, r.text                                           # only money paid is refunded
    use, = await rows(CouponRedemption, CouponRedemption.sale_id == s["id"])
    assert use.reversed_at and use.reversed_by and use.reversal_reason == "Customer changed mind" and use.reversal_event_id
    assert await balance(client, shop.h, shop.customer) == 0
    log, = await cp.audit("coupon.use_reversed", use.coupon_id)
    assert log.after["bill_no"] == s["bill_no"] and log.after["in_date"] is True and shop.code not in str(log.after)
    assert await status(client, shop) == "valid"
    again = await used(client, shop)                                              # the same pieces, the same coupon
    assert again["id"] != s["id"] and await status(client, shop) == "redeemed"
    uses = await rows(CouponRedemption, CouponRedemption.coupon_id == use.coupon_id)
    assert [bool(u.reversed_at) for u in uses] == [True, False]
    what = [x["what"] for x in (await client.get(f"/api/coupons/{use.coupon_id}/history", headers=shop.h)).json()]
    assert what[-3:] == [f"Used on bill {s['bill_no']}: ₹500.00 off ₹5,000.00",
                         f"Bill {s['bill_no']} cancelled: the use was reversed",
                         f"Used on bill {again['bill_no']}: ₹500.00 off ₹5,000.00"]


async def test_cancelling_after_the_expiry_does_not_revive_it(client, shop, monkeypatch):
    s = await used(client, shop)
    for module in (hooks, lots, redemption):
        monkeypatch.setattr(module, "business_today", lambda: cp.UNTIL + dt.timedelta(days=1))
    assert (await cancel(client, shop.h, s["id"], items_returned=True)).status_code == 200
    use, = await rows(CouponRedemption, CouponRedemption.sale_id == s["id"])
    assert use.reversed_at and (await cp.audit("coupon.use_reversed", use.coupon_id))[-1].after["in_date"] is False
    assert await status(client, shop) == "expired"
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a]))
    assert r.status_code == 409 and "expired on" in r.json()["message"]


async def test_a_cancellation_that_fails_keeps_the_coupon_used(client, shop, monkeypatch):
    s = await used(client, shop, payments=cash("3000"))
    before = await everything()
    monkeypatch.setattr(hooks, "record_audit", broken)
    with pytest.raises(RuntimeError, match="disk full"):
        await cancel(client, shop.h, s["id"], items_returned=True, settlement="credit")
    monkeypatch.undo()
    assert await everything() == before
    assert (await client.get(f"/api/sales/{s['id']}", headers=shop.h)).json()["status"] == "active"
    use, = await rows(CouponRedemption, CouponRedemption.sale_id == s["id"])
    assert use.reversed_at is None and await status(client, shop) == "redeemed"


async def test_returning_one_item_refunds_its_discounted_value(client, shop):
    s = await used(client, shop, payments=cash("4635"))
    p = await preview(client, shop.h, s, remove_product_ids=[shop.b])
    assert (p["bill_total"], p["money_excess"]) == ("2781.00", "1854.00")
    r = await edit(client, shop.h, s, remove_product_ids=[shop.b], items_returned=True, settlement="refund",
                   refunds=cash("1854"))
    assert r.status_code == 200, r.text
    e = r.json()
    assert (e["subtotal"], e["line_discount"], e["taxable_value"], e["bill_total"]) == (
        "3000.00", "300.00", "2700.00", "2781.00")
    use, = await rows(CouponRedemption, CouponRedemption.sale_id == s["id"])
    assert (use.amount, use.reversed_at) == (D(500), None) and await status(client, shop) == "redeemed"
    # Cancelling what is left still gives the coupon back.
    assert (await cancel(client, shop.h, s["id"], items_returned=True, settlement="credit")).status_code == 200
    assert await status(client, shop) == "valid"


async def test_a_piece_taken_back_later_starts_from_its_discounted_value(client, shop):
    w = (await weight_pieces(client, shop.h, shop.c))[0]                          # 1,168.12 + 2,000
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [w, shop.b]))
    assert r.status_code == 201, r.text
    item = next(i for i in r.json()["items"] if i["product_id"] == w)
    assert (item["sale_value"], item["discount_amount"], item["line_value"]) == ("1168.12", "184.36", "983.76")
    own = await client.get("/api/sales/own-product", headers=shop.h, params={"tag": item["tag_number"]})
    assert own.status_code == 200, own.text
    assert own.json()["source_value"] == item["line_value"]


async def test_edit_bill_never_adds_a_second_discount(client, shop):
    s = await used(client, shop)
    extra = await piece_piece(client, shop.h, shop.c, price="1000")
    line = {"product_id": extra, "discount_type": "amount", "discount_value": "100"}
    assert "this bill has a coupon" in (await preview(client, shop.h, s, add_lines=[line]))["error"]
    before = await everything()
    r = await edit(client, shop.h, s, add_lines=[line])
    assert r.status_code == 422 and "this bill has a coupon" in r.json()["message"]
    for kw in ({"discount_mode": "percent", "discount_pct": "5"}, {"discount_mode": "none"}):
        assert (await edit(client, shop.h, s, **kw)).status_code == 422           # the coupon's shares stay
    assert await everything() == before
    r = await edit(client, shop.h, s, add_lines=[{**line, "discount_value": "0"}])
    assert r.status_code == 200, r.text
    assert (r.json()["subtotal"], r.json()["line_discount"], r.json()["bill_total"]) == ("6000.00", "500.00", "5665.00")
    assert await status(client, shop) == "redeemed"


# ================================================================= the coupon's own screens
async def test_a_used_coupon_cannot_be_cancelled_or_reprinted(client, shop):
    s = await used(client, shop)
    cid = shop.coupons[0].id
    r = await client.post(f"/api/coupons/{cid}/cancel", headers=shop.h, json={"reason": cp.REASON})
    assert r.status_code == 409 and f"used on bill {s['bill_no']}" in r.json()["message"]
    r = await cp.post(client, shop.h, f"/lots/{shop.lot['id']}/print-requests", {"coupon_ids": [cid], "reason": cp.REASON})
    assert r.status_code == 409 and "already used" in r.json()["message"]
    assert (await cancel(client, shop.h, s["id"], items_returned=True)).status_code == 200
    r = await client.post(f"/api/coupons/{cid}/cancel", headers=shop.h, json={"reason": cp.REASON})
    assert r.status_code == 200 and await status(client, shop) == "cancelled"
    r = await redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a]))
    assert r.status_code == 409 and "was cancelled" in r.json()["message"]


async def test_cancelling_and_using_a_coupon_at_once(client, shop):
    r, c = await asyncio.gather(
        redeem(client, shop.h, shop.code, bill(shop.customer, [shop.a])),
        client.post(f"/api/coupons/{shop.coupons[0].id}/cancel", headers=shop.h, json={"reason": cp.REASON}))
    assert (r.status_code, c.status_code) in ((201, 409), (409, 200)), (r.text, c.text)
    coupon, = await rows(Coupon, Coupon.id == shop.coupons[0].id)
    uses = await rows(CouponRedemption, CouponRedemption.coupon_id == coupon.id)
    assert (coupon.cancelled_at is None) == bool(uses)


# ================================================================= bills without a coupon
async def test_a_bill_without_a_coupon_never_reads_the_coupon_tables(client, shop):
    seen: list[str] = []

    def listen(conn, cursor, statement, *_):
        seen.append(statement)
    event.listen(engine.sync_engine, "before_cursor_execute", listen)
    try:
        s = await saved(client, shop.h, bill(shop.customer, [shop.a, shop.b], payments=cash("5150")))
        e = await edit(client, shop.h, s, remove_product_ids=[shop.b], items_returned=True, settlement="credit")
        x = await cancel(client, shop.h, s["id"], items_returned=True, settlement="credit")
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", listen)
    assert (e.status_code, x.status_code) == (200, 200), (e.text, x.text)
    assert len(seen) > 50 and not [q for q in seen if "coupon" in q]
    # A bill with ordinary line discounts is edited and cancelled as before.
    line = {"discount_type": "amount", "discount_value": "100"}
    s = await saved(client, shop.h, bill(shop.customer, [], lines=[{"product_id": shop.a, **line}], discount_mode="line"))
    e = await edit(client, shop.h, s, add_lines=[{"product_id": shop.b, **line}])
    assert e.status_code == 200 and e.json()["line_discount"] == "200.00"
    assert (await cancel(client, shop.h, s["id"], items_returned=True)).status_code == 200
