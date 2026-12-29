"""Business analytics Phase 5: Suggestions (Going well / Needs attention), ERP-DEV-098;
docs/ANALYTICS_MODULE.md §9 (owner approval 2026-12-29).

* Rules at their thresholds, on report-shaped inputs (the report calls are replaced; the rules only read
  their fields): GW1/NA1 (including no sales in the latest window), GW2/NA13 and their parts, NA6,
  GW4/NA7, NA8 (bills and pieces in each month, repair bills), NA2a–NA5, NA9, NA10, NA11.
* Fail-closed: a per-bill breakdown that does not add up exactly to its report withholds the insight (P1).
* Permissions: one shared result, filtered on the server for every response (every combination).
* On the test database: the per-bill queries add up to the reports, repair bills count in Sales Bills
  ``bills`` but not ``items``, NA11's queries, and the endpoint itself.
"""
import datetime as dt
import itertools
import json
import uuid
from decimal import Decimal as D
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import update

from app.common.dates import business_today
from app.core.database import AsyncSessionLocal
from app.modules.analytics import cache as cache_module
from app.modules.analytics import coverage as cov
from app.modules.analytics import forecast, insights, series, sources, trends
from app.modules.analytics.insights import CUSTOMER, PROFIT, PURCHASE, RETURNS, SALE, STOCK
from app.modules.customers.financials import financials
from app.modules.reports.outstanding import BUCKETS
from app.modules.reports.service import REPAIR_GROUP
from app.modules.sales.models import Sale
from tests.test_analytics_sources import mixed_bills  # noqa: F401  (fixture)
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_repair_orders import bill_repair, repair
from tests.test_sales import bill, cancel, customer, piece_piece, saved

TODAY = business_today()
d = dt.date


def _sh(start: dt.date | None = d(2026, 1, 5), today: dt.date = TODAY) -> insights._Shared:
    return insights._Shared(today=today, generated_at=dt.datetime(2026, 12, 29, tzinfo=dt.timezone.utc),
                            records_start=start, windows=cov.insight_windows(today),
                            months=cov.last_complete_months(today, cov.BOUGHT_MONTHS))


def _lines(sh, rule=None):
    return [ln for c in sh.cards.values() for ln in c.lines if rule is None or ln.rule == rule]


# ------------------------------------------------------------------ GW1 / NA1: categories
def _sales(cats: dict[str, tuple[int, D]], bills=40, taxable=D(0), discount=D(0), subtotal=D(0)):
    return NS(by_category=[NS(category=c, pieces=n, value=v) for c, (n, v) in cats.items()],
              revenue=NS(bills=bills, taxable=taxable, discount=discount, subtotal=subtotal))


def _cat_rows(label: str, values: list[D], first_id=1):
    return [(first_id + i, "1", label, 1, v) for i, v in enumerate(values)]


def _cats(n0, v0, n1, v1, label="Rings", stock=None):
    sh = _sh()
    rows0, rows1 = _cat_rows(label, [D(v0)] * n0), _cat_rows(label, [D(v1)] * n1, 10_000)
    rep0 = {label: (n0, D(v0) * n0)} if n0 else {}
    rep1 = {label: (n1, D(v1) * n1)} if n1 else {}
    insights._categories(sh, _sales(rep0), _sales(rep1), rows0, rows1, stock)
    return sh


def test_a_clear_category_rise_is_going_well():
    sh = _cats(100, 100, 100, 150)
    (card,) = sh.cards.values()
    assert (card.column, card.subject, [ln.rule for ln in card.lines]) == ("going_well", "Rings", ["GW1"])
    f = card.lines[0].figures
    assert (f["value_earlier"], f["value_latest"], f["pieces_earlier"], f["pieces_latest"], f["change_pct"]) == (
        D(10000), D(15000), 100, 100, D("50.00"))
    assert card.lines[0].needs == {SALE} and card.lines[0].kind == "fact"


def test_a_clear_category_fall_needs_attention():
    sh = _cats(100, 150, 100, 100)
    assert [(c.column, ln.rule, ln.figures["change_pct"]) for c in sh.cards.values() for ln in c.lines] == [
        ("needs_attention", "NA1", D("-33.33"))]


def test_the_category_threshold_is_20_pct():
    assert _lines(_cats(1000, 100, 1000, 120), "GW1")                     # exactly +20 %, clear over 1,000 bills
    assert not sh_has_cards(_cats(1000, D("100"), 1000, D("119.99")))     # +19.99 %


def sh_has_cards(sh):
    return bool(sh.cards)


def test_a_category_needs_10_pieces_in_each_window():
    assert not sh_has_cards(_cats(9, 100, 100, 200))
    assert not sh_has_cards(_cats(100, 200, 9, 100))


def test_a_change_within_the_bill_to_bill_variation_is_not_shown():
    sh = _cats(30, 100, 30, 150)                                         # +50 %, but 30 bills: not clear
    assert not sh.cards and not sh.withheld


def test_a_category_that_does_not_add_up_to_the_report_is_withheld():
    sh = _sh()
    rows0, rows1 = _cat_rows("Rings", [D(100)] * 100), _cat_rows("Rings", [D(150)] * 100, 10_000)
    insights._categories(sh, _sales({"Rings": (100, D("10000.01"))}), _sales({"Rings": (100, D(15000))}),
                         rows0, rows1, None)
    assert not sh.cards and sh.withheld == [{SALE}]
    sh = _sh()
    insights._categories(sh, _sales({"Rings": (101, D(10000))}), _sales({"Rings": (100, D(15000))}),
                         rows0, rows1, None)                              # pieces differ
    assert not sh.cards and sh.withheld == [{SALE}]


def test_no_sales_in_the_latest_four_weeks_is_a_fact_without_a_percentage():
    sh = _cats(14, D("3707.15"), 0, 0)
    (line,) = _lines(sh)
    assert (line.rule, line.kind, line.figures) == ("NA1", "fact", {"no_sales": True, "value_earlier": D("51900.10"),
                                                                     "pieces_earlier": 14})
    assert "change_pct" not in line.figures


def test_no_sales_needs_10_pieces_before():
    assert not sh_has_cards(_cats(9, 100, 0, 0))


def test_no_sales_is_withheld_when_the_latest_bills_have_rows_for_the_category():
    sh = _sh()
    insights._categories(sh, _sales({"Rings": (14, D(1400))}), _sales({}), _cat_rows("Rings", [D(100)] * 14),
                         _cat_rows("Rings", [D(100)], 10_000), None)
    assert not sh.cards and sh.withheld == [{SALE}]


def test_a_category_with_sales_only_in_the_latest_window_has_no_card():
    assert not sh_has_cards(_cats(0, 0, 50, 100))


def test_repair_services_are_left_out_of_the_categories():
    sh = _sh()
    insights._categories(sh, _sales({REPAIR_GROUP: (50, D(5000))}), _sales({REPAIR_GROUP: (50, D(9000))}), [], [],
                         None)
    assert not sh.cards and not sh.withheld


def _report(rows: list[tuple[str, int, D]]):
    """A Sales report that may give several rows with one name (the report groups by category id and name)."""
    return NS(by_category=[NS(category=c, pieces=n, value=v) for c, n, v in rows],
              revenue=NS(bills=40, taxable=D(0), discount=D(0), subtotal=D(0)))


def _names(*reports):
    return [[r.category for r in rep.by_category if r.category != REPAIR_GROUP] for rep in reports]


def test_two_categories_with_one_name_get_no_card():
    """Option A: two categories called "Rings" are never combined into one card; "Chains" still shows."""
    sh = _sh()
    s0 = _report([("Rings", 50, D(5000)), ("Rings", 50, D(5000)), ("Chains", 100, D(10000))])
    s1 = _report([("Rings", 60, D(9000)), ("Rings", 40, D(6000)), ("Chains", 100, D(15000))])
    rows0 = _cat_rows("Rings", [D(100)] * 100) + _cat_rows("Chains", [D(100)] * 100, 500)
    rows1 = _cat_rows("Rings", [D(150)] * 100, 10_000) + _cat_rows("Chains", [D(150)] * 100, 20_000)
    insights._categories(sh, s0, s1, rows0, rows1, None)
    assert {c.subject for c in sh.cards.values()} == {"Rings", "Chains"}    # by name, Rings would be combined
    insights._drop_duplicated_names(sh, _names(s0, s1), [])
    assert {c.subject for c in sh.cards.values()} == {"Chains"}
    assert frozenset({SALE}) in sh.withheld
    out = insights.for_user(sh, {SALE})
    assert out.withheld is True and "Rings" not in out.model_dump_json()


def test_a_name_repeated_in_one_window_only_is_enough():
    sh = _sh()
    s0 = _report([("Rings", 100, D(10000))])
    s1 = _report([("Rings", 60, D(9000)), ("Rings", 40, D(6000))])
    insights._categories(sh, s0, s1, _cat_rows("Rings", [D(100)] * 100),
                         _cat_rows("Rings", [D(150)] * 100, 10_000), None)
    insights._drop_duplicated_names(sh, _names(s0, s1), [])
    assert not sh.cards and sh.withheld


def test_a_name_repeated_in_the_stock_outlook_drops_its_stock_and_sales_cards():
    sh = _sh()
    insights._stock(sh, _outlook([_row("Rings", no_recent_sale=True), _row("Rings", slow_to_clear=True,
                                                                         days_of_cover=D("200.00")),
                                  _row("Chains", no_recent_sale=True)]))
    sh.add("going_well", "category", "Rings", insights._Line("GW1", "fact", {"change_pct": D(25)},
                                                             frozenset({SALE}), D(25)))
    insights._drop_duplicated_names(sh, [], ["Rings", "Rings", "Chains"])
    assert {(k[0], k[2]) for k in sh.cards} == {("needs_attention", "Chains")}
    # A sales-only user is told too (the GW1 line was dropped); a stock user sees Chains.
    assert insights.for_user(sh, {SALE}).withheld is True
    out = insights.for_user(sh, {SALE, STOCK})
    assert [c.subject for c in out.needs_attention] == ["Chains"] and out.withheld is True


def test_unique_names_are_left_alone():
    sh = _cats(100, 100, 100, 150)
    insights._drop_duplicated_names(sh, [["Rings"], ["Rings"]], ["Rings"])
    assert [c.subject for c in sh.cards.values()] == ["Rings"] and not sh.withheld


def test_a_renamed_category_is_shown_as_the_report_shows_it():
    """Old bills keep the old name: the report gives two names, which are not duplicates. The old name has no
    sales in the latest window (a fact, as in the report); nothing is withheld."""
    sh = _sh()
    s0, s1 = _report([("Old Rings", 14, D(1400))]), _report([("New Rings", 14, D(1400))])
    insights._categories(sh, s0, s1, _cat_rows("Old Rings", [D(100)] * 14),
                         _cat_rows("New Rings", [D(100)] * 14, 10_000), None)
    insights._drop_duplicated_names(sh, _names(s0, s1), ["New Rings"])
    assert [(c.subject, ln.figures.get("no_sales")) for c in sh.cards.values() for ln in c.lines] == [
        ("Old Rings", True)]
    assert not sh.withheld


def test_none_left_to_sell_is_added_to_a_falling_category_with_inventory_read():
    sh = _cats(100, 150, 100, 100, stock=NS(rows=[NS(category="Rings", available=0)]))
    (card,) = sh.cards.values()
    assert [(ln.rule, ln.figures, ln.needs) for ln in card.lines][1] == ("NA1", {"available": 0}, {SALE, STOCK})
    sh = _cats(100, 150, 100, 100, stock=NS(rows=[NS(category="Rings", available=3)]))
    assert len(_lines(sh)) == 1


# ------------------------------------------------------------------ GW2 / NA13 and NA6: the shop
def _bills(n, taxable, discount=D(0), subtotal=None, first=1):
    return [(first + i, D(taxable), D(discount), D(subtotal if subtotal is not None else taxable), D(0))
            for i in range(n)]


def _rev(rows):
    return _sales({}, bills=len(rows), taxable=sum((r[1] for r in rows), D(0)),
                  discount=sum((r[2] for r in rows), D(0)), subtotal=sum((r[3] for r in rows), D(0)))


@pytest.fixture
def customer_bills(monkeypatch):
    split = {}

    async def fake(session, a, b):
        return split[a]
    monkeypatch.setattr(sources, "customer_bills", fake)
    return split


async def _shop(b0, b1, split=None, s0=None, s1=None):
    sh = _sh()
    (e0, _), (l0, _) = sh.windows
    if split is not None:
        split.update({e0: (len(b0) - 10, sum((r[1] for r in b0[10:]), D(0))),
                      l0: (len(b1) - 10, sum((r[1] for r in b1[10:]), D(0)))})
    await insights._shop(None, sh, s0 or _rev(b0), s1 or _rev(b1), b0, b1)
    return sh


async def test_clear_shop_sales_growth_and_its_parts(customer_bills):
    b0, b1 = _bills(1000, 100), _bills(1000, 115)
    sh = await _shop(b0, b1, customer_bills)
    (line,) = _lines(sh)
    f = line.figures
    assert (line.rule, f["net_earlier"], f["net_latest"], f["change_pct"], f["bills_earlier"]) == (
        "GW2", D(100000), D(115000), D("15.00"), 1000)
    assert f["bills_part"] + f["average_part"] + f["dealer_part"] == D(15000)
    assert f["customer_change"] + f["dealer_part"] == D(15000) and f["largest"] == "average_bill"


async def test_clear_shop_sales_fall(customer_bills):
    sh = await _shop(_bills(1000, 115), _bills(1000, 100), customer_bills)
    assert [(c.column, ln.rule) for c in sh.cards.values() for ln in c.lines] == [("needs_attention", "NA13")]


async def test_shop_sales_need_20_bills_and_10_pct(customer_bills):
    assert not (await _shop(_bills(19, 100), _bills(1000, 200), customer_bills)).cards
    assert not (await _shop(_bills(1000, 100), _bills(1000, D("109.99")), customer_bills)).cards
    # Exactly +10 %: ln 1.1 = 0.095 is clear over 2,000 bills (2.5 × √(2/2,000) = 0.079), not over 1,000 (0.112).
    assert not (await _shop(_bills(1000, 100), _bills(1000, 110), customer_bills)).cards
    assert _lines(await _shop(_bills(2000, 100), _bills(2000, 110), customer_bills), "GW2")


async def test_shop_sales_that_do_not_add_up_are_withheld(customer_bills):
    b0, b1 = _bills(1000, 100), _bills(1000, 115)
    sh = await _shop(b0, b1, customer_bills, s0=_sales({}, bills=1000, taxable=D("100000.01")))
    assert not sh.cards and sh.withheld == [{SALE}]
    sh = await _shop(b0, b1, customer_bills, s0=_sales({}, bills=999, taxable=D(100000)))
    assert not sh.cards and sh.withheld == [{SALE}]


async def test_a_clear_rise_in_the_discount_share():
    sh = await _shop(_bills(100, 95, discount=5, subtotal=100), _bills(100, D("93.5"), D("6.5"), 100))
    (line,) = _lines(sh, "NA6")
    assert (line.figures["share_earlier"], line.figures["share_latest"], line.figures["points"]) == (
        D("5.00"), D("6.50"), D("1.50"))
    assert not (await _shop(_bills(100, 95, 5, 100), _bills(100, D("94.01"), D("5.99"), 100))).cards   # +0.99


async def test_discounts_that_do_not_add_up_are_withheld():
    b0, b1 = _bills(100, 95, 5, 100), _bills(100, D("93.5"), D("6.5"), 100)
    s0 = _sales({}, bills=100, taxable=D(9500), discount=D("500.01"), subtotal=D(10000))
    sh = await _shop(b0, b1, s0=s0)
    assert not sh.cards and sh.withheld == [{SALE}]


# ------------------------------------------------------------------ GW4 / NA7: margin
def _profit(rows, incomplete=(), extra_net=D(0)):
    known = [r for r in rows if r[0] not in incomplete]
    net = sum((r[1] for r in known), D(0))
    cost = sum((r[4] for r in known), D(0))
    margin = ((net - cost) * 100 / net).quantize(D("0.01")) if net else None
    return NS(net_sales=net + extra_net, known_net_sales=net, known_cost=cost, known_bills=len(known),
              gross_margin_pct=margin, incomplete=[NS(sale_id=i) for i in incomplete])


def _cost_rows(n, taxable, cost, first=1):
    return [(first + i, D(taxable), D(0), D(taxable), D(cost)) for i in range(n)]


async def _margin(monkeypatch, b0, b1, p0, p1):
    sh = _sh()
    (e0, _), _ = sh.windows

    async def profit(session, a, b):
        return p0 if a == e0 else p1
    monkeypatch.setattr(sources, "profit", profit)
    await insights._margin(None, sh, b0, b1)
    return sh


async def test_a_clear_margin_rise_on_the_known_cost_bills(monkeypatch):
    b0 = _cost_rows(100, 100, 70) + [(500, D(100), D(0), D(100), D(0))]     # bill 500 has no cost
    b1 = _cost_rows(100, 100, 66, 1000)
    sh = await _margin(monkeypatch, b0, b1, _profit(b0, {500}, D(100)), _profit(b1))
    (line,) = _lines(sh)
    assert (line.rule, line.figures["margin_earlier"], line.figures["margin_latest"], line.figures["points"]) == (
        "GW4", D("30.00"), D("34.00"), D("4.00"))
    assert line.needs == {PROFIT} and line.figures["coverage_earlier"] == D("99.01")


async def test_a_clear_margin_fall(monkeypatch):
    b0, b1 = _cost_rows(100, 100, 66), _cost_rows(100, 100, 70, 1000)
    sh = await _margin(monkeypatch, b0, b1, _profit(b0), _profit(b1))
    assert [ln.rule for ln in _lines(sh)] == ["NA7"]


async def test_margin_needs_coverage_known_bills_and_3_points(monkeypatch):
    b0, b1 = _cost_rows(100, 100, 70), _cost_rows(100, 100, 66, 1000)
    low = _profit(b0, extra_net=D("2501.57"))                               # 10,000 ÷ 12,501.57 = 79.99 %
    assert not (await _margin(monkeypatch, b0, b1, low, _profit(b1))).cards
    b19 = _cost_rows(19, 100, 70)
    assert not (await _margin(monkeypatch, b19, b1, _profit(b19), _profit(b1))).cards
    b1s = _cost_rows(100, 100, D("67.01"), 1000)                             # +2.99 points
    assert not (await _margin(monkeypatch, b0, b1s, _profit(b0), _profit(b1s))).cards


async def test_a_margin_that_does_not_add_up_is_withheld(monkeypatch):
    b0, b1 = _cost_rows(100, 100, 70), _cost_rows(100, 100, 66, 1000)
    p0 = _profit(b0)
    p0.known_cost += D("0.01")
    sh = await _margin(monkeypatch, b0, b1, p0, _profit(b1))
    assert not sh.cards and sh.withheld == [{PROFIT}]


# ------------------------------------------------------------------ NA8: bought more than sold
async def _na8(monkeypatch, months):
    """``months``: [(bought, returned, sold, bills, pieces)] oldest first."""
    sh = _sh()
    by_start = dict(zip([a for a, _ in sh.months], months))

    async def pr(session, a, b):
        m = by_start[a]
        return NS(totals=NS(gross_wt=D(m[0])), returns=NS(totals=NS(gross_wt=D(m[1]))))

    async def st(session, a, b, filters=None):
        m = by_start[a]
        return NS(gross_wt=D(m[2]), bills=m[3], items=m[4])
    monkeypatch.setattr(sources, "purchases_and_returns", pr)
    monkeypatch.setattr(sources, "sale_totals", st)
    await insights._bought(None, sh)
    return sh


@pytest.mark.parametrize("bills,pieces,shown", [
    (20, 3, False),     # 19 repair bills + 1 sale bill of 3 pieces
    (20, 20, True),     # 20 sale bills of 1 piece
    (25, 30, True),     # 15 sale bills (30 pieces) + 10 repair bills
    (19, 38, False),    # 19 sale bills of 2 pieces: under the bill minimum
    (20, 60, True),     # 19 repair bills + 1 dealer bill of 60 pieces
])
async def test_na8_needs_20_bills_and_20_pieces_in_each_month(monkeypatch, bills, pieces, shown):
    sh = await _na8(monkeypatch, [(1300, 0, 1000, bills, pieces)] * 2)
    assert bool(sh.cards) is shown


async def test_na8_checks_each_month_on_its_own(monkeypatch):
    good, few, low = (1300, 0, 1000, 30, 40), (1300, 0, 1000, 30, 19), (1100, 0, 1000, 30, 40)
    for months in ([good, few], [few, good], [good, low], [low, good]):
        assert not (await _na8(monkeypatch, months)).cards
    sh = await _na8(monkeypatch, [good, (D("1500.5"), 100, 1200, 25, 22)])
    lines = _lines(sh, "NA8")
    assert [ln.figures["month"] for ln in lines] == [a.strftime("%Y-%m") for a, _ in sh.months]
    f = lines[1].figures
    assert (f["bought"], f["returned"], f["net_bought"], f["sold"], f["over_pct"], f["bills"], f["pieces"]) == (
        D("1500.5"), D(100), D("1400.5"), D(1200), D("16.71"), 25, 22)
    assert lines[0].needs == {PURCHASE, RETURNS}


async def test_na8_is_more_than_15_pct_after_returns(monkeypatch):
    assert not (await _na8(monkeypatch, [(1150, 0, 1000, 30, 30)] * 2)).cards            # exactly 15 %
    assert (await _na8(monkeypatch, [(D("1150.2"), 0, 1000, 30, 30)] * 2)).cards        # 15.02 %
    assert not (await _na8(monkeypatch, [(1300, 200, 1000, 30, 30)] * 2)).cards         # 10 % after returns
    assert not (await _na8(monkeypatch, [(1300, 0, 0, 30, 30)] * 2)).cards              # nothing sold


# ------------------------------------------------------------------ NA2a–NA5: the stock outlook
def _row(category="Chains", **kw):
    base = dict(category=category, in_stock=10, reserved=0, available=10, sold=40, per_week=D("3.33"),
                needed_for_target=D("14.29"), days_of_cover=D("21.00"), pace="ok", last_sale=d(2026, 12, 1),
                slow_pieces=0, slow_share_pct=D(0), may_run_out=False, no_recent_sale=False, slow_share_high=False,
                slow_to_clear=False)
    return NS(**{**base, **kw})


def _outlook(rows, state="ready", slow_ready=True):
    return NS(rows=rows, state=state, cover_target_days=30, slow_moving_days=90, slow_ready=slow_ready,
              slow_ready_from=d(2026, 4, 5))


def test_the_stock_lines_come_from_the_outlook_flags():
    sh = _sh()
    insights._stock(sh, _outlook([
        _row("A", may_run_out=True), _row("B", available=0, in_stock=2, reserved=2),
        _row("C", slow_share_high=True, slow_pieces=6, slow_share_pct=D("60.00")),
        _row("D", no_recent_sale=True), _row("E", slow_to_clear=True, days_of_cover=D("200.00")),
        _row("F", available=0, pace="too_few_sales"), _row("G", no_recent_sale=True, available=0, pace="no_sales")]))
    got = {(c.subject, ln.rule, ln.kind) for c in sh.cards.values() for ln in c.lines}
    assert got == {("A", "NA2a", "estimate"), ("B", "NA2b", "fact"), ("C", "NA3", "fact"), ("D", "NA4", "fact"),
                   ("E", "NA5", "estimate")}
    assert all(ln.needs == {STOCK} for ln in _lines(sh))


def test_may_run_low_waits_for_a_ready_outlook():
    sh = _sh()
    insights._stock(sh, _outlook([_row("A", may_run_out=True)], state="early"))
    assert not sh.cards
    insights._stock_waiting(sh, _outlook([], state="early", slow_ready=False))
    assert [(w.key, w.needs) for w in sh.waiting] == [("stock_running_low", {STOCK}), ("stock_slow", {STOCK})]


def test_stock_lines_join_the_category_card():
    sh = _cats(100, 150, 100, 100)
    insights._stock(sh, _outlook([_row("Rings", available=0)]))
    (card,) = sh.cards.values()
    assert [ln.rule for ln in card.lines] == ["NA1", "NA2b"]


# ------------------------------------------------------------------ NA9, NA10
async def test_overdue_dues_are_the_31_days_and_older_buckets(monkeypatch):
    ageing = [NS(bucket=b, count=i + 1, value=D(100 * (i + 1))) for i, b in enumerate(BUCKETS)]

    async def rec(session, refresh=False):
        return NS(ageing=ageing, as_of=TODAY)
    monkeypatch.setattr(sources, "customer_receivable", rec)
    sh = _sh()
    await insights._dues(None, sh, False)
    (line,) = _lines(sh)
    assert (line.rule, line.figures["bills"], line.figures["value"], line.figures["over_90_value"]) == (
        "NA9", 3 + 4 + 5, D(1200), D(500))
    ageing[2:5] = [NS(bucket=b, count=0, value=D(0)) for b in BUCKETS[2:5]]
    sh = _sh()
    await insights._dues(None, sh, False)
    assert not sh.cards


@pytest.mark.parametrize("start,expected_from", [
    (TODAY - dt.timedelta(days=5), TODAY - dt.timedelta(days=5)),
    (TODAY - dt.timedelta(days=400), TODAY - dt.timedelta(days=28)),
])
async def test_bills_without_a_cost_over_the_last_28_days(monkeypatch, start, expected_from):
    seen = []

    async def profit(session, a, b):
        seen.append((a, b))
        return NS(incomplete_bills=2, incomplete_items=[1, 2, 3], incomplete_net_sales=D(500), bills=40,
                  net_sales=D(9000))
    monkeypatch.setattr(sources, "profit", profit)
    sh = _sh(start)
    await insights._missing_costs(None, sh)
    assert seen == [(expected_from, TODAY - dt.timedelta(days=1))]
    (line,) = _lines(sh)
    assert (line.rule, line.figures["incomplete_bills"], line.figures["incomplete_items"], line.needs) == (
        "NA10", 2, 3, {PROFIT})


# ------------------------------------------------------------------ NA11 (rules)
@pytest.fixture
def na11(monkeypatch):
    data = {"candidates": {}, "other": {}, "fin": {}, "customer_bills": 1000}

    async def candidates(session, last):
        return dict(data["candidates"])

    async def other(session, ids):
        return {i: data["other"][i] for i in ids if i in data["other"]}

    async def fin(session, ids):
        return {i: data["fin"].get(i, {"last_purchase_date": data["candidates"][i], "no_of_sales": 2}) for i in ids}

    async def count(session, a, b):
        return data["customer_bills"]

    async def names(session, ids):
        return {i: (f"Name {i}", f"C{i:04d}") for i in ids}
    monkeypatch.setattr(series, "inactive_candidates", candidates)
    monkeypatch.setattr(series, "latest_other_activity", other)
    monkeypatch.setattr(insights, "financials", fin)
    monkeypatch.setattr(series, "customer_bill_count", count)
    monkeypatch.setattr(series, "customer_names", names)
    return data


async def test_regular_customers_without_recent_activity(na11):
    cutoff = TODAY - dt.timedelta(days=120)
    na11["candidates"] = {1: cutoff - dt.timedelta(days=50), 2: cutoff - dt.timedelta(days=10),
                          3: cutoff - dt.timedelta(days=80), 4: cutoff - dt.timedelta(days=5),
                          5: cutoff - dt.timedelta(days=30)}
    na11["other"] = {2: cutoff + dt.timedelta(days=1),          # an order in the last 120 days: active
                     3: cutoff - dt.timedelta(days=1)}          # an older savings payment: latest activity
    na11["fin"] = {4: {"last_purchase_date": cutoff, "no_of_sales": 2},        # differs from the pre-filter
                   5: {"last_purchase_date": cutoff - dt.timedelta(days=30), "no_of_sales": 200}}   # walk-in
    sh = _sh()
    await insights._inactive(None, sh)
    (card,) = sh.cards.values()
    assert card.lines[0].figures == {"customers": 1 + 1, "inactive_days": 120} and card.lines[0].needs == {SALE}
    assert [(c["customer_id"], c["last_activity"]) for c in card.customers] == [
        (1, cutoff - dt.timedelta(days=50)), (3, cutoff - dt.timedelta(days=1))]       # oldest activity first
    assert sh.withheld == [{SALE}]


async def test_at_most_20_names(na11):
    na11["candidates"] = {i: TODAY - dt.timedelta(days=200 + i) for i in range(1, 26)}
    sh = _sh()
    await insights._inactive(None, sh)
    out = insights.for_user(sh, {SALE, CUSTOMER})
    (card,) = out.needs_attention
    assert (len(card.customers), card.more_customers, card.customers[0].customer_id) == (20, 5, 25)


# ------------------------------------------------------------------ permissions: one shared result, filtered
NAME, CODE = "Zqx Seeded Customer", "CZQX901"
LAST_PURCHASE, LAST_ACTIVITY = d(2025, 3, 7), d(2025, 4, 9)
# NA8 with the figure names insights._bought gives, and weights that appear nowhere else in the fixture.
NA8_FIGURES = {"month": "2027-01", "bought": D("1371.913"), "returned": D("48.627"), "net_bought": D("1323.286"),
               "sold": D("1009.517"), "over_pct": D("31.08"), "bills": 41, "pieces": 87}
NA8_SECRETS = ('"NA8"', '"bought"', '"returned"', '"net_bought"', '"sold"', '"over_pct"', '"purchases"',
               "1371.913", "48.627", "1323.286", "1009.517", "31.08")


def _full() -> insights._Shared:
    """Every rule, with the permissions the rule functions above give their lines."""
    sh = _sh()
    L = insights._Line
    sh.add("going_well", "category", "Rings", L("GW1", "fact", {"change_pct": D(25)}, frozenset({SALE}), D(25)))
    sh.add("going_well", "shop", "shop", L("GW2", "fact", {"change_pct": D(12)}, frozenset({SALE}), D(12)))
    sh.add("going_well", "shop", "shop", L("GW4", "fact", {"margin_latest": D(34), "coverage_latest": D(95)},
                                           frozenset({PROFIT}), D(4)))
    sh.add("needs_attention", "category", "Chains", L("NA1", "fact", {"change_pct": D(-30)}, frozenset({SALE}), D(30)))
    sh.add("needs_attention", "category", "Chains", L("NA1", "fact", {"available": 0}, frozenset({SALE, STOCK})))
    sh.add("needs_attention", "category", "Chains", L("NA2b", "fact", {"available": 0, "reserved": 1},
                                                      frozenset({STOCK})))
    sh.add("needs_attention", "shop", "shop", L("NA6", "fact", {"points": D(2)}, frozenset({SALE}), D(2)))
    sh.add("needs_attention", "shop", "shop", L("NA7", "fact", {"margin_earlier": D(30)}, frozenset({PROFIT})))
    sh.add("needs_attention", "purchases", "purchases", L("NA8", "fact", NA8_FIGURES, frozenset({PURCHASE, RETURNS})))
    for rule, sub in (("NA2a", "Bangles"), ("NA3", "Toe rings"), ("NA4", "Idols"), ("NA5", "Plates")):
        sh.add("needs_attention", "category", sub, L(rule, "fact", {"days_of_cover": D(20), "available": 5,
                                                                    "slow_share_pct": D(40)}, frozenset({STOCK})))
    sh.add("needs_attention", "dues", "dues", L("NA9", "fact", {"value": D(900)}, frozenset({SALE}), D(900)))
    sh.add("needs_attention", "costs", "costs", L("NA10", "fact", {"incomplete_bills": 2}, frozenset({PROFIT})))
    card = sh.add("needs_attention", "customers", "customers",
                  L("NA11", "fact", {"customers": 1, "inactive_days": 120}, frozenset({SALE})))
    card.customers = [{"customer_id": 77, "name": NAME, "code": CODE, "last_purchase": LAST_PURCHASE,
                       "last_activity": LAST_ACTIVITY}]
    W = insights._Waiting
    sh.waiting = [W("comparisons", ["GW1"], "8 complete weeks", None, frozenset({SALE})),
                  W("margin", ["GW4", "NA7"], "8 complete weeks", None, frozenset({PROFIT})),
                  W("bought", ["NA8"], "2 complete months", None, frozenset({PURCHASE, RETURNS})),
                  W("stock_slow", ["NA3"], "90 days", None, frozenset({STOCK}))]
    sh.withheld = [frozenset({PROFIT})]
    return sh


OPTIONAL = {"customer": {CUSTOMER}, "profit": {PROFIT}, "stock": {STOCK}, "purchase": {PURCHASE},
            "returns": {RETURNS}}
COMBINATIONS = [set(c) for n in range(len(OPTIONAL) + 1) for c in itertools.combinations(OPTIONAL, n)]


def _sees_na8(has) -> bool:
    """NA8 needs both purchase:read and purchase_return:read (the Purchase report's returns section)."""
    return {"purchase", "returns"} <= set(has)


def _expected(has):
    rules = {"GW1", "GW2", "NA1", "NA6", "NA9", "NA11"}
    if "profit" in has:
        rules |= {"GW4", "NA7", "NA10"}
    if "stock" in has:
        rules |= {"NA2a", "NA2b", "NA3", "NA4", "NA5"}
    if _sees_na8(has):
        rules |= {"NA8"}
    return rules


def test_the_matrix_has_all_32_combinations():
    assert len(COMBINATIONS) == 32 and len({frozenset(c) for c in COMBINATIONS}) == 32


@pytest.mark.parametrize("has", COMBINATIONS, ids=lambda h: "+".join(sorted(h)) or "sale_read_only")
def test_each_permission_combination_sees_only_what_it_may(has):
    codes = {SALE}.union(*(OPTIONAL[k] for k in has))
    out = insights.for_user(_full(), codes)
    raw = out.model_dump_json()
    rules = {ln.rule for c in out.going_well + out.needs_attention for ln in c.lines}
    assert rules == _expected(has)
    if "profit" not in has:
        for key in ('"margin_latest"', '"margin_earlier"', '"coverage_latest"', '"incomplete_bills"', '"margin"'):
            assert key not in raw
    if "stock" not in has:
        for key in ('"available"', '"reserved"', '"days_of_cover"', '"slow_share_pct"', '"stock_slow"'):
            assert key not in raw
        assert "Bangles" not in raw and "Toe rings" not in raw
    if _sees_na8(has):
        na8 = next(c for c in out.needs_attention if c.rule == "NA8")
        assert [ln.figures for ln in na8.lines] == [NA8_FIGURES]
    else:                                   # no bought, returned, net or sold weight, no card, no waiting entry
        for secret in NA8_SECRETS:
            assert secret not in raw
    na11 = next(c for c in out.needs_attention if c.rule == "NA11")
    if "customer" in has:
        assert [(c.name, c.code, c.last_purchase, c.last_activity) for c in na11.customers] == [
            (NAME, CODE, LAST_PURCHASE, LAST_ACTIVITY)]
    else:
        assert na11.customers is None and na11.more_customers == 0
        for secret in (NAME, CODE, LAST_PURCHASE.isoformat(), LAST_ACTIVITY.isoformat(), '"customer_id"'):
            assert secret not in raw
    # The counts the screen shows are the lists returned: only cards with a visible line.
    cards = out.going_well + out.needs_attention
    assert all(c.lines for c in cards)
    # Needs attention: Chains, shop, dues, customers; + purchases; + 4 stock categories; + costs.
    assert len(out.going_well) == 2 and len(out.needs_attention) == (
        4 + (1 if _sees_na8(has) else 0) + (4 if "stock" in has else 0) + (1 if "profit" in has else 0))
    # P1: the withheld insight is a margin insight: only those who may see margins are told.
    assert out.withheld is ("profit" in has)
    assert {w.key for w in out.waiting} == {"comparisons"} | ({"margin"} if "profit" in has else set()) | (
        {"bought"} if _sees_na8(has) else set()) | ({"stock_slow"} if "stock" in has else set())


@pytest.mark.parametrize("codes", [{SALE, PURCHASE}, {SALE, RETURNS}, {SALE}], ids=["purchase", "returns", "none"])
def test_na8_is_hidden_when_either_permission_is_missing(codes):
    """The returned weight is the Purchase report's returns section, which needs purchase_return:read."""
    raw = insights.for_user(_full(), codes).model_dump_json()
    for secret in NA8_SECRETS:
        assert secret not in raw
    assert "NA8" in {c.rule for c in insights.for_user(_full(), codes | {PURCHASE, RETURNS}).needs_attention}


def test_the_shared_result_is_never_changed_or_returned():
    sh = _full()
    before = json.dumps([[ln.figures for ln in c.lines] for c in sh.cards.values()], default=str)
    out = insights.for_user(sh, {SALE})
    out.needs_attention[0].lines[0].figures["changed"] = 1
    assert json.dumps([[ln.figures for ln in c.lines] for c in sh.cards.values()], default=str) == before
    assert not isinstance(out, insights._Shared)
    assert insights.for_user(sh, {"*"}).needs_attention[-1].customers[0].name == NAME


def test_the_cards_are_in_the_fixed_order():
    out = insights.for_user(_full(), {"*"})
    assert [c.rule for c in out.going_well] == ["GW1", "GW2"]
    assert [c.rule for c in out.needs_attention] == ["NA1", "NA6", "NA8", "NA2a", "NA3", "NA4", "NA5", "NA9",
                                                     "NA10", "NA11"]
    shop = next(c for c in out.needs_attention if c.subject == "shop")
    assert [ln.rule for ln in shop.lines] == ["NA6", "NA7"]


# ------------------------------------------------------------------ the endpoint: filtering on every response
async def _user(client, h, codes):
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp = next(r for r in roles if r["name"] == "Employee")
    uname = f"in{uuid.uuid4().hex[:8]}"
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "Passw0rd123", "full_name": "Insights Tester", "role_id": emp["id"],
        "permission_codes": codes})
    assert r.status_code == 201, r.text
    tok = (await client.post("/api/auth/login", data={"username": uname, "password": "Passw0rd123"})).json()
    return _h(tok["access_token"]), r.json()["id"]


@pytest.fixture
def shared(monkeypatch):
    calls = []

    async def compute(session, today, refresh):
        calls.append(refresh)
        return _full()
    monkeypatch.setattr(insights, "_compute", compute)
    insights.clear_cache()
    yield calls
    insights.clear_cache()


async def _get(client, h, **params):
    return await client.get("/api/analytics/insights", headers=h, params=params)


def _visible(r):
    body = r.json()
    return {ln["rule"] for c in body["going_well"] + body["needs_attention"] for ln in c["lines"]}


async def test_the_endpoint_needs_sale_read(client, admin_token, shared):
    h, _ = await _user(client, _h(admin_token), ["purchase:read", "inventory:read"])
    r = await _get(client, h)
    assert r.status_code == 403 and r.json()["code"] == "permission_denied"


async def test_users_share_one_computation_but_each_gets_their_own_view(client, admin_token, shared):
    admin = _h(admin_token)
    base, _ = await _user(client, admin, ["sale:read"])
    full = await _get(client, admin)
    assert full.status_code == 200 and NAME in full.text
    r = await _get(client, base)                         # the same cache entry
    assert r.status_code == 200 and _visible(r) == _expected(set())
    for secret in (NAME, CODE, LAST_PURCHASE.isoformat(), '"margin_latest"', '"available"', '"bought"'):
        assert secret not in r.text
    assert r.json()["withheld"] is False and full.json()["withheld"] is True
    assert shared == [False]


async def test_refresh_in_one_permission_context_does_not_leak_into_another(client, admin_token, shared):
    admin = _h(admin_token)
    base, _ = await _user(client, admin, ["sale:read"])
    r = await _get(client, base, refresh="true")
    assert NAME not in r.text and _visible(r) == _expected(set())
    assert NAME in (await _get(client, admin)).text       # the refreshed result, filtered for the admin
    r = await _get(client, admin, refresh="true")
    assert NAME not in (await _get(client, base)).text
    assert shared == [True, True]


async def test_a_permission_change_applies_at_the_next_request(client, admin_token, shared):
    admin = _h(admin_token)
    h, uid = await _user(client, admin, ["sale:read", "customer:read", "report:profit_loss"])
    r = await _get(client, h)
    assert NAME in r.text and "GW4" in _visible(r)
    r = await client.put(f"/api/rbac/users/{uid}", headers=admin, json={"permission_codes": ["sale:read"]})
    assert r.status_code == 200, r.text
    r = await _get(client, h)
    assert NAME not in r.text and _visible(r) == _expected(set())
    assert len(shared) == 1                               # the same shared result, filtered again


async def test_na8_through_the_shared_cache_needs_both_permissions(client, admin_token, shared):
    """One shared result (with NA8) served to four users: only the one with both permissions sees it,
    also after one of the others refreshes."""
    admin = _h(admin_token)
    purchase, _ = await _user(client, admin, ["sale:read", "purchase:read"])
    returns, _ = await _user(client, admin, ["sale:read", "purchase_return:read"])
    both, _ = await _user(client, admin, ["sale:read", "purchase:read", "purchase_return:read"])
    assert "NA8" in _visible(await _get(client, admin))
    for h, refresh in ((purchase, "false"), (returns, "true"), (purchase, "true")):
        r = await _get(client, h, refresh=refresh)
        assert r.status_code == 200 and "NA8" not in _visible(r)
        for secret in NA8_SECRETS:
            assert secret not in r.text
    r = await _get(client, both)
    assert "NA8" in _visible(r) and "1323.286" in r.text
    assert shared == [False, True, True]


async def test_an_expired_entry_between_users_does_not_leak(client, admin_token, shared, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(cache_module, "_now", lambda: now[0])
    admin = _h(admin_token)
    base, _ = await _user(client, admin, ["sale:read"])
    assert NAME in (await _get(client, admin)).text
    now[0] += cov.INSIGHTS_CACHE_SECONDS + 1
    r = await _get(client, base)
    assert NAME not in r.text and len(shared) == 2


# ------------------------------------------------------------------ on the test database
async def test_the_per_bill_rows_add_up_to_the_reports(mixed_bills):
    a, b = TODAY - dt.timedelta(days=45), TODAY
    async with AsyncSessionLocal() as s:
        rep = await sources.sales(s, a, b)
        cats = {}
        for _, _, label, n, v in await series.bill_category_values(s, a, b):
            pn, pv = cats.get(label, (0, D(0)))
            cats[label] = (pn + n, pv + v)
        assert cats == {r.category: (r.pieces, r.value) for r in rep.by_category if r.category != REPAIR_GROUP}
        rows = await series.bill_values(s, a, b)
        assert (len(rows), sum(r[1] for r in rows), sum(r[2] for r in rows), sum(r[3] for r in rows)) == (
            rep.revenue.bills, rep.revenue.taxable, rep.revenue.discount, rep.revenue.subtotal)
        pl = await sources.profit(s, a, b)
        bad = {i.sale_id for i in pl.incomplete}
        known = [r for r in rows if r[0] not in bad]
        assert (len(known), sum((r[1] for r in known), D(0)), sum((r[4] for r in known), D(0))) == (
            pl.known_bills, pl.known_net_sales, pl.known_cost)


@pytest.fixture
async def cancel_afterwards(client, admin_token):
    """Bills this test saves are cancelled at teardown, also when an assertion fails, so later tests (for
    example ``test_repair_orders``) see no extra active bill dated today."""
    ids: list[int] = []
    yield ids
    h = _h(admin_token)
    for sid in ids:
        r = await cancel(client, h, sid, settlement="credit")
        assert r.status_code == 200, r.text


async def test_repair_bills_count_as_bills_but_add_no_pieces(client, admin_token, cancel_afterwards):
    """NA8's basis: Sales Bills ``totals.bills`` counts a repair bill; ``items`` and the weight do not."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    async with AsyncSessionLocal() as s:
        before = await sources.sale_totals(s, TODAY, TODAY)
    r = await bill_repair(client, h, await repair(client, h, c), payments=[{"mode": "Cash", "amount": "880"}])
    assert r.status_code == 201, r.text
    cancel_afterwards.append(r.json()["id"])
    async with AsyncSessionLocal() as s:
        after = await sources.sale_totals(s, TODAY, TODAY)
    assert (after.bills - before.bills, after.items - before.items, after.gross_wt - before.gross_wt) == (1, 0, 0)


async def test_the_na11_queries_on_the_test_database(client, admin_token):
    """Bills moved 200 days back (restored afterwards): a regular customer with no other activity is listed;
    one with a Product Order today is active; one with bills on a single date is not regular."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    regular = await customer(client, h, name="Na11 Regular")
    ordered = await customer(client, h, name="Na11 Ordered")
    once = await customer(client, h, name="Na11 Once")
    ids = {}
    for cust in (regular, ordered, once):
        for _ in range(2):
            s = await saved(client, h, bill(cust, [await piece_piece(client, h, c)], silver_rate=None))
            ids.setdefault(cust, []).append(s["id"])
    from tests.test_product_orders import order
    await order(client, h, c, cust=ordered)
    old = {ids[regular][0]: 200, ids[regular][1]: 210, ids[ordered][0]: 200, ids[ordered][1]: 210,
           ids[once][0]: 200, ids[once][1]: 200}
    async with AsyncSessionLocal() as s:
        for sid, days in old.items():
            await s.execute(update(Sale).where(Sale.id == sid).values(bill_date=TODAY - dt.timedelta(days=days)))
        await s.commit()
    try:
        async with AsyncSessionLocal() as s:
            cands = await series.inactive_candidates(s, TODAY - dt.timedelta(days=120))
            assert cands[regular] == TODAY - dt.timedelta(days=200) and ordered in cands and once not in cands
            other = await series.latest_other_activity(s, [regular, ordered])
            assert regular not in other and other[ordered] == TODAY
            fin = await financials(s, [regular])
            assert fin[regular]["last_purchase_date"] == cands[regular]
            sh = _sh(TODAY - dt.timedelta(days=300))
            await insights._inactive(s, sh)
            listed = {x["customer_id"] for card in sh.cards.values() for x in card.customers or []}
            assert regular in listed and ordered not in listed and once not in listed
    finally:
        async with AsyncSessionLocal() as s:
            for sid in old:
                await s.execute(update(Sale).where(Sale.id == sid).values(bill_date=TODAY))
            await s.commit()


async def test_the_endpoint_on_the_test_database(client, admin_token, mixed_bills):
    insights.clear_cache()
    forecast.clear_cache()
    trends.clear_cache()
    r = await _get(client, _h(admin_token), refresh="true")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["records_start"] is not None and body["withheld"] is False
    base, _ = await _user(client, _h(admin_token), ["sale:read"])
    r = await _get(client, base)
    mine = {w["key"] for w in r.json()["waiting"]}
    assert mine <= {"comparisons", "inactive"} and mine <= {w["key"] for w in body["waiting"]}
    insights.clear_cache()


async def test_two_categories_can_share_a_name_and_the_report_keeps_them_apart(client, admin_token):
    """The application allows it (no unique name); the Sales report and the stock outlook give one row each, and
    option A withholds the name. The second category gets its own name back afterwards."""
    h = _h(admin_token)
    c1, c2 = await _ctx(client, h), await _ctx(client, h)
    cats = {c["id"]: c for c in (await client.get("/api/product-categories", headers=h)).json()}
    shared_name, own = cats[c1["cat"]]["name"], cats[c2["cat"]]["name"]

    async def rename(name):
        r = await client.put(f"/api/product-categories/{c2['cat']}", headers=h,
                             json={"name": name, "product_type_id": c2["silver"]})
        assert r.status_code == 200, r.text
    await rename(shared_name)
    try:
        cust = await customer(client, h)
        for c in (c1, c2):
            await saved(client, h, bill(cust, [await piece_piece(client, h, c)], silver_rate=None))
            await piece_piece(client, h, c)                       # one piece left in stock in each
        async with AsyncSessionLocal() as s:
            rep = await sources.sales(s, TODAY, TODAY)
            forecast.clear_cache()
            stock = (await forecast.get_forecast(s, {"*"}, refresh=True)).stock
        assert [r.category for r in rep.by_category].count(shared_name) == 2
        assert [r.category for r in stock.rows].count(shared_name) == 2
        sh = _sh()
        sh.add("going_well", "category", shared_name, insights._Line("GW1", "fact", {}, frozenset({SALE})))
        insights._drop_duplicated_names(sh, _names(rep, rep), [r.category for r in stock.rows])
        assert not sh.cards and sh.withheld
    finally:
        await rename(own)
        forecast.clear_cache()
        insights.clear_cache()
