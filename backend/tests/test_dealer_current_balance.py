"""Dealer Current Balance on the Dealer List and the Dealer screen (owner decision
2026-12-09, ERP-DEV-011).

Current Balance = opening position (the dealer master's Credit/Debit fields, now labelled
"Opening Balance") + every dealer ledger entry: the same figure as ``ledger.balance``.
Signed: + Credit (the shop owes the dealer), - Debit (the dealer owes the shop). Value and
metal stay separate. The list computes it with one grouped query, and its totals cover
every dealer matching the filters.
"""

import pytest
from sqlalchemy import event, text

from app.core.database import engine
from tests._unique import uniq
from tests.test_dealer_ledger import _amend, _balance, _dealer
from tests.test_purchase_transaction_type import (
    _create, _create_paid, _ctx, _h, _post, gm_line, payload,
)

pytestmark = pytest.mark.asyncio
CC = "Cash and Carry"


async def _detail(client, h, dealer_id):
    r = await client.get(f"/api/dealers/{dealer_id}", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    return d["balance_value"], d["balance_metal"]


async def _row(client, h, dealer_id):
    name = (await client.get(f"/api/dealers/{dealer_id}", headers=h)).json()["name"]
    r = await client.get("/api/dealers", headers=h, params={"name": name})
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["items"] if x["id"] == dealer_id)
    return row["balance_value"], row["balance_metal"]


async def _all_three(client, h, dealer_id):
    """List row, Dealer screen and the purchase form's balance endpoint agree."""
    ledger = await _balance(client, h, dealer_id)
    assert await _detail(client, h, dealer_id) == ledger
    assert await _row(client, h, dealer_id) == ledger
    return ledger


async def test_zero_balance(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h)
    assert await _all_three(client, h, dealer) == ("0.00", "0.000")


async def test_opening_only_positive_and_negative(client, admin_token):
    h = _h(admin_token)
    dealer = await _dealer(client, h, credit_value="5000", debit_metal="100.5")
    assert await _all_three(client, h, dealer) == ("5000.00", "-100.500")
    debit = await _dealer(client, h, debit_value="1200.40", credit_metal="2.25")
    assert await _all_three(client, h, debit) == ("-1200.40", "2.250")
    # The opening fields themselves are unchanged and still returned.
    d = (await client.get(f"/api/dealers/{debit}", headers=h)).json()
    assert (d["debit_value"], d["credit_metal"]) == ("1200.40", "2.250")


async def test_credit_purchase_amendment_and_cancellation_move_the_balance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, credit_value="1000")
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=dealer)))["id"])
    assert await _all_three(client, h, dealer) == ("1050.00", "9.250")        # + MC 50, + 9.250 g
    amended = await _amend(client, h, p, reason="MC corrected",
                           items=[dict(gm_line(c, mc="80"), id=p["items"][0]["id"])])
    assert amended["pay_amount"] == "80.00"
    assert await _all_three(client, h, dealer) == ("1080.00", "9.250")
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Returned"})
    assert r.status_code == 200, r.text
    assert await _all_three(client, h, dealer) == ("1000.00", "0.000")      # back to the opening


async def test_cash_and_carry_does_not_change_the_balance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h, debit_value="300")
    p = await _create_paid(client, h, payload(c, [gm_line(c)], dealer_id=dealer, business_model=CC))
    await _post(client, h, p["id"])
    assert await _all_three(client, h, dealer) == ("-300.00", "0.000")


async def test_list_totals_cover_every_filtered_dealer(client, admin_token):
    """Totals are aggregated over all dealers matching the filters, not only the page."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    tag = uniq(6).upper()
    ids = []
    for opening in ({"credit_value": "100"}, {"debit_value": "40", "credit_metal": "1.5"}, {}):
        ids.append(await _dealer(client, h, **opening))
    # Give the three dealers a common, filterable name part.
    async with engine.begin() as conn:
        for i, d in enumerate(ids):
            await conn.execute(text("UPDATE dealers SET name=:n WHERE id=:i"), {"n": f"Totals {tag} {i}", "i": d})
    await _post(client, h, (await _create(client, h, payload(c, [gm_line(c)], dealer_id=ids[2])))["id"])

    r = await client.get("/api/dealers", headers=h, params={"name": f"Totals {tag}", "page_size": 2})
    body = r.json()
    assert (body["total"], len(body["items"])) == (3, 2)
    assert body["page_totals"]["count"] == 2                                  # the page only
    t = body["totals"]
    assert t["count"] == 3
    assert (t["credit_value"], t["debit_value"], t["credit_metal"]) == ("100.00", "40.00", "1.500")
    assert (t["balance_value"], t["balance_metal"]) == ("110.00", "10.750")   # 100 - 40 + 50; 1.5 + 9.25


async def test_the_list_reads_balances_with_one_grouped_query(client, admin_token):
    """No N+1: the number of ledger queries does not grow with the page size."""
    h = _h(admin_token)
    statements: list[str] = []

    def _count(conn, cursor, statement, *args):
        if "dealer_ledger_entries" in statement:
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _count)
    try:
        for size in (1, 20):
            statements.clear()
            r = await client.get("/api/dealers", headers=h, params={"page_size": size})
            assert r.status_code == 200 and len(r.json()["items"]) >= 1
            assert len(statements) == 2, statements       # the page's balances + the totals
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _count)
