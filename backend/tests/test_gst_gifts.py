"""Gifts given with a bill or a scheme chit (GST Phase 1B, section 3.11; worked example 12): one record and one register,
the piece leaves stock once, its cost is counted once, and no sale is made."""
import asyncio
import uuid
from decimal import Decimal

import pytest

from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from app.common.dates import business_today
from tests.test_sales import _set, balance, bill, cancel, customer, save, saved, weight_pieces
from tests.test_savings_scheme import chit
from tests.test_tagging_phase3 import _stored

pytestmark = pytest.mark.asyncio
D = Decimal
TODAY = str(business_today())


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


def key(h):
    return {**h, "Idempotency-Key": f"gift-{uuid.uuid4().hex}"}


async def give(client, h, sale_id, status=201, headers=None, **body):
    r = await client.post(f"/api/sales/{sale_id}/gifts", headers=headers or key(h), json=body)
    assert r.status_code == status, r.text
    return r.json()


async def back(client, h, sale_id, gift_id, status=200):
    r = await client.post(f"/api/sales/{sale_id}/gifts/{gift_id}/cancel", headers=key(h), json={"reason": "The gift came back"})
    assert r.status_code == status, r.text
    return r.json()


async def pl(client, h):
    return (await client.get("/api/reports/profit-loss", headers=h, params={"date_from": TODAY, "date_to": TODAY})).json()


async def register(client, h, **params):
    r = await client.get("/api/reports/scheme/gifts", headers=h, params={"date_from": TODAY, "date_to": TODAY, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def setup(client, h):
    """A bill of one piece, and two more pieces in stock with a cost of 300 each."""
    c = await _ctx(client, h)
    sold, *others = await weight_pieces(client, h, c, 3)
    for p in others:
        await _set(p, purchase_value=D("300"))
    cust = await customer(client, h)
    return cust, await saved(client, h, bill(cust, [sold])), [await _stored(p) for p in others]


async def test_a_tagged_gift_leaves_stock_and_costs_once(client, h):
    """Example 12: the piece of 300 is given: Gifts given 300, no sale, no balance, no invoice line; cancelled: all back."""
    cust, s, (piece, other) = await setup(client, h)
    before, money = await pl(client, h), await balance(client, h, cust)
    invoice = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    (g,) = await give(client, h, s["id"], tag_number=piece.tag_number.lower())
    assert (g["tagged"], g["unit_cost"], g["quantity"], g["recipient_name"]) == (True, "300.00", 1, s["party_name"])
    assert (await _stored(piece.id)).status == "gifted"
    after = await pl(client, h)
    assert D(after["gifts_given"]) - D(before["gifts_given"]) == 300
    assert D(before["net_profit"]) - D(after["net_profit"]) == 300
    assert [after[k] for k in ("net_sales", "known_cost", "gross_profit", "expenses", "bills")] == [
        before[k] for k in ("net_sales", "known_cost", "gross_profit", "expenses", "bills")]
    assert sum(D(m["gifts_given"]) for m in after["by_month"]) == D(after["gifts_given"])
    assert await balance(client, h, cust) == money
    # The invoice is the same, and is not shown as revised.
    now = (await client.get(f"/api/sales/{s['id']}/invoice", headers=h)).json()["invoice"]
    assert now == invoice and now["revised_on"] is None
    # It is out of every stock operation.
    r = await save(client, h, bill(cust, [piece.id]))
    assert r.status_code == 422 and "given as a gift" in r.text
    r = await client.get("/api/sales/sellable", headers=h, params={"tag": piece.tag_number})
    assert r.status_code == 409 and "given as a gift" in r.text, r.text
    assert (await client.delete(f"/api/inventory/{piece.id}", headers=h, params={"reason": "Wrongly entered"})).status_code == 409
    r = await client.get("/api/inventory", headers=h, params={"status": "gifted", "search": piece.tag_number})
    assert r.json()["total"] == 1
    assert "given" in (await give(client, h, s["id"], status=422, tag_number=piece.tag_number))["message"]
    # Back in stock, once; the record stays.
    (g,) = await back(client, h, s["id"], g["id"])
    assert (g["status"], (await _stored(piece.id)).status) == ("cancelled", "in_stock")
    assert (await pl(client, h))["gifts_given"] == before["gifts_given"]
    await back(client, h, s["id"], g["id"], status=409)
    await give(client, h, s["id"], tag_number=piece.tag_number)                          # and may be given again


async def test_a_bought_gift_shows_its_cost_but_is_not_counted_again(client, h):
    name = f"Steel cup {uuid.uuid4().hex[:6]}"
    r = await client.post("/api/gst/gift-items", headers=h, json={"name": name, "hsn_code": "7323", "gst_rate": "5", "usual_cost": "80"})
    assert r.status_code == 201, r.text
    item = next(i for i in r.json() if i["name"] == name)
    r = await client.post("/api/gst/gift-items", headers=h, json={"name": name.upper(), "hsn_code": "7323", "gst_rate": "5"})
    assert r.status_code == 409 and "already" in r.json()["message"]
    cust, s, _ = await setup(client, h)
    before = await pl(client, h)
    (g,) = await give(client, h, s["id"], gift_item_id=item["id"], quantity=2, remarks="With the first bill")
    assert (g["item"], g["hsn_code"], g["unit_cost"], g["tagged"]) == (name, "7323", "80.00", False)
    assert (await pl(client, h))["gifts_given"] == before["gifts_given"]
    # The master changes; the gift keeps what it was.
    r = await client.put(f"/api/gst/gift-items/{item['id']}", headers=h, json={
        "name": name, "hsn_code": "7323", "gst_rate": "12", "usual_cost": "95", "is_active": False})
    assert r.status_code == 200, r.text
    row = next(x for x in (await register(client, h, search=name))["items"])
    assert (row["bill_no"], row["chit_id"], row["unit_cost"], row["gst_amount"]) == (s["bill_no"], None, "80.00", "8.00")
    assert "in use" in (await give(client, h, s["id"], status=422, gift_item_id=item["id"]))["message"]
    # The cost is for the holders of the cost permission.
    clerk = await _user(client, h, ["sale:read", "scheme_gift:issue", "report:scheme"])
    assert (await client.get(f"/api/sales/{s['id']}/gifts", headers=clerk)).json()[0]["unit_cost"] is None
    assert all(i["usual_cost"] is None for i in (await client.get("/api/gst/gift-items", headers=clerk)).json())
    assert (await register(client, clerk, search=name))["items"][0]["unit_cost"] is None
    assert (await client.post("/api/gst/gift-items", headers=clerk, json={"name": "x", "hsn_code": "7323", "gst_rate": "5"})).status_code == 403


async def test_an_unknown_cost_is_never_taken_as_zero(client, h):
    _, s, (piece, _) = await setup(client, h)
    await _set(piece.id, purchase_value=None)
    before = await pl(client, h)
    (g,) = await give(client, h, s["id"], tag_number=piece.tag_number)
    after = await pl(client, h)
    assert g["unit_cost"] is None and after["gifts_given"] == before["gifts_given"]
    assert after["is_complete"] is False and piece.tag_number in after["warning"]
    await back(client, h, s["id"], g["id"])


async def test_a_scheme_gift_uses_the_same_record(client, h):
    _, _, (piece, _) = await setup(client, h)
    c = await chit(client, h)
    before = await pl(client, h)
    r = await client.post(f"/api/schemes/chits/{c['id']}/gifts", headers=key(h), json={"tag_number": piece.tag_number})
    assert r.status_code == 201, r.text
    g = r.json()["gifts"][-1]
    assert g["tagged"] and (await _stored(piece.id)).status == "gifted"
    assert D((await pl(client, h))["gifts_given"]) - D(before["gifts_given"]) == 300
    row = (await register(client, h, search=piece.tag_number, source="chit"))["items"][0]
    assert (row["chit_no"], row["bill_no"], row["customer_name"]) == (c["chit_no"], "", c["customer_name"])
    assert (await register(client, h, search=piece.tag_number, source="sale"))["total"] == 0
    r = await client.post(f"/api/schemes/gifts/{g['id']}/cancel", headers=key(h), json={"reason": "Given by mistake"})
    assert r.status_code == 200 and (await _stored(piece.id)).status == "in_stock"


async def test_one_request_and_one_piece_give_one_gift(client, h):
    cust, s, (piece, other) = await setup(client, h)
    s2 = await saved(client, h, bill(cust, [other.id]))
    same = key(h)
    out = await asyncio.gather(*(client.post(f"/api/sales/{s['id']}/gifts", headers=same, json={"item": "Calendar"}) for _ in range(3)))
    assert [r.status_code for r in out] == [201] * 3 and len(out[0].json()) == 1
    r = await client.post(f"/api/sales/{s['id']}/gifts", headers=same, json={"item": "Diary"})
    assert r.status_code == 409
    # The same piece with two bills at once: one wins, the other saves nothing.
    out = await asyncio.gather(*(client.post(f"/api/sales/{x['id']}/gifts", headers=key(h), json={"tag_number": piece.tag_number})
                                 for x in (s, s2)))
    assert sorted(r.status_code for r in out)[0] == 201 and sorted(r.status_code for r in out)[1] in (409, 422)
    assert (await register(client, h, search=piece.tag_number))["total"] == 1


async def test_a_cancelled_bill_keeps_its_gift_until_it_comes_back(client, h):
    _, s, (piece, _) = await setup(client, h)
    cost = D((await pl(client, h))["gifts_given"])
    (g,) = await give(client, h, s["id"], tag_number=piece.tag_number)
    r = await cancel(client, h, s["id"], items_returned=True)
    assert r.status_code == 200, r.text
    assert (await _stored(piece.id)).status == "gifted"
    assert D((await pl(client, h))["gifts_given"]) == cost + 300                       # still with the customer: still a cost
    await give(client, h, s["id"], status=409, item="Calendar")
    k = key(h)                                                                          # sent twice: back once
    for _ in range(2):
        r = await client.post(f"/api/sales/{s['id']}/gifts/{g['id']}/cancel", headers=k, json={"reason": "The gift came back"})
        assert r.status_code in (200, 409), r.text
    await back(client, h, s["id"], g["id"], status=409)
    assert (await _stored(piece.id)).status == "in_stock"
    assert D((await pl(client, h))["gifts_given"]) == cost


async def test_wrong_gifts_are_refused(client, h):
    _, s, (piece, _) = await setup(client, h)
    for body, field in (({}, "item"), ({"tag_number": piece.tag_number, "quantity": 2}, "quantity"),
                        ({"item": "Cup", "issue_date": "2999-01-01"}, "issue_date"),
                        ({"item": "Cup", "issue_date": "2020-01-01"}, "issue_date"), ({"gift_item_id": 999999}, "gift_item_id")):
        assert field in (await give(client, h, s["id"], status=422, **body))["details"]["field_errors"]
    assert (await _stored(piece.id)).status == "in_stock"
    reader = await _user(client, h, ["sale:read"])
    assert (await client.post(f"/api/sales/{s['id']}/gifts", headers=key(reader), json={"item": "Cup"})).status_code == 403
