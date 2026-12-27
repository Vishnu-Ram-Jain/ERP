"""Business analytics Phase 3 (ERP-DEV-098; docs/ANALYTICS_MODULE.md §3.2 G1–G7, §3.3 profit display rule).

Every profit figure is Reports → Profit & Loss's own: the reconciliation tests compare them field by
field. The display rule (known-cost label and coverage, margin hidden below 80 %, net profit only
for a complete period, an incomplete profit never compared) is checked on fixed P&L results."""
import datetime as dt
from decimal import Decimal as D

from app.common.dates import business_today
from app.modules.analytics import coverage as cov
from app.modules.analytics import sources
from app.modules.analytics import trends as analytics_trends
from app.modules.reports.schemas import Period, ProfitLoss
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import _set, bill, customer, piece_piece, saved

TODAY = business_today()
FY = (dt.date(TODAY.year if TODAY.month >= 4 else TODAY.year - 1, 4, 1), TODAY)
d = dt.date


def _p(a: dt.date, b: dt.date) -> dict:
    return {"date_from": a.isoformat(), "date_to": b.isoformat()}


async def trends(client, h, a=TODAY, b=TODAY):
    r = await client.get("/api/analytics/trends", headers=h, params={**_p(a, b), "refresh": True})
    assert r.status_code == 200, r.text
    return r.json()


async def pl(client, h, a=TODAY, b=TODAY):
    r = await client.get("/api/reports/profit-loss", headers=h, params=_p(a, b))
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================= rules (pure)
def test_partial_months():
    assert cov.month_is_partial("2026-12", d(2026, 12, 1), d(2026, 12, 31)) is False
    assert cov.month_is_partial("2026-12", d(2026, 12, 1), d(2026, 12, 27)) is True      # month to date
    assert cov.month_is_partial("2026-04", d(2026, 4, 2), d(2026, 12, 27)) is True       # starts after the 1st
    assert cov.month_is_partial("2027-02", d(2027, 2, 1), d(2027, 2, 28)) is False       # short month, whole
    assert cov.month_is_partial("2028-02", d(2028, 2, 1), d(2028, 2, 28)) is True        # leap year: 29 days


# ================================================================= reconciliation with P&L
async def test_profit_equals_profit_and_loss(client, admin_token):
    h = _h(admin_token)
    for a, b in ((TODAY, TODAY), FY):
        g, rep = (await trends(client, h, a, b))["profit"], await pl(client, h, a, b)
        for k in ("bills", "net_sales", "known_bills", "known_net_sales", "known_cost", "incomplete_bills",
                  "incomplete_net_sales", "is_complete", "expenses", "scheme_costs", "by_category",
                  "expenses_by_category"):
            assert g[k] == rep[k], k
        assert g["gross_profit"]["value"] == rep["gross_profit"]
        assert [{k: v for k, v in m.items() if k != "partial"} for m in g["by_month"]] == rep["by_month"]
        assert g["coverage_pct"] == (str(cov.share_pct(D(rep["known_net_sales"]), D(rep["net_sales"])))
                                     if D(rep["net_sales"]) else None)
        assert g["net_profit"] == (rep["net_profit"] if rep["is_complete"] else None)
        assert g["margin_hidden"] == (g["coverage_pct"] is not None and D(g["coverage_pct"]) < 80)
        assert g["gross_margin_pct"] == (None if g["margin_hidden"] else rep["gross_margin_pct"])
        assert all(m["partial"] == cov.month_is_partial(m["month"], a, b) for m in g["by_month"])


async def test_bills_move_the_profit_like_the_report(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    known = await piece_piece(client, h, c, price="1000", purchase_value="600")
    unknown = await piece_piece(client, h, c, price="700")
    await _set(unknown, purchase_value=None)
    buyer = await customer(client, h)
    before = (await trends(client, h))["profit"]
    good = await saved(client, h, bill(buyer, [known], silver_rate=None))
    mid = (await trends(client, h))["profit"]
    assert D(mid["known_cost"]) - D(before["known_cost"]) == D("600")
    assert D(mid["gross_profit"]["value"]) - D(before["gross_profit"]["value"]) == D(good["taxable_value"]) - 600
    await saved(client, h, bill(buyer, [unknown], silver_rate=None))
    after = (await trends(client, h))["profit"]
    assert after["incomplete_bills"] == mid["incomplete_bills"] + 1
    assert after["gross_profit"]["value"] == mid["gross_profit"]["value"]     # left out, never costed at 0
    assert after["is_complete"] is False and after["net_profit"] is None       # never shown as the shop's profit
    assert after["gross_profit"]["previous"] is None                           # an incomplete profit is not compared


# ================================================================= the display rule on fixed results
def _result(**kw) -> ProfitLoss:
    base = dict(period=Period(date_from=d(2026, 12, 1), date_to=d(2026, 12, 27)), bills=40, net_sales=D("10000.00"),
                gst=D("300.00"), known_bills=40, known_net_sales=D("10000.00"), known_cost=D("7000.00"),
                gross_profit=D("3000.00"), gross_margin_pct=D("30.00"), incomplete_bills=0,
                incomplete_net_sales=D("0.00"), incomplete=[], incomplete_items=[], expenses=D("500.00"),
                expenses_by_category=[], net_profit=D("2500.00"), is_complete=True, warning="",
                own_product_takebacks=0, own_product_takeback_value=D("0.00"), notes=[])
    base.update(kw)
    return ProfitLoss(**base)


async def _run(monkeypatch, current: ProfitLoss, previous: ProfitLoss, state=cov.OK, start=d(2026, 10, 1)):
    async def fake(session, a, b):
        return current if a == d(2026, 12, 1) else previous
    monkeypatch.setattr(sources, "profit", fake)
    return await analytics_trends._profit(None, d(2026, 12, 1), d(2026, 12, 27), d(2026, 12, 27), start,
                                          d(2026, 11, 1), d(2026, 11, 27), state, False)


async def test_complete_periods_are_compared(monkeypatch):
    g = await _run(monkeypatch, _result(), _result(gross_profit=D("2000.00")))
    assert (g.net_profit, g.gross_margin_pct, g.margin_hidden, g.coverage_pct) == (
        D("2500.00"), D("30.00"), False, D("100.00"))
    assert (g.gross_profit.previous, g.gross_profit.change_pct, g.gross_profit.direction) == (
        D("2000.00"), D("50.00"), "up")
    assert g.expenses_by_category is None                                      # needs expense:read


async def test_incomplete_profit_is_never_the_shop_profit(monkeypatch):
    part = _result(known_bills=30, known_net_sales=D("7999.00"), incomplete_bills=10,
                   incomplete_net_sales=D("2001.00"), is_complete=False, net_profit=D("1000.00"))
    g = await _run(monkeypatch, part, _result())
    assert g.net_profit is None and g.is_complete is False                     # P&L's net profit is not shown
    assert g.coverage_pct == D("79.99") and g.margin_hidden is True and g.gross_margin_pct is None
    assert g.gross_profit.previous is None and g.gross_profit.value == D("3000.00")
    g = await _run(monkeypatch, _result(known_net_sales=D("8000.00"), is_complete=False), _result())
    assert g.coverage_pct == D("80.00") and g.margin_hidden is False           # 80 % shows the margin
    g = await _run(monkeypatch, _result(), part)                               # the previous period is incomplete
    assert g.gross_profit.previous is None and g.net_profit == D("2500.00")


async def test_profit_comparison_follows_the_history(monkeypatch):
    g = await _run(monkeypatch, _result(), _result(), state=cov.NO_HISTORY)
    assert g.gross_profit.previous is None
    g = await _run(monkeypatch, _result(), _result(bills=19))                  # too few bills before
    assert g.gross_profit.previous is None
    g = await _run(monkeypatch, _result(), _result(), start=d(2026, 12, 15))
    assert g.months_early is True and g.by_month == []


# ================================================================= permissions
async def test_profit_needs_its_permission(client, admin_token):
    h = _h(admin_token)
    seller = await _user(client, h, ["sale:read", "sale:view_cost"])
    assert (await trends(client, seller))["profit"] is None
    owner = await _user(client, h, ["sale:read", "report:profit_loss"])
    g = (await trends(client, owner))["profit"]
    assert g is not None and g["expenses_by_category"] is None
    full = await _user(client, h, ["sale:read", "report:profit_loss", "expense:read"])
    assert (await trends(client, full))["profit"]["expenses_by_category"] is not None
    analytics_trends.clear_cache()
