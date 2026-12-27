"""Business analytics (ERP-DEV-098) responses. Specification: docs/ANALYTICS_MODULE.md §3.

A figure's ``previous`` / ``change_pct`` / ``direction`` are null unless the comparison state is
"ok" (§3.4): the screen then says why there is no comparison instead of showing one."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel

from app.modules.dashboard.schemas import ModeRow


class Coverage(BaseModel):
    """How much history exists (§4)."""
    records_start: dt.date | None   # D0: the first active bill's date; null with no bills
    days: int                       # D0 to today, both counted; 0 with no bills
    complete_weeks: int             # Monday–Sunday weeks wholly after D0 and before today
    early: bool                     # fewer than 8 complete weeks: comparisons are early observations


class Comparison(BaseModel):
    state: str                      # ok | no_history | too_few
    basis: str                      # week | month | fy | custom: how the previous period was chosen
    date_from: dt.date              # the previous period (§3.4 rule 1)
    date_to: dt.date
    early: bool


class MoneyFigure(BaseModel):
    value: Decimal | None
    previous: Decimal | None = None
    change_pct: Decimal | None = None
    direction: str | None = None    # up | down | same (within ±5 %)


class CountFigure(BaseModel):
    value: int
    previous: int | None = None
    change_pct: Decimal | None = None
    direction: str | None = None


class DayPoint(BaseModel):
    date: dt.date
    net_sales: Decimal | None       # null before the first Silvix bill (not drawn); 0 on a day without bills
    bills: int | None


class CategoryRow(BaseModel):
    """S7 / S8: item value by category (Repair Services: repair charges, no pieces)."""
    category: str
    pieces: int
    net_wt: Decimal
    value: Decimal
    previous_value: Decimal | None = None
    previous_pieces: int | None = None
    change_pct: Decimal | None = None
    direction: str | None = None
    comparable: bool = False        # comparison "ok" and at least 10 pieces in both periods


class ToCollect(BaseModel):
    """M2: Reports → Customer Outstanding totals now (no as-of history, so never compared)."""
    as_of: dt.date
    receivable: Decimal
    customers_owing: int
    overdue: Decimal
    overdue_bills: int


class SalesTrends(BaseModel):
    net_sales: MoneyFigure          # S1 Σ taxable value
    bills: CountFigure              # S2
    average_bill: MoneyFigure       # S3 customer bills only; null value without customer bills
    customer_bills: int
    items: CountFigure              # S4
    weight_sold: Decimal            # S4, grams 3 dp
    gross_sales: Decimal            # Σ subtotal
    discount: MoneyFigure           # S5 line + bill discounts (coupons included)
    discount_share_pct: Decimal | None
    previous_discount_share_pct: Decimal | None = None
    bill_total: Decimal
    exchange_applied: Decimal
    exchange_share_pct: Decimal | None   # M3
    money_collected: MoneyFigure    # M1 net received (by payment date)
    received: Decimal
    refunded: Decimal
    collections: list[ModeRow]      # M1 by mode (Reports → Sales collections)
    daily: list[DayPoint]           # S6, every day of the period
    previous_daily: list[DayPoint] | None = None
    categories: list[CategoryRow]
    category_adjustment: Decimal    # net sales − Σ category values: bill-level discounts and adjustments
    to_collect: ToCollect


class Trends(BaseModel):
    date_from: dt.date
    date_to: dt.date
    today: dt.date
    generated_at: dt.datetime       # when these figures were calculated (they may come from the cache)
    coverage: Coverage
    comparison: Comparison
    sales: SalesTrends | None       # sale:read
