"""Dashboard summary (Phase 3, item 12). Read-only; every figure comes from stored data.

A section is ``null`` when the user may not read its data (purchases: purchase:read; stock and
markup: inventory:read; rates: metal_rate:read or metal_rate:manage)."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel

from app.modules.metal_rates.schemas import DailyRateRow


class PurchaseGroup(BaseModel):
    """Posted purchases of the period (cancelled and draft purchases are not counted)."""
    business_model: str            # "All", "Cash and Carry", "Credit", ...
    count: int
    # Gross Value = Metal Value + Piece Value + Other Charges, before tax (settlement-rule
    # purchases only: earlier purchases do not store it and are counted in earlier_calculation).
    gross_value: Decimal
    net_payable: Decimal           # Σ Net Payable (money owed after tax, TCS, Round Off and TDS)
    gross_wt: Decimal
    pure_wt: Decimal
    earlier_calculation: int       # purchases with the historical calculation (no Gross Value)


class PurchaseDay(BaseModel):
    date: dt.date
    count: int
    gross_value: Decimal
    net_payable: Decimal


class PurchaseSummary(BaseModel):
    totals: PurchaseGroup
    by_business_model: list[PurchaseGroup]   # sums to ``totals``
    daily: list[PurchaseDay]                 # days with purchases, oldest first


class StockSummary(BaseModel):
    """Pieces in stock now (status in_stock, not deleted), whatever the period."""
    pieces: int
    gross_wt: Decimal
    pure_wt: Decimal
    tagged_in_period: int          # pieces tagged from purchases with an inward date in the period
    rate_date: dt.date             # today: the date of the rates used for the value
    # Indicative Stock Metal Value: Σ over purities of net weight (Gross − Less Wt, the same
    # weight Pure Wt is based on) x today's rate of exactly that purity. null when no piece
    # could be valued (e.g. today's rate is not set). Not an accounting inventory value,
    # selling price or profit.
    metal_value: Decimal | None
    valued_pieces: int
    unrated_pieces: int            # their purity has no rate today
    no_purity_pieces: int          # Piece-line pieces and other items without a purity


class MarkupSummary(BaseModel):
    """Expected MC markup of the pieces in stock: Σ (net Sale MC − net Purchase MC) over the
    pieces whose Sale MC amount can be calculated now (MC Type /gm or /pcs, Sale MC set).
    The others are only counted: Sale MC not set, or MC Type "%" (amount only at sale).
    Pieces bought at a Piece Rate have no making charges and are not counted at all."""
    expected_markup: Decimal
    pieces_with_sale_mc: int
    pieces_without_sale_mc: int    # Sale MC not set (pieces from before Phase 3)
    pieces_percent_mc: int         # MC Type "%": Sale MC kept, amount not calculable before Sales


class RatePoint(BaseModel):
    date: dt.date
    rate: Decimal


class RateTrend(BaseModel):
    """The entered 99.9 rate of the last 30 days (days without a rate are absent)."""
    purity_label: str
    points: list[RatePoint]
    latest_date: dt.date | None
    latest_rate: Decimal | None
    previous_date: dt.date | None  # the rate recorded before the latest one
    previous_rate: Decimal | None
    today_set: bool


class DashboardSummary(BaseModel):
    date_from: dt.date
    date_to: dt.date
    today: dt.date
    rates_today: list[DailyRateRow] | None
    purchases: PurchaseSummary | None
    stock: StockSummary | None
    markup: MarkupSummary | None
    rate_trend: RateTrend | None
