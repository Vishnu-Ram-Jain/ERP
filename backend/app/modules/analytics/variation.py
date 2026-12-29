"""Business analytics (ERP-DEV-098 Phase 5): the clear-change check and the other insight arithmetic.
Specification: docs/ANALYTICS_MODULE.md §9.3–§9.4 (owner approval 2026-12-29). Pure functions, ``Decimal``
only (no float, no library): every rule is unit-tested.

The check asks whether a change between two 4-week windows is larger than the bill-to-bill variation of
those windows would produce by chance. Each bill is one unit: v is the bill's value (or its share of a
category), V the window's total. A change is "clear" when

* totals:  |ln(V₁ ÷ V₀)| ≥ K × √(Σv₀² ÷ V₀² + Σv₁² ÷ V₁²)
* ratios:  |s₁ − s₀| ≥ K × √(Var₀ + Var₁), with s = Σn ÷ Σd and Var = Σ(n − s·d)² ÷ (Σd)²

with K = 2.5. A total or a denominator of 0 in either window gives no comparison (None)."""
from decimal import ROUND_HALF_UP, Decimal, localcontext

from app.common.money import money
from app.modules.analytics.coverage import CLEAR_CHANGE_K

_ZERO = Decimal(0)
_PCT = Decimal("0.01")


def total_change_is_clear(v0: list[Decimal], v1: list[Decimal], k: Decimal = CLEAR_CHANGE_K) -> bool | None:
    """The totals check; None when either window's total is not positive."""
    t0, t1 = sum(v0, _ZERO), sum(v1, _ZERO)
    if t0 <= 0 or t1 <= 0:
        return None
    with localcontext() as ctx:
        ctx.prec = 34
        spread = (sum((v * v for v in v0), _ZERO) / (t0 * t0) + sum((v * v for v in v1), _ZERO) / (t1 * t1)).sqrt()
        return abs((t1 / t0).ln()) >= k * spread


def ratio_change_is_clear(rows0: list[tuple[Decimal, Decimal]], rows1: list[tuple[Decimal, Decimal]],
                          k: Decimal = CLEAR_CHANGE_K) -> bool | None:
    """The ratios check over per-bill (numerator, denominator) rows; None when either Σd is 0."""
    with localcontext() as ctx:
        ctx.prec = 34
        parts = []
        for rows in (rows0, rows1):
            n = sum((a for a, _ in rows), _ZERO)
            d = sum((b for _, b in rows), _ZERO)
            if d == 0:
                return None
            s = n / d
            parts.append((s, sum(((a - s * b) ** 2 for a, b in rows), _ZERO) / (d * d)))
        (s0, var0), (s1, var1) = parts
        return abs(s1 - s0) >= k * (var0 + var1).sqrt()


BILLS, AVERAGE, DEALER = "bills", "average_bill", "dealer"


def sales_parts(net0: Decimal, net1: Decimal, n0: int, c0: Decimal, n1: int, c1: Decimal) -> dict:
    """GW2 / NA13: the change in net sales in three parts that add up exactly (owner 2026-12-29).

    * bills   B = money((N₁ − N₀) × (A₀ + A₁) ÷ 2): from more (or fewer) customer bills
    * average A = ΔC − B: from a higher (or lower) average customer bill
    * dealer  D = ΔNet − ΔC: dealer bills
    with N the customer bills, C their net sales and A = money(C ÷ N), Business Trends' average bill.
    B + A + D = ΔNet to the paisa. The largest part is the one with the greatest absolute value, with its
    sign; ties go to bills, then average, then dealer. Without customer bills in either window there is no
    bills / average split: only the customer change and the dealer part are given."""
    d_net, d_c = money(net1 - net0), money(c1 - c0)
    dealer = money(d_net - d_c)
    if not n0 or not n1:
        return {"customer_change": d_c, "dealer_part": dealer, "bills_part": None, "average_part": None,
                "largest": None, "largest_value": None}
    a0, a1 = money(c0 / n0), money(c1 / n1)
    bills = money(Decimal(n1 - n0) * (a0 + a1) / 2)
    average = money(d_c - bills)
    largest, value = BILLS, bills
    for name, v in ((AVERAGE, average), (DEALER, dealer)):
        if abs(v) > abs(value):
            largest, value = name, v
    return {"customer_change": d_c, "dealer_part": dealer, "bills_part": bills, "average_part": average,
            "largest": largest, "largest_value": value}


def bought_over_sold_pct(bought: Decimal, returned: Decimal, sold: Decimal) -> Decimal | None:
    """NA8: (bought − returned − sold) ÷ sold × 100, 2 dp ROUND_HALF_UP; None when nothing was sold."""
    if sold <= 0:
        return None
    return ((bought - returned - sold) * 100 / sold).quantize(_PCT, rounding=ROUND_HALF_UP)
