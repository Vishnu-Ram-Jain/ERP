"""Coupon Code phase 13 (ERP-DEV-094): the whole life of a lot, checked at every step, and people working at the same moment.

The concurrent tests also run on PostgreSQL (ci.yml): SQLite lets one person write at a time, which could hide a locking mistake.
"""
import asyncio
from decimal import Decimal as D

import pytest
import pytest_asyncio

from app.modules.coupons.models import CouponRedemption
from tests import _coupons as cp
from tests.test_coupons_printing import edit
from tests.test_coupons_redemption import cash, check, figures, redeem, rows
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import balance, bill, cancel, customer, piece_piece

pytestmark = pytest.mark.asyncio


class Shop:
    """A customer and three items of 5,000."""


@pytest_asyncio.fixture
async def shop(client, admin_token):
    s = Shop()
    s.h = _h(admin_token)
    ctx = await _ctx(client, s.h)
    s.customer = await customer(client, s.h)
    s.items = [await piece_piece(client, s.h, ctx, price="5000", purchase_value="3500") for _ in range(3)]
    return s


async def reprint(client, h, lot_id, coupon_id):
    return await cp.post(client, h, f"/lots/{lot_id}/print-requests", {"coupon_ids": [coupon_id], "reason": cp.REASON})


async def status(client, h, lot_id, serial) -> str:
    return (await cp.coupons(client, h, lot_id))[serial - 1]["status"]


# ================================================================= one lot, start to end
async def test_generate_100_print_40_cancel_60_use_one_twice(client, shop):
    h, day = shop.h, cp.TODAY.isoformat()
    lot = await cp.lot(client, h, 100)
    start = await figures(client, h)

    async def standing() -> tuple:
        """(printed, remaining, cancelled, valid, redeemed) of the lot page; the Coupon Report must say the same."""
        c = (await cp.reload(client, h, lot["id"]))["counts"]
        r = (await client.get("/api/coupons/report", headers=h, params={"date_from": day, "date_to": day, "search": lot["lot_no"],
                                                                      "sort_by": "generated", "sort_dir": "desc"})).json()
        row = next(x for x in r["items"] if x["lot_id"] == lot["id"])
        cancelled = c["cancelled_unprinted"] + c["cancelled_printed"]
        assert (row["printed"], row["unprinted"], row["cancelled"], row["unused"], row["redeemed"]) == (
            c["printed"], c["remaining"], cancelled, c["valid"], c["redeemed"])
        assert row["discount"] == f"{500 * c['redeemed']}.00"
        assert row["generated"] == 100 == sum(row[k] for k in ("unprinted", "waiting", "unused", "redeemed", "expired", "cancelled"))
        return c["printed"], c["remaining"], cancelled, c["valid"], c["redeemed"]

    async def moved() -> dict:
        """What the shop's reports gained since the lot was made."""
        now = await figures(client, h)
        return {k: now[f"reports/{k}"] - start.get(f"reports/{k}", D(0)) for k in (
            "sales.revenue.discount", "sales.revenue.taxable", "sales.revenue.gst", "profit-loss.net_sales")}
    nothing = dict.fromkeys(await moved(), D(0))
    sold = {"sales.revenue.discount": D(500), "sales.revenue.taxable": D(4500), "sales.revenue.gst": D(135),
            "profit-loss.net_sales": D(4500)}

    assert await standing() == (0, 100, 0, 0, 0)
    await cp.printed(client, h, lot["id"], 40)
    assert await standing() == (40, 60, 0, 40, 0)
    r = await client.post(f"{cp.URL}/lots/{lot['id']}/cancel-remaining", headers=h,
                          json={"expected_count": 60, "reason": cp.REASON})
    assert r.status_code == 200, r.text
    assert await standing() == (40, 0, 60, 40, 0) and await moved() == nothing      # a coupon alone is no money

    all_of_it = await cp.stored(lot["id"])
    code, withdrawn = all_of_it[0].code, all_of_it[40].code
    r = await redeem(client, h, withdrawn, bill(shop.customer, [shop.items[0]]))
    assert r.status_code == 409 and "cancelled" in r.json()["message"]

    first = await redeem(client, h, code, bill(shop.customer, [shop.items[0]], payments=cash("4000")))
    assert first.status_code == 201, first.text
    first = first.json()
    assert (first["taxable_value"], first["net_payable"], first["amount_due"]) == ("4500.00", "4635.00", "635.00")
    assert await balance(client, h, shop.customer) == D("-635.00")
    assert await standing() == (40, 0, 60, 39, 1) and await moved() == sold

    again = await redeem(client, h, code, bill(shop.customer, [shop.items[1]]))
    assert again.status_code == 409 and first["bill_no"] in again.json()["message"]
    assert await balance(client, h, shop.customer) == D("-635.00")
    assert await standing() == (40, 0, 60, 39, 1) and await moved() == sold

    r = await cancel(client, h, first["id"], items_returned=True, settlement="refund", refunds=cash("4000"))
    assert r.status_code == 200, r.text
    assert await balance(client, h, shop.customer) == 0
    assert await standing() == (40, 0, 60, 40, 0) and await moved() == nothing

    second = await redeem(client, h, code, bill(shop.customer, [shop.items[1]], payments=cash("4635")))
    assert second.status_code == 201, second.text
    assert await balance(client, h, shop.customer) == 0
    assert await standing() == (40, 0, 60, 39, 1) and await moved() == sold
    uses = (await client.get(f"{cp.URL}/redemptions", headers=h, params={"date_from": day, "date_to": day, "search": code})).json()
    assert [(u["bill_no"], bool(u["reversed_at"])) for u in uses["items"]] == [
        (second.json()["bill_no"], False), (first["bill_no"], True)] and uses["discount"] == "500.00"


async def test_each_half_of_an_edited_lot_gives_its_own_amount(client, shop):
    h = shop.h
    lot = await cp.lot(client, h, 2)
    await cp.printed(client, h, lot["id"], 1)
    r = await edit(client, h, lot, 1, amount="750")
    assert r.status_code == 200, r.text
    await cp.printed(client, h, lot["id"], 1)
    old, new = await cp.stored(lot["id"])
    for coupon, item, taxable in ((old, shop.items[0], "4500.00"), (new, shop.items[1], "4250.00")):
        s = await redeem(client, h, coupon.code, bill(shop.customer, [item]))
        assert s.status_code == 201 and s.json()["taxable_value"] == taxable, s.text


async def test_a_reprinted_coupon_still_works_once(client, shop):
    h = shop.h
    lot = await cp.lot(client, h, 1)
    await cp.printed(client, h, lot["id"], 1)
    coupon, = await cp.stored(lot["id"])
    r = await reprint(client, h, lot["id"], coupon.id)
    assert r.status_code == 201, r.text
    assert (await check(client, h, coupon.code)).status_code == 409               # nobody has said what came out
    assert (await cp.handover(client, h, r.json()["id"])).status_code == 200
    assert (await cp.answer(client, h, r.json()["id"])).status_code == 200
    assert [(await redeem(client, h, coupon.code, bill(shop.customer, [i]))).status_code for i in shop.items[:2]] == [201, 409]


# ================================================================= at the same moment
async def test_two_coupons_of_one_lot_at_once(client, shop):
    h = shop.h
    lot = await cp.lot(client, h, 2)
    await cp.printed(client, h, lot["id"], 2)
    a, b = await cp.stored(lot["id"])
    done = await asyncio.gather(redeem(client, h, a.code, bill(shop.customer, [shop.items[0]])),
                                redeem(client, h, b.code, bill(shop.customer, [shop.items[1]])))
    assert [r.status_code for r in done] == [201, 201], [r.text for r in done]
    assert len({r.json()["bill_no"] for r in done}) == 2
    assert await balance(client, h, shop.customer) == D("-9270.00")


async def test_a_bill_is_cancelled_while_its_coupon_is_tried_again(client, shop):
    h = shop.h
    lot = await cp.lot(client, h, 1)
    await cp.printed(client, h, lot["id"], 1)
    coupon, = await cp.stored(lot["id"])
    first = await redeem(client, h, coupon.code, bill(shop.customer, [shop.items[0]]))
    assert first.status_code == 201, first.text
    gone, tried = await asyncio.gather(cancel(client, h, first.json()["id"], items_returned=True),
                                       redeem(client, h, coupon.code, bill(shop.customer, [shop.items[1]])))
    assert gone.status_code == 200 and tried.status_code in (201, 409), (gone.text, tried.text)
    if tried.status_code == 409:                                                  # it came before the cancellation
        assert first.json()["bill_no"] in tried.json()["message"]
        tried = await redeem(client, h, coupon.code, bill(shop.customer, [shop.items[1]]))
        assert tried.status_code == 201, tried.text
    uses = await rows(CouponRedemption, CouponRedemption.coupon_id == coupon.id)
    assert [(u.sale_id, bool(u.reversed_at)) for u in uses] == [(first.json()["id"], True), (tried.json()["id"], False)]


async def test_a_coupon_is_reprinted_while_it_is_used(client, shop):
    h = shop.h
    lot = await cp.lot(client, h, 1)
    await cp.printed(client, h, lot["id"], 1)
    coupon, = await cp.stored(lot["id"])
    paper, sale = await asyncio.gather(reprint(client, h, lot["id"], coupon.id),
                                       redeem(client, h, coupon.code, bill(shop.customer, [shop.items[0]])))
    assert sorted((paper.status_code, sale.status_code)) == [201, 409], (paper.text, sale.text)
    assert await status(client, h, lot["id"], 1) == ("redeemed" if sale.status_code == 201 else "valid")
