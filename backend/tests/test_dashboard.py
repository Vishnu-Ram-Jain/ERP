"""Dashboard summary (Phase 3, item 12): GET /api/dashboard/summary, read-only.

The test database is shared, so each test compares the summary before and after its own
changes (deltas), on a period that ends today."""
import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.common.dates import business_today
from tests._idem import tag_headers
from tests.test_purchase_transaction_type import _create, _create_paid, _ctx, _h, _post, gm_line, payload

pytestmark = pytest.mark.asyncio
D = Decimal


def _today() -> str:
    return business_today().isoformat()


async def _summary(client, h, date_from=None, date_to=None):
    r = await client.get("/api/dashboard/summary", headers=h,
                         params={"date_from": date_from or _today(), "date_to": date_to or _today()})
    assert r.status_code == 200, r.text
    return r.json()


def _group(s, model):
    return next(g for g in s["purchases"]["by_business_model"] if g["business_model"] == model)


async def _posted_today(client, h, c, lines, cash=False):
    body = payload(c, lines, transaction_date=_today(), credit_date=_today())
    if cash:
        body.update(business_model="Cash and Carry", cr_days=0, credit_date=None)
        return await _post(client, h, (await _create_paid(client, h, body))["id"])
    return await _post(client, h, (await _create(client, h, body))["id"])


async def test_period_is_validated(client, admin_token):
    h = _h(admin_token)
    today = business_today()
    for f, t in ((today, today - dt.timedelta(days=1)),
                 (today, today + dt.timedelta(days=1)),
                 (today - dt.timedelta(days=366), today)):
        r = await client.get("/api/dashboard/summary", headers=h, params={"date_from": f.isoformat(), "date_to": t.isoformat()})
        assert r.status_code == 422, (f, t, r.text)
    r = await client.get("/api/dashboard/summary", headers=h, params={"date_to": today.isoformat()})
    assert r.status_code == 422
    assert (await client.get("/api/dashboard/summary", headers=h, params={
        "date_from": (today - dt.timedelta(days=365)).isoformat(), "date_to": today.isoformat()})).status_code == 200


async def test_posted_purchases_are_summed_and_reconcile_by_business_model(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = await _summary(client, h)
    credit = await _posted_today(client, h, c, [gm_line(c, pcs=2, gross="10")])
    cash = await _posted_today(client, h, c, [gm_line(c, pcs=1, gross="4")], cash=True)
    draft = await _create(client, h, payload(c, [gm_line(c)], transaction_date=_today(), credit_date=_today()))
    assert draft["status"] == "draft"
    after = await _summary(client, h)

    tb, ta = before["purchases"]["totals"], after["purchases"]["totals"]
    assert ta["count"] - tb["count"] == 2                                   # the draft is not counted
    assert D(ta["gross_value"]) - D(tb["gross_value"]) == D(credit["gross_value"]) + D(cash["gross_value"])
    assert D(ta["net_payable"]) - D(tb["net_payable"]) == D(credit["pay_amount"]) + D(cash["pay_amount"])
    assert D(ta["gross_wt"]) - D(tb["gross_wt"]) == D("14.000")
    for model, p in (("Credit", credit), ("Cash and Carry", cash)):
        gb, ga = _group(before, model), _group(after, model)
        assert ga["count"] - gb["count"] == 1
        assert D(ga["net_payable"]) - D(gb["net_payable"]) == D(p["pay_amount"])
    # The groups add up to the totals.
    groups = after["purchases"]["by_business_model"]
    assert sum(g["count"] for g in groups) == ta["count"]
    assert sum(D(g["gross_value"]) for g in groups) == D(ta["gross_value"])
    assert sum(D(g["net_payable"]) for g in groups) == D(ta["net_payable"])
    day = next(d for d in after["purchases"]["daily"] if d["date"] == _today())
    assert day["count"] == ta["count"]


async def test_a_cancelled_purchase_leaves_the_summary(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    before = await _summary(client, h)
    p = await _posted_today(client, h, c, [gm_line(c, pcs=1, gross="3")])
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Dashboard test"})
    assert r.status_code == 200, r.text
    after = await _summary(client, h)
    assert after["purchases"]["totals"]["count"] == before["purchases"]["totals"]["count"]


async def test_stock_value_and_expected_markup(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    base = "250.00"
    r = await client.put("/api/metal-rates/daily", headers=h, json={"rate_date": _today(), "base_rate": base})
    assert r.status_code == 200, r.text
    rate925 = next(D(x["rate_per_gram"]) for x in r.json() if x["group_name"] == "Silver" and D(x["purity_value"]) == D("92.5"))
    p = await _posted_today(client, h, c, [gm_line(c, pcs=2, gross="10")])
    before = await _summary(client, h)
    t = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "items": [
            # Purchase MC from the line (owner 2026-12-12): 50 flat on 10 g -> 25.00 per 5 g piece.
            {"gross_wt": "5.000", "mc": "10", "mc_type": "/gm", "sale_mc": "15"},     # 25.00 -> 75.00: +50
            {"gross_wt": "5.000", "mc": "40", "mc_type": "/pcs", "sale_mc": "30"},    # 25.00 -> 30.00: +5
        ]})
    assert t.status_code == 201, t.text
    from tests._nontag import nontag_refs
    direct = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Old", "gross_wt": "1"})
    assert direct.status_code == 201, direct.text
    from tests.test_tagging_phase3 import _make_historical
    await _make_historical(direct.json()["id"])   # a piece from before Phase 3: no Sale MC
    after = await _summary(client, h)

    sb, sa = before["stock"], after["stock"]
    assert sa["pieces"] - sb["pieces"] == 3
    assert sa["tagged_in_period"] - sb["tagged_in_period"] == 2              # the direct entry is not tagged
    # Each piece at today's rate of ITS purity (not 99.9): the two tagged 92.5 pieces, plus
    # the direct entry at the rate of whatever purity it was given.
    by_purity = {x["purity_id"]: D(x["rate_per_gram"]) for x in r.json()}
    d = (await client.get(f"/api/inventory/{direct.json()['id']}", headers=h)).json()
    extra = D(d["net_wt"]) * by_purity[d["purity"]["id"]] if d.get("purity") else D(0)
    assert D(sa["metal_value"]) - D(sb["metal_value"] or 0) == D("10.000") * rate925 + extra
    assert sa["valued_pieces"] - sb["valued_pieces"] >= 2
    # Direct entries in every MC Type. Since 2026-12-22 one MC Type serves the purchase and the
    # sale MC, Total P.MC is calculated (MC x Net Wt / x Pcs) and Less Wt is not entered.
    refs = await nontag_refs(client, h)
    for body in ({"gross_wt": "2.5", "less_wt": "0.5", "mc": "5", "mc_type": "/gm", "net_mc": "10", "sale_mc": "8"},  # 8 x 2.500 = 20.00 - 12.50: +7.50
                 {"gross_wt": "1", "mc": "20", "mc_type": "/pcs", "net_mc": "20", "sale_mc": "25"},                    # 25.00 flat: +5
                 {"gross_wt": "1", "mc": "2", "mc_type": "%", "net_mc": "4", "sale_mc": "3"}):                         # "%": left out
        r2 = await client.post("/api/inventory", headers=h, json={**refs, **body})
        assert r2.status_code == 201, r2.text
    ma = (await _summary(client, h))["markup"]
    mb = before["markup"]
    assert D(ma["expected_markup"]) - D(mb["expected_markup"]) == D("50.00") + D("5.00") + D("7.50") + D("5.00")
    assert ma["pieces_with_sale_mc"] - mb["pieces_with_sale_mc"] == 4
    assert ma["pieces_without_sale_mc"] - mb["pieces_without_sale_mc"] == 1     # the historical piece
    assert ma["pieces_percent_mc"] - mb["pieces_percent_mc"] == 1               # the "%" piece, disclosed


async def test_piece_rate_pieces_are_not_in_the_markup(client, admin_token):
    """Pieces bought at a Piece Rate carry no making charges: they are neither in the Expected
    MC Markup nor counted as missing a Sale MC (their Piece Rate is unchanged)."""
    from tests.test_purchase_transaction_type import piece_line
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted_today(client, h, c, [piece_line(c, pcs=2, rate="120")])
    before = (await _summary(client, h))["markup"]
    t = await client.post("/api/inventory/tag", headers=tag_headers(h), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 2, "sale_price": "500"})
    assert t.status_code == 201, t.text
    after = (await _summary(client, h))["markup"]
    assert after == before


async def test_rate_trend_reports_the_latest_entered_rate(client, admin_token):
    h = _h(admin_token)
    r = await client.put("/api/metal-rates/daily", headers=h, json={"rate_date": _today(), "base_rate": "251.25"})
    assert r.status_code == 200, r.text
    s = await _summary(client, h)
    trend = s["rate_trend"]
    assert trend["today_set"] is True and trend["latest_date"] == _today() and trend["latest_rate"] == "251.25"
    assert trend["points"][-1] == {"date": _today(), "rate": "251.25"}
    assert all(p["date"] > (business_today() - dt.timedelta(days=30)).isoformat() for p in trend["points"])
    assert any(x["is_base"] and x["rate_per_gram"] == "251.25" for x in s["rates_today"])


async def test_sections_follow_permissions(client, admin_token):
    h = _h(admin_token)

    async def employee(perms):
        roles = (await client.get("/api/rbac/roles", headers=h)).json()
        role = next(r["id"] for r in roles if r["name"] == "Employee")
        name = "dash" + uuid.uuid4().hex[:8]
        r = await client.post("/api/rbac/users", headers=h, json={
            "username": name, "password": "secret123", "role_id": role, "permission_codes": perms})
        assert r.status_code == 201, r.text
        tok = (await client.post("/api/auth/login", data={"username": name, "password": "secret123"})).json()
        return _h(tok["access_token"])

    buyer = await _summary(client, await employee(["purchase:read"]))
    assert buyer["purchases"] is not None
    assert buyer["stock"] is buyer["markup"] is buyer["rate_trend"] is buyer["rates_today"] is None
    # ERP-DEV-082: the expected MC markup (Sale MC vs Purchase MC) needs sale:view_cost as well.
    stock_only = await _summary(client, await employee(["inventory:read"]))
    assert stock_only["stock"] is not None and stock_only["markup"] is None
    with_cost = await _summary(client, await employee(["inventory:read", "sale:view_cost"]))
    assert with_cost["stock"] is not None and with_cost["markup"] is not None
    cost_only = await _summary(client, await employee(["sale:view_cost"]))
    assert cost_only["stock"] is None and cost_only["markup"] is None
    nobody = await _summary(client, await employee([]))
    assert all(nobody[k] is None for k in ("purchases", "stock", "markup", "rate_trend", "rates_today"))
    assert (await client.get("/api/dashboard/summary", params={"date_from": _today(), "date_to": _today()})).status_code == 401


async def test_payments_by_mode_counts_dealer_transaction_money_in_and_out(client, admin_token):
    """Owner 2026-12-17 (item 3): the money rows of active Dealer Transactions (current version)
    by transaction date: Receive in, Pay out. Metal is never counted; a cancelled transaction
    counts nothing; it needs dealer_transaction:read."""
    from tests.test_dealer_ledger import _dealer
    from tests.test_dealer_transactions import URL, _save, cash, metal, opening
    h = _h(admin_token)
    owed = await _dealer(client, h, credit_value="1000", credit_metal="5")
    owes = await _dealer(client, h, debit_value="800")

    def by_mode(body):
        return {r["mode"]: r for r in body["payments_by_mode"]["dealer_transactions"]}

    before = await _summary(client, h)
    await _save(client, h, owed, [opening(value_by_money="300", metal_by_metal="2")],
                payments=[cash(200), cash(100, "UPI")], metals=[metal("2", "100")])
    await _save(client, h, owes, [opening(value_by_money="250")], direction="receive",
                payments=[cash(250, "Bank Transfer")])
    gone = await _save(client, h, owes, [opening(value_by_money="50")], direction="receive", payments=[cash(50)])
    r = await client.post(f"{URL}/{gone['id']}/cancel", headers=h, json={"version": 1, "reason": "Entered twice"})
    assert r.status_code == 200, r.text
    after = await _summary(client, h)
    b, a = by_mode(before), by_mode(after)
    D = Decimal
    for name, got, paid in (("Cash", "0", "200"), ("UPI", "0", "100"), ("Bank Transfer", "250", "0"), ("Cheque", "0", "0")):
        assert (D(a[name]["received"]) - D(b[name]["received"]), D(a[name]["paid"]) - D(b[name]["paid"])) == (
            D(got), D(paid)), name
        assert D(a[name]["net"]) == D(a[name]["received"]) - D(a[name]["paid"])
    total = after["payments_by_mode"]["dealer_transactions_total"]
    assert D(total["received"]) == sum((D(r["received"]) for r in a.values()), D(0))
    assert D(total["paid"]) == sum((D(r["paid"]) for r in a.values()), D(0))
    # Another period does not count them.
    old = await _summary(client, h, "2020-01-01", "2020-01-01")
    assert old["payments_by_mode"]["dealer_transactions_total"]["received"] == "0.00"
