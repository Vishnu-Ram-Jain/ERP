"""Business analytics: report-backed figures (ERP-DEV-098 source alignment; docs/ANALYTICS_MODULE.md §6.1).

Five Phase 1–4 figures now come from report outputs (``sources``): average bill and pieces sold are
read from the Sales Bills report; the monthly P3 weights and the forecasts' daily sales are breakdowns no
report gives, shown only when they add up exactly to the report's total for the same dates (fail-closed).
Parity: each previous query (kept here as the reference) and its replacement give the same values on the
same data, and the Trends and Forecast responses are identical either way.
Reconciliation: the dashboard-specific stock and tagging figures agree with the reports they mirror.
"""
import datetime as dt
from contextlib import asynccontextmanager
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.common.dates import business_today
from app.common.money import money
from app.core.database import AsyncSessionLocal
from app.modules.analytics import forecast, series, sources, trends
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.purchases.models import Purchase
from app.modules.reports.details import purchase_filters, sale_filters
from app.modules.sales.models import CUSTOMER as SALE_CUSTOMER
from app.modules.sales.models import Sale, SaleItem
from tests.test_dealer_ledger import _dealer
from tests.test_dealer_sale_settlement import dealer_bill
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import bill, cancel, customer, piece_piece, saved, weight_pieces
from tests.test_sales_edit import edit

TODAY = business_today()


@asynccontextmanager
async def _here():
    """A session that sees what the requests of these tests see: the shop's first branch, whatever other tests opened."""
    async with AsyncSessionLocal() as s:
        with branches.showing(s, await s.scalar(select(func.min(Branch.id)))):
            yield s


_W3 = Decimal("0.001")
d = dt.date


# ================================================================= the previous queries (reference)
async def previous_customer_bills(session, a, b):
    n, taxable = (await session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(Sale.taxable_value), 0))
        .where(*sale_filters(a, b, {"party_type": SALE_CUSTOMER}, await branches.seen(session))))).one()
    return int(n), money(taxable)


async def previous_pieces_sold(session, a, b):
    return int((await session.execute(
        select(func.count(SaleItem.id)).join(Sale, SaleItem.sale_id == Sale.id)
        .where(*sale_filters(a, b, {}, await branches.seen(session)), SaleItem.is_active.is_(True)))).scalar_one())


def _by_month(rows):
    out = {}
    for day, w in rows:
        k = day.strftime("%Y-%m")
        out[k] = out.get(k, Decimal(0)) + Decimal(w or 0)
    return {k: Decimal(v or 0).quantize(_W3) for k, v in out.items()}


async def previous_bought_by_month(session, a, b):
    return _by_month((await session.execute(
        select(Purchase.transaction_date, func.coalesce(func.sum(Purchase.gross_wt), 0))
        .where(*purchase_filters(a, b, {}, await branches.seen(session))).group_by(Purchase.transaction_date))).all())


async def previous_sold_by_month(session, a, b):
    return _by_month((await session.execute(
        select(Sale.bill_date, func.coalesce(func.sum(SaleItem.gross_wt), 0)).join(Sale, SaleItem.sale_id == Sale.id)
        .where(*sale_filters(a, b, {}, await branches.seen(session)), SaleItem.is_active.is_(True)).group_by(Sale.bill_date))).all())


async def previous_daily_sales(session, a, b):
    return {day: (int(n), money(tx)) for day, n, tx in (await session.execute(
        select(Sale.bill_date, func.count(Sale.id), func.coalesce(func.sum(Sale.taxable_value), 0))
        .where(*sale_filters(a, b, {}, await branches.seen(session))).group_by(Sale.bill_date))).all()}


async def _previous_bought(session, a, b, _report_gross_wt=None):
    return await previous_bought_by_month(session, a, b)


PREVIOUS = {"customer_bills": previous_customer_bills, "pieces_sold": previous_pieces_sold,
            "bought_by_month": _previous_bought, "sold_by_month": previous_sold_by_month,
            "daily_sales": previous_daily_sales}


def _months(m: dict) -> dict:
    """The previous monthly queries left out months with no rows; a month of zero is the same figure."""
    return {k: v for k, v in m.items() if v}


# ================================================================= parity on the test database
@pytest.fixture
async def mixed_bills(client, admin_token):
    """Customer bills (piece and weight priced), a dealer bill, a cancelled bill and an edited bill with a
    removed line: every case the six figures filter on. Purchases are posted for the pieces."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    cust = await customer(client, h)
    await saved(client, h, bill(cust, [await piece_piece(client, h, c, price="900")], silver_rate=None))
    await saved(client, h, bill(cust, await weight_pieces(client, h, c, 2)))
    await dealer_bill(client, h, await _dealer(client, h))
    gone = await saved(client, h, bill(cust, [await piece_piece(client, h, c, price="700")], silver_rate=None))
    r = await cancel(client, h, gone["id"], items_returned=True, settlement="credit")
    assert r.status_code == 200, r.text
    keep, drop = await piece_piece(client, h, c, price="400"), await piece_piece(client, h, c, price="300")
    s = await saved(client, h, bill(cust, [keep, drop], silver_rate=None))
    r = await edit(client, h, s, remove_product_ids=[drop], items_returned=True)
    assert r.status_code == 200, r.text
    assert [i["is_active"] for i in r.json()["items"]] == [True, False]
    return h


PERIODS = [(TODAY, TODAY), (TODAY - dt.timedelta(days=45), TODAY), (TODAY - dt.timedelta(days=365), TODAY)]


@pytest.mark.parametrize("a,b", PERIODS)
async def test_report_backed_figures_equal_the_previous_queries(mixed_bills, a, b):
    async with _here() as s:
        assert await sources.customer_bills(s, a, b) == await previous_customer_bills(s, a, b)
        assert await sources.pieces_sold(s, a, b) == await previous_pieces_sold(s, a, b)
        report_wt = (await sources.purchases(s, a, b)).totals.gross_wt
        assert _months(await sources.bought_by_month(s, a, b, report_wt)) == _months(await previous_bought_by_month(s, a, b))
        assert _months(await sources.sold_by_month(s, a, b)) == _months(await previous_sold_by_month(s, a, b))
        assert await sources.daily_sales(s, a, b) == await previous_daily_sales(s, a, b)
        # The edited bill's removed line and the cancelled bill are in neither.
        assert await sources.pieces_sold(s, a, b) > 0 and (await sources.customer_bills(s, a, b))[0] > 0


async def test_daily_sales_over_more_than_366_days_equals_the_previous_query(mixed_bills):
    """Forecasts read the whole history (no 366-day limit): the days add up to one Sales Bills total."""
    a = TODAY - dt.timedelta(days=800)
    async with _here() as s:
        assert await sources.daily_sales(s, a, TODAY) == await previous_daily_sales(s, a, TODAY)


def _figures(response: dict) -> dict:
    """The response without its generation time, the one field that differs between two calls."""
    return {k: v for k, v in response.items() if k != "generated_at"}


def _patch_previous(monkeypatch):
    for name, fn in PREVIOUS.items():
        monkeypatch.setattr(sources, name, fn)


@pytest.mark.parametrize("period", [
    {"date_from": TODAY.isoformat(), "date_to": TODAY.isoformat()},
    {"date_from": (TODAY - dt.timedelta(days=60)).isoformat(), "date_to": TODAY.isoformat()},
    {"date_from": (TODAY - dt.timedelta(days=365)).isoformat(), "date_to": TODAY.isoformat()},
])
async def test_trends_response_is_unchanged(client, mixed_bills, monkeypatch, period):
    """The whole Business Trends response, every section, with the report-backed figures and with the
    previous queries: identical."""
    params = {**period, "refresh": True}
    now = (await client.get("/api/analytics/trends", headers=mixed_bills, params=params)).json()
    with monkeypatch.context() as m:
        _patch_previous(m)
        trends._cache.clear()
        before = (await client.get("/api/analytics/trends", headers=mixed_bills, params=params)).json()
    assert now["sales"] is not None and now["purchases"]["bought_vs_sold"]
    assert _figures(now) == _figures(before)


async def test_forecast_response_is_unchanged(client, mixed_bills, monkeypatch):
    now = (await client.get("/api/analytics/forecast", headers=mixed_bills, params={"refresh": True})).json()
    with monkeypatch.context() as m:
        _patch_previous(m)
        forecast.clear_cache()
        before = (await client.get("/api/analytics/forecast", headers=mixed_bills, params={"refresh": True})).json()
    assert _figures(now) == _figures(before)


# ================================================================= reconciliation: dashboard-specific figures
async def test_category_stock_in_stock_equals_the_stock_report(client, mixed_bills):
    """``category_stock`` keeps its own available / reserved / go-live split (Phase 4), but its in-stock
    pieces per category are the Stock Report's."""
    rep = (await client.get("/api/reports/stock", headers=mixed_bills)).json()
    by_report = {g["label"]: g["pieces"] for g in rep["groups"]["category"]}
    async with _here() as s:
        start = await series.records_start(s)
        mine = await series.category_stock(s, start, TODAY)
    by_dashboard = {}
    for name, n, *_ in mine.values():
        by_dashboard[name] = by_dashboard.get(name, 0) + n
    assert by_dashboard == by_report and sum(by_report.values()) == rep["summary"]["pieces"]


async def test_tagged_by_day_adds_up_to_the_dashboard_summary(client, mixed_bills):
    """K6's daily tagged pieces add up to the Dashboard summary's "Tagged in period" for the same dates."""
    a = TODAY - dt.timedelta(days=60)
    summary = (await client.get("/api/dashboard/summary", headers=mixed_bills,
                                params={"date_from": a.isoformat(), "date_to": TODAY.isoformat()})).json()
    async with _here() as s:
        tagged, _sold = await series.pieces_by_day(s, a, TODAY)
    assert sum(tagged.values()) == summary["stock"]["tagged_in_period"] > 0


# ================================================================= fail-closed: a breakdown that does not add up
def _off_by_a_milligram(fn):
    async def tampered(session, a, b):
        out = await fn(session, a, b)
        k = next(iter(out))
        return {**out, k: out[k] + Decimal("0.001")}
    return tampered


@pytest.mark.parametrize("name", ["bought_by_month", "sold_by_month"])
async def test_p3_is_withheld_when_its_months_do_not_add_up(client, mixed_bills, monkeypatch, name):
    a = TODAY - dt.timedelta(days=45)
    async with _here() as s:
        report_wt = (await sources.purchases(s, a, TODAY)).totals.gross_wt
        assert await sources.bought_by_month(s, a, TODAY, report_wt) is not None
        assert await sources.sold_by_month(s, a, TODAY) is not None
        assert await sources.bought_by_month(s, a, TODAY, report_wt + Decimal("0.001")) is None
    monkeypatch.setattr(series, name, _off_by_a_milligram(getattr(series, name)))
    params = {"date_from": a.isoformat(), "date_to": TODAY.isoformat(), "refresh": True}
    t = (await client.get("/api/analytics/trends", headers=mixed_bills, params=params)).json()
    p = t["purchases"]                                         # only the chart is withheld, and said to be
    assert p["bought_vs_sold"] is None and p["bought_vs_sold_unreconciled"] is True
    assert p["purchases"] >= 1 and p["gross_wt"] and t["sales"] is not None and t["stock"] is not None
    monkeypatch.undo()
    ok = (await client.get("/api/analytics/trends", headers=mixed_bills, params=params)).json()["purchases"]
    assert ok["bought_vs_sold"] and ok["bought_vs_sold_unreconciled"] is False
    assert {k: v for k, v in ok.items() if k not in ("bought_vs_sold", "bought_vs_sold_unreconciled")} == \
        {k: v for k, v in p.items() if k not in ("bought_vs_sold", "bought_vs_sold_unreconciled")}


async def test_no_forecast_when_the_daily_sales_do_not_add_up(client, mixed_bills, monkeypatch):
    async def tampered(session, a, b):
        out = await previous_daily_sales(session, a, b)
        n, v = out.get(a, (0, money(0)))
        return {**out, a: (n + 1, v)}          # one bill more than the report has
    async with _here() as s:
        assert await sources.daily_sales(s, TODAY, TODAY) is not None
    monkeypatch.setattr(series, "daily_sales", tampered)
    async with _here() as s:
        assert await sources.daily_sales(s, TODAY, TODAY) is None
    forecast.clear_cache()
    # The forecast reads up to yesterday; the test database's bills may all be today's, so the records
    # start is set to yesterday: the tampered day has one bill the report does not.
    monkeypatch.setattr(series, "records_start", lambda session: _yesterday())
    r = await client.get("/api/analytics/forecast", headers=mixed_bills, params={"refresh": True})
    body = r.json()
    assert r.status_code == 409 and body["code"] == "conflict", r.text
    assert body["details"] == {"reason": "not_reconciled"}
    assert body["message"].startswith("Forecasts are temporarily unavailable")
    # Nothing is cached for a refusal: the next request computes again (and fails again while it does not add up).
    assert (await client.get("/api/analytics/forecast", headers=mixed_bills)).status_code == 409
    forecast.clear_cache()


async def _yesterday():
    return TODAY - dt.timedelta(days=1)
