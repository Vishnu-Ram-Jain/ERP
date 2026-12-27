"""Adjust: what the shop owes a dealer against what the dealer owes the shop (GST Phase 2, owner decision 4). Equal on both
sides, nothing changes hands, and the dealer's total stays the same."""
import pytest

from tests.test_dealer_ledger import _balance, _dealer
from tests.test_dealer_transactions import (
    URL, D, _count, _credit_purchase, _outstanding, _reconciles, _save, _txn_entries, cash, metal, opening, purchase)
from tests.test_purchase_transaction_type import _ctx, _h

pytestmark = pytest.mark.asyncio


async def _setup(client, admin_token, **balance):
    """A purchase leaves 50.00 and 9.250 g on our side; the opening balance is the dealer's debt."""
    h = _h(admin_token)
    did = await _dealer(client, h, **(balance or {"debit_value": "30", "debit_metal": "4"}))
    return h, did, await _credit_purchase(client, h, await _ctx(client, h), did)


async def _rows(client, h, did) -> dict:
    o = await _outstanding(client, h, did)
    assert _reconciles(o)
    return {r["target"]: (D(r["remaining_value"]), D(r["remaining_metal"])) for r in o["rows"]}


async def test_a_set_off_settles_both_sides_and_keeps_the_total(client, admin_token):
    h, did, p = await _setup(client, admin_token)
    before = await _balance(client, h, did)
    money_rows = await _count("dealer_transaction_exchanges")
    t = await _save(client, h, did, [purchase(p["id"], value_by_money=30, metal_by_metal=4), opening(value_by_money=30, metal_by_metal=4)],
                    direction="adjust")
    assert (t["direction"], t["value_settled"], t["metal_settled"], t["money_total"], t["metal_total"]) == (
        "adjust", "30.00", "4.000", "0.00", "0.000")
    assert [a["side"] for a in t["current"]["allocations"]] == ["credit", "debit"]
    assert await _balance(client, h, did) == before and await _count("dealer_transaction_exchanges") == money_rows
    assert await _rows(client, h, did) == {"purchase": (D("20.00"), D("5.250"))}
    # An edit moves less; cancelling puts both sides back. The history of the ledger stays.
    r = await client.put(f"{URL}/{t['id']}", headers=h, json={"version": 1, "reason": "Only the money", "allocations": [
        purchase(p["id"], value_by_money=10), opening(value_by_money=10)]})
    assert r.status_code == 200, r.text
    assert await _rows(client, h, did) == {"purchase": (D("40.00"), D("9.250")), "opening": (D("-20.00"), D("-4.000"))}
    r = await client.get(URL, headers=h, params={"direction": "adjust", "dealer_id": did, "sort_by": "value_settled"})
    assert (r.json()["total"], r.json()["summary"]["value_settled"], r.json()["items"][0]["value_settled"]) == (1, "10.00", "10.00")
    r = await client.post(f"{URL}/{t['id']}/cancel", headers=h, json={"version": 2, "reason": "Entered by mistake"})
    assert r.status_code == 200, r.text
    assert await _rows(client, h, did) == {"purchase": (D("50.00"), D("9.250")), "opening": (D("-30.00"), D("-4.000"))}
    assert await _balance(client, h, did) == before
    assert sum(D(v) for _, v, *_ in await _txn_entries(t["id"])) == 0


@pytest.mark.parametrize(("credit", "debit", "more", "text"), [
    ({"value_by_money": 30}, {"value_by_money": 20}, {}, "Both sides must be equal"),
    ({"metal_by_metal": 4}, {"value_by_money": 30}, {}, "Both sides must be equal"),
    ({"value_by_money": 30}, None, {}, "Both sides must be equal"),
    ({"value_by_money": 31}, {"value_by_money": 31}, {}, "more than the value outstanding"),
    ({"value_by_metal": 30}, {"value_by_money": 30}, {}, "does not convert"),
    ({"value_by_money": 30}, {"value_by_money": 30}, {"payments": [cash(30)]}, "No money changes hands"),
    ({"value_by_money": 30}, {"value_by_money": 30}, {"metals": [metal(1)]}, "No metal changes hands")])
async def test_what_a_set_off_refuses(client, admin_token, credit, debit, more, text):
    h, did, p = await _setup(client, admin_token)
    entries = await _count("dealer_ledger_entries")
    rows = [purchase(p["id"], **credit)] + ([opening(**debit)] if debit else [])
    r = await _save(client, h, did, rows, direction="adjust", status=422, **more)
    assert text in r["message"], r["message"]
    assert await _count("dealer_ledger_entries") == entries


async def test_a_row_with_its_value_and_metal_on_different_sides(client, admin_token):
    h, did, p = await _setup(client, admin_token, debit_value="30", credit_metal="2")
    r = await _save(client, h, did, [purchase(p["id"], value_by_money=30), opening(value_by_money=30, metal_by_metal=2)],
                    direction="adjust", status=422)
    assert "different sides" in r["message"]
