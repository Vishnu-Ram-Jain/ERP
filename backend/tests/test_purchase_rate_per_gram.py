"""Rate/Grm on weight lines (owner decision 2026-12-09, ERP-DEV-009 and ERP-DEV-010).

* Posting and every amendment of a purchase under the settlement rules need a Rate/Grm
  greater than 0 on every weight (gm) line; Piece lines are exempt. A draft may be saved
  without one.
* All weight lines of a purchase carry the SAME Rate/Grm (compared as Decimals). The
  Purchase List shows it as the purchase's Metal Rate (``metal_rate``).
* Historical purchases (calc_version NULL) are not checked or recalculated.
"""
import pytest
from sqlalchemy import text

from app.core.database import engine
from tests.test_purchase_transaction_type import (
    _create, _ctx, _h, _post, _resubmit, gm_line, payload, piece_line,
)

pytestmark = pytest.mark.asyncio


async def _post_err(client, h, pid) -> str:
    r = await client.post(f"/api/purchases/{pid}/post", headers=h)
    assert r.status_code == 422, r.text
    return r.json()["message"]


async def _list_row(client, h, pid):
    """The purchase's Purchase List row (found by its unique Invoice No)."""
    inv = (await client.get(f"/api/purchases/{pid}", headers=h)).json()["invoice_no"]
    r = await client.get("/api/purchases", headers=h, params={"search": inv})
    assert r.status_code == 200, r.text
    rows = [x for x in r.json()["items"] if x["id"] == pid]
    assert len(rows) == 1, r.json()
    return rows[0]


@pytest.mark.parametrize("rate", ["0", "0.00"])
async def test_a_weight_line_needs_a_rate_to_post(client, admin_token, rate):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c), gm_line(c, rate_per_gram=rate)]))
    assert p["status"] == "draft"                                      # a draft may be incomplete
    msg = await _post_err(client, h, p["id"])
    assert "Line 2: Rate/Grm is required on a weight line (enter a value greater than 0)" in msg
    assert "Line 1:" not in msg


async def test_a_negative_rate_is_refused_on_save(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=payload(c, [gm_line(c, rate_per_gram="-1")]))
    assert r.status_code == 422, r.text


async def test_piece_lines_need_no_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [piece_line(c)], txn_adjust_type="Bill Value"))
    posted = await _post(client, h, p["id"])
    assert posted["status"] == "posted"
    assert (await _list_row(client, h, p["id"]))["metal_rate"] is None    # no weight line: no Metal Rate


async def test_weight_lines_must_share_one_rate(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _create(client, h, payload(c, [gm_line(c, rate_per_gram="100"), piece_line(c),
                                             gm_line(c, rate_per_gram="100.01")]))
    msg = await _post_err(client, h, p["id"])
    assert "All weight lines must have the same Rate/Grm (line 1 100.00, line 3 100.01)" in msg
    # The same value written differently is the same rate (Decimal comparison).
    body = _resubmit(p)
    body["items"][2]["rate_per_gram"] = "100.000"
    r = await client.put(f"/api/purchases/{p['id']}", headers=h, json=body)
    assert r.status_code == 200, r.text
    posted = await _post(client, h, p["id"])
    assert (await _list_row(client, h, posted["id"]))["metal_rate"] == "100.00"


async def test_an_amendment_cannot_break_the_rate_rules(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c), gm_line(c)])))["id"])
    before = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()

    body = _resubmit(before, reason="Rate change on one line")
    body["items"][1]["rate_per_gram"] = "105"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 422 and "All weight lines must have the same Rate/Grm" in r.json()["message"], r.text

    body["items"][1]["rate_per_gram"] = "0"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 422 and "Line 2: Rate/Grm is required" in r.json()["message"], r.text
    after = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    assert after["bill_value"] == before["bill_value"] and after["amendment_count"] == 0

    # Both lines moved together: accepted, and the list shows the new rate.
    body["items"][0]["rate_per_gram"] = body["items"][1]["rate_per_gram"] = "105"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    assert (await _list_row(client, h, p["id"]))["metal_rate"] == "105.00"


async def test_historical_purchases_are_not_checked_and_keep_their_metal_rate(client, admin_token):
    """A historical purchase (calc_version NULL) keeps its original rules: the list shows its
    stored Current Rate, and its lines' rates are not compared."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c), gm_line(c)])))["id"])
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE purchases SET calc_version=NULL, current_rate=97.5 WHERE id=:i"),
                           {"i": p["id"]})
        await conn.execute(text("UPDATE purchase_items SET rate_per_gram=0 WHERE purchase_id=:i AND line_no=2"),
                           {"i": p["id"]})
    row = await _list_row(client, h, p["id"])
    assert row["metal_rate"] == "97.50"


async def test_the_list_filters_and_totals_are_not_affected_by_metal_rate(client, admin_token):
    """metal_rate is one value per purchase (no duplicated rows from the join)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(c, [gm_line(c), gm_line(c), gm_line(c)])))["id"])
    r = await client.get("/api/purchases", headers=h, params={"search": p["invoice_no"]})
    assert [x["id"] for x in r.json()["items"]] == [p["id"]] and r.json()["total"] == 1
    assert r.json()["summary"]["count"] == 1
