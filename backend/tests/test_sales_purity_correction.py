"""Sales prices after a purity correction (integration of PR #9 with Sales, owner 2026-12-12).

A piece priced at sale is priced from its own purity, so after a purchase purity correction it
uses the corrected purity. A piece with a fixed selling price keeps that price.
"""
from decimal import Decimal as D

import pytest

from app.modules.sales import pricing
from tests.test_purchase_purity_correction import _amend, purity_line
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, payload
from tests.test_sales import SILVER_RATE, bill, customer, saved
from tests.test_tagging_phase3 import _body, _stored, _tag

pytestmark = pytest.mark.asyncio


def _priced(stored, purity):
    return pricing.price_line(pricing.PieceInput(
        stored.tag_number, stored.transaction_type, stored.sale_price, D(purity), stored.net_wt,
        stored.sale_wastage, stored.sale_wastage_type, stored.sale_mc, stored.sale_mc_type), D(SILVER_RATE))


async def test_sale_prices_after_a_purity_correction(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [purity_line(c)])))["id"])
    piece = {"mc": "0", "mc_type": "/gm", "sale_mc": "10"}
    r = await _tag(client, h, _body(p, [{**piece, "gross_wt": "4", "sale_price": "5000"},   # fixed price
                                        {**piece, "gross_wt": "3", "sale_price": "0"}]))    # priced at sale
    assert r.status_code == 201, r.text
    fixed, at_sale = [x["id"] for x in r.json()["created"]]
    before = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert (await _amend(client, h, before, purity="80")).status_code == 200

    s = await saved(client, h, bill(await customer(client, h), [fixed, at_sale]))
    items = {i["product_id"]: i for i in s["items"]}
    assert (items[fixed]["pricing"], items[fixed]["sale_value"]) == ("fixed", "5000.00")
    stored = await _stored(at_sale)
    expected = _priced(stored, "80").sale_value
    assert items[at_sale]["pricing"] == "calculated"
    assert D(items[at_sale]["sale_value"]) == expected
    assert expected < _priced(stored, "92.5").sale_value   # the corrected (lower) purity was used
