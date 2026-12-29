"""Business analytics Phase 5: the clear-change check and the other insight arithmetic (ERP-DEV-098;
docs/ANALYTICS_MODULE.md §9.3–§9.4). Pure functions: no database."""
import datetime as dt
from decimal import Decimal as D

import pytest

from app.modules.analytics import coverage as cov
from app.modules.analytics import forecast
from app.modules.analytics import variation as v

d = dt.date


# ------------------------------------------------------------------ totals: |ln(V1/V0)| ≥ 2.5 √(Σv0²/V0² + Σv1²/V1²)
def test_a_50_pct_rise_over_30_equal_bills_is_not_clear():
    # ln 1.5 = 0.405 < 2.5 × √(1/30 + 1/30) = 0.645
    assert v.total_change_is_clear([D(100)] * 30, [D(150)] * 30) is False


def test_a_50_pct_rise_over_100_equal_bills_is_clear():
    # ln 1.5 = 0.405 ≥ 2.5 × √(1/100 + 1/100) = 0.354
    assert v.total_change_is_clear([D(100)] * 100, [D(150)] * 100) is True


def test_one_large_bill_does_not_make_a_change_clear():
    # V0 400, V1 1,390: ln 3.475 = 1.25 < 2.5 × √(0.025 + 0.520) = 1.85
    assert v.total_change_is_clear([D(10)] * 40, [D(10)] * 39 + [D(1000)]) is False


def test_the_check_is_symmetric_for_falls():
    assert v.total_change_is_clear([D(150)] * 100, [D(100)] * 100) is True


@pytest.mark.parametrize("v0,v1", [([], [D(1)]), ([D(1)], []), ([D(0)], [D(5)])])
def test_no_comparison_without_a_positive_total(v0, v1):
    assert v.total_change_is_clear(v0, v1) is None


# ------------------------------------------------------------------ ratios: |s1 − s0| ≥ 2.5 √(Var0 + Var1)
def test_a_steady_rise_in_a_ratio_is_clear():
    assert v.ratio_change_is_clear([(D(5), D(100))] * 40, [(D(7), D(100))] * 40) is True


def test_a_noisy_two_point_rise_is_not_clear():
    # s 0.05 → 0.07; Var = 40 × 25 ÷ 4,000² each: 2.5 × √(1.25e-4) = 0.028 > 0.02
    rows0 = [(D(0), D(100)), (D(10), D(100))] * 20
    rows1 = [(D(2), D(100)), (D(12), D(100))] * 20
    assert v.ratio_change_is_clear(rows0, rows1) is False


def test_no_ratio_comparison_without_a_denominator():
    assert v.ratio_change_is_clear([(D(0), D(0))], [(D(1), D(10))]) is None
    assert v.ratio_change_is_clear([(D(1), D(10))], []) is None


# ------------------------------------------------------------------ GW2 / NA13: the three parts
def _sum(p):
    return p["bills_part"] + p["average_part"] + p["dealer_part"]


def test_the_parts_add_up_and_the_largest_is_named():
    p = v.sales_parts(D(100000), D(120000), 40, D(80000), 50, D(110000))
    # A0 2,000, A1 2,200: B = 10 × 4,200 ÷ 2 = 21,000; A = 30,000 − 21,000; D = 20,000 − 30,000
    assert (p["bills_part"], p["average_part"], p["dealer_part"], p["customer_change"]) == (
        D("21000.00"), D("9000.00"), D("-10000.00"), D("30000.00"))
    assert _sum(p) == D(20000)
    assert (p["largest"], p["largest_value"]) == (v.BILLS, D("21000.00"))


def test_the_largest_part_keeps_its_sign():
    p = v.sales_parts(D(120000), D(100000), 50, D(110000), 40, D(80000))
    assert (p["largest"], p["largest_value"]) == (v.BILLS, D("-21000.00"))
    assert _sum(p) == D(-20000)


def test_a_dealer_part_can_be_the_largest():
    p = v.sales_parts(D(10000), D(40000), 10, D(10000), 10, D(11000))
    assert (p["bills_part"], p["average_part"], p["dealer_part"]) == (D(0), D("1000.00"), D("29000.00"))
    assert (p["largest"], p["largest_value"]) == (v.DEALER, D("29000.00"))


def test_ties_go_to_bills_then_average_then_dealer():
    # A0 1,000, A1 500: B = 1 × 1,500 ÷ 2 = 750 and A = 0 − 750: equal sizes, bills
    p = v.sales_parts(D(2000), D(2000), 1, D(1000), 2, D(1000))
    assert (p["bills_part"], p["average_part"]) == (D("750.00"), D("-750.00"))
    assert p["largest"] == v.BILLS
    # B 0, A 500, D −500: average
    p = v.sales_parts(D(2000), D(2000), 2, D(1000), 2, D(1500))
    assert (p["bills_part"], p["average_part"], p["dealer_part"]) == (D(0), D("500.00"), D("-500.00"))
    assert p["largest"] == v.AVERAGE


def test_the_parts_are_rounded_half_up_and_still_add_up_exactly():
    # A0 = money(100.01 ÷ 2) = 50.01 (50.005 half up); B = money(1 × (50.01 + 50.00) ÷ 2) = 50.01
    p = v.sales_parts(D("100.01"), D("150.01"), 2, D("100.01"), 3, D("150.00"))
    assert p["bills_part"] == D("50.01")
    assert p["average_part"] == D("-0.02") and p["dealer_part"] == D("0.01")
    assert _sum(p) == D("50.00")


@pytest.mark.parametrize("n0,n1", [(0, 5), (5, 0), (0, 0)])
def test_without_customer_bills_in_a_window_there_is_no_bills_or_average_part(n0, n1):
    p = v.sales_parts(D(1000), D(3000), n0, D(0) if not n0 else D(500), n1, D(0) if not n1 else D(800))
    assert (p["bills_part"], p["average_part"], p["largest"]) == (None, None, None)
    assert p["customer_change"] + p["dealer_part"] == D(2000)


# ------------------------------------------------------------------ NA8
def test_bought_over_sold():
    assert v.bought_over_sold_pct(D("1200"), D("50"), D("1000")) == D("15.00")
    assert v.bought_over_sold_pct(D("1150.125"), D(0), D("1000")) == D("15.01")     # 15.0125 half up
    assert v.bought_over_sold_pct(D("900"), D(0), D("1000")) == D("-10.00")
    assert v.bought_over_sold_pct(D("900"), D(0), D(0)) is None


# ------------------------------------------------------------------ windows and availability dates
@pytest.mark.parametrize("today,latest,earlier", [
    (d(2026, 12, 29), (d(2026, 11, 30), d(2026, 12, 27)), (d(2026, 11, 2), d(2026, 11, 29))),
    (d(2026, 12, 28), (d(2026, 11, 30), d(2026, 12, 27)), (d(2026, 11, 2), d(2026, 11, 29))),
    (d(2026, 12, 27), (d(2026, 11, 23), d(2026, 12, 20)), (d(2026, 10, 26), d(2026, 11, 22))),
])
def test_the_two_four_week_windows(today, latest, earlier):
    assert cov.insight_windows(today) == (earlier, latest)


def test_the_last_complete_months():
    assert cov.last_complete_months(d(2026, 12, 29), 2) == [(d(2026, 10, 1), d(2026, 10, 31)),
                                                            (d(2026, 11, 1), d(2026, 11, 30))]
    assert cov.last_complete_months(d(2027, 1, 1), 2) == [(d(2026, 11, 1), d(2026, 11, 30)),
                                                          (d(2026, 12, 1), d(2026, 12, 31))]


def test_the_availability_dates_of_the_specification():
    """D0 15-12-2026 (illustrative): the dates ANALYTICS_MODULE §9.8 lists."""
    d0 = d(2026, 12, 15)
    assert forecast.weeks_date(d0, cov.INSIGHT_MIN_WEEKS) == d(2027, 2, 15)          # comparisons
    assert forecast.months_date(d0, cov.BOUGHT_MONTHS) == d(2027, 3, 1)               # NA8
    assert forecast.weeks_date(d0, forecast.COVER_MIN_WEEKS) == d(2027, 1, 18)        # NA2b
    assert forecast.weeks_date(d0, forecast.COVER_READY_WEEKS) == d(2027, 3, 15)      # NA2a
    assert d0 + dt.timedelta(days=90) == d(2027, 3, 15)                               # NA3–NA5 (90 days)
    assert d0 + dt.timedelta(days=cov.INACTIVE_MIN_RECORD_DAYS) == d(2027, 6, 13)     # NA11
