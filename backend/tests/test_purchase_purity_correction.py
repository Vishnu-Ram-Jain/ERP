"""Purity correction in a Purchase Amendment (owner decision 2026-12-12).

The purity of a line with tagged pieces can be corrected. The purchase keeps calculating
from the purity the dealer billed (``billed_purity``), so its Pure Wt, settlement and the
dealer balance never move; the pieces still in stock take the new purity (Purity row and
Pure Wt); pieces in any other state and every Tag Number stay as they are.
"""
from decimal import Decimal as D

import pytest
from sqlalchemy import update

from app.core.database import AsyncSessionLocal
from app.modules.inventory.models import Product
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, _resubmit, gm_line, payload
from tests.test_tagging_phase3 import _asset, _body, _tag

pytestmark = pytest.mark.asyncio
REASON = "Dealer invoice said 92.5, the silver is 80"
FIGURES = ("pure_wt", "settle_pure_wt", "bill_value", "total_with_tax", "pay_amount")


def purity_line(c, purity="92.5", **kw):
    """Fineness from the declared Purity (no touch): 10 g @ 92.5 -> pure 9.250."""
    return gm_line(c, purity=purity, calc_type="Wastage", touch_pct="0", wastage="0", **kw)


async def _posted_tagged(client, h, c, pieces=("4", "3")):
    p = await _post(client, h, (await _create(client, h, payload(c, [purity_line(c)])))["id"])
    r = await _tag(client, h, _body(p, [{"gross_wt": g, "mc": "0", "mc_type": "/gm", "sale_mc": "10"}
                                        for g in pieces]))
    assert r.status_code == 201, r.text
    detail = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    return detail, [x["id"] for x in r.json()["created"]]


async def _amend(client, h, detail, **line):
    body = _resubmit(detail, reason=REASON)
    body["items"][0].update(line)
    return await client.put(f"/api/purchases/{detail['id']}/amend", headers=h, json=body)


async def _dealer(client, h, dealer_id):
    d = (await client.get(f"/api/dealers/{dealer_id}", headers=h)).json()
    return d["balance_value"], d["balance_metal"]


async def test_a_tagged_lines_purity_is_corrected_without_moving_the_purchase(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before, (a, b) = await _posted_tagged(client, h, c)
    assert D(before["pure_wt"]) == D("9.250") and before["items"][0]["billed_purity"] is None
    assert "purity" not in before["items"][0]["locked_fields"]
    dealer_before = await _dealer(client, h, c["dealer"])
    piece_a = await _asset(client, h, a)

    r = await _amend(client, h, before, purity="80")
    assert r.status_code == 200, r.text
    after = r.json()
    line = after["items"][0]
    assert (D(line["purity"]), D(line["billed_purity"])) == (D("80"), D("92.5"))
    # The purchase figures and the dealer balance are exactly as billed.
    assert {k: after[k] for k in FIGURES} == {k: before[k] for k in FIGURES}
    assert line["pure_wt"] == before["items"][0]["pure_wt"]
    assert await _dealer(client, h, c["dealer"]) == dealer_before
    # Pieces in stock: new Purity and Pure Wt (4 g x 80 % = 3.200); Tag Number unchanged.
    shown = await _asset(client, h, a)
    assert (shown["purity"]["label"], D(shown["pure_wt"]), shown["tag_number"]) == (
        "80", D("3.200"), piece_a["tag_number"])
    assert D((await _asset(client, h, b))["pure_wt"]) == D("2.400")
    hist = (await client.get(f"/api/inventory/{a}/history", headers=h)).json()
    entry = [e for e in hist if e["action"] == "purchase_purity_amend"][0]
    assert entry["before"]["pure_wt"] == "3.700" and entry["after"]["pure_wt"] == "3.200"
    # The amendment log shows the purity and the billed purity kept for the figures.
    log = (await client.get(f"/api/purchases/{before['id']}/history", headers=h)).json()
    got = {x["field"]: (x["old_value"], x["new_value"]) for x in log if x["line_no"] == 1}
    assert [k for k in got if "Purity" in k] == ["Purity", "Billed Purity (used for the purchase figures)"], got
    assert D(got["Purity"][1]) == D("80") and D(got["Billed Purity (used for the purchase figures)"][1]) == D("92.5")


async def test_only_pieces_in_stock_change(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before, (a, b) = await _posted_tagged(client, h, c)
    async with AsyncSessionLocal() as s:   # any state other than in stock (voided, sold, ...)
        await s.execute(update(Product).where(Product.id == b).values(status="voided"))
        await s.commit()
    assert (await _amend(client, h, before, purity="80")).status_code == 200
    async with AsyncSessionLocal() as s:
        kept = await s.get(Product, b)
        assert kept.pure_wt == D("2.775")   # 3 g x 92.5 %, untouched
    assert D((await _asset(client, h, a))["pure_wt"]) == D("3.200")


async def test_later_amendments_keep_the_billed_figures(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before, _ids = await _posted_tagged(client, h, c)
    corrected = (await _amend(client, h, before, purity="80")).json()
    # Another amendment (Gross Wt 10 -> 12): still calculated at the billed 92.5.
    r = await _amend(client, h, corrected, gross_wt="12", net_wt="12", pcs=3)
    assert r.status_code == 200, r.text
    assert D(r.json()["pure_wt"]) == D("11.100") and D(r.json()["items"][0]["billed_purity"]) == D("92.5")
    # Pieces tagged later take the corrected purity.
    t = await _tag(client, h, _body(r.json(), [{"gross_wt": "2", "mc": "0", "mc_type": "/gm", "sale_mc": "10"}]))
    assert t.status_code == 201, t.text
    new = await _asset(client, h, t.json()["created"][0]["id"])
    assert (new["purity"]["label"], D(new["pure_wt"])) == ("80", D("1.600"))


async def test_correcting_back_clears_the_billed_purity(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before, (a, _b) = await _posted_tagged(client, h, c)
    corrected = (await _amend(client, h, before, purity="80")).json()
    r = await _amend(client, h, corrected, purity="92.5")
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["billed_purity"] is None and D(r.json()["pure_wt"]) == D("9.250")
    assert D((await _asset(client, h, a))["pure_wt"]) == D("3.700")


async def test_a_purity_outside_the_purity_master_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before, _ids = await _posted_tagged(client, h, c)
    r = await _amend(client, h, before, purity="83")
    assert r.status_code == 422 and "Purity master" in r.json()["message"]
    again = (await client.get(f"/api/purchases/{before['id']}", headers=h)).json()
    assert D(again["items"][0]["purity"]) == D("92.5") and again["items"][0]["billed_purity"] is None


async def test_an_untagged_line_is_recalculated_as_before(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [purity_line(c)])))["id"])
    r = await _amend(client, h, p, purity="80")
    assert r.status_code == 200, r.text
    assert D(r.json()["pure_wt"]) == D("8.000") and r.json()["items"][0]["billed_purity"] is None
