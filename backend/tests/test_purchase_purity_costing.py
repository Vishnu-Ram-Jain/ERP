"""Purity correction together with Purchase Value and the selling price (integration of PR #9
and PR #10, owner 2026-12-12).

A purity correction changes the in-stock pieces' Purity and Pure Wt, but the purchase line's
Sub Total (calculated from the billed purity) and the pieces' gross weights do not move, so
each piece's Purchase Value stays exactly as allocated. A fixed selling price (Sale Rate > 0)
and a "priced at sale" piece (Sale Rate 0) keep their stored selling price.
"""
from decimal import Decimal as D

import pytest

from app.modules.inventory.costing import allocate
from tests.test_inventory_edit import _history
from tests.test_purchase_purity_correction import _amend, purity_line
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, payload
from tests.test_tagging_phase3 import _body, _stored, _tag

pytestmark = pytest.mark.asyncio


async def test_purity_correction_keeps_purchase_value_and_selling_prices(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [purity_line(c)])))["id"])
    piece = {"mc": "0", "mc_type": "/gm", "sale_mc": "10"}
    r = await _tag(client, h, _body(p, [{**piece, "gross_wt": "4", "sale_price": "5000"},   # fixed price
                                        {**piece, "gross_wt": "3", "sale_price": "0"}]))    # priced at sale
    assert r.status_code == 201, r.text
    fixed, at_sale = [x["id"] for x in r.json()["created"]]
    before = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    sub_total = D(before["items"][0]["sub_total"])
    expected = allocate(sub_total, D("10"), [D("4"), D("3")])
    stored = [await _stored(fixed), await _stored(at_sale)]
    assert [s.purchase_value for s in stored] == expected
    assert [s.sale_price for s in stored] == [D("5000.00"), D("0.00")]
    assert [s.pure_wt for s in stored] == [D("3.700"), D("2.775")]

    after = await _amend(client, h, before, purity="80")
    assert after.status_code == 200, after.text
    assert D(after.json()["items"][0]["sub_total"]) == sub_total

    stored = [await _stored(fixed), await _stored(at_sale)]
    # Purity and Pure Wt follow the correction ...
    assert [s.pure_wt for s in stored] == [D("3.200"), D("2.400")]
    # ... the acquisition cost and the selling prices do not.
    assert [s.purchase_value for s in stored] == expected
    assert [s.sale_price for s in stored] == [D("5000.00"), D("0.00")]
    for pid in (fixed, at_sale):
        actions = [e["action"] for e in await _history(client, h, pid)]
        assert "purchase_purity_amend" in actions and "purchase_value_amend" not in actions
