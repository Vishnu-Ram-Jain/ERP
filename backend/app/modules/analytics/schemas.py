"""Business analytics (ERP-DEV-098) responses. Specification: docs/ANALYTICS_MODULE.md §3.

A figure's ``previous`` / ``change_pct`` / ``direction`` are null unless the comparison state is
"ok" (§3.4): the screen then says why there is no comparison instead of showing one."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel

from app.modules.dashboard.schemas import ModeRow, RatePoint
from app.modules.reports.schemas import ExpenseCategoryTotal, PLCategory, PLMonth, StockAgeRow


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


# ------------------------------------------------------------------ Phase 2
class DealerShare(BaseModel):
    """P2: Reports → Purchase by dealer, with its share of the period's gross value."""
    dealer_id: int | None
    dealer: str
    purchases: int
    gross_wt: Decimal
    gross_value: Decimal
    share_pct: Decimal | None       # of Σ gross value; null when that is 0


class MonthWeight(BaseModel):
    """P3: grams bought (posted purchases' gross weight) and sold (active items' gross weight)."""
    month: str                      # YYYY-MM; the period's first and last months may be partial
    bought_wt: Decimal
    sold_wt: Decimal


class PurchaseTrends(BaseModel):
    """P1: Reports → Purchase totals (earlier-calculation purchases are counted, not valued)."""
    purchases: int
    gross_value: Decimal
    gross_wt: Decimal
    pure_wt: Decimal
    earlier_calculation: int
    by_dealer: list[DealerShare] | None     # P2, also needs dealer:read
    bought_vs_sold: list[MonthWeight] | None  # P3, also needs sale:read; by weight only
    # P3 withheld: its months did not add up to the Purchase or Sales report totals (ANALYTICS_MODULE §6.3)
    bought_vs_sold_unreconciled: bool = False


class DealersOwed(BaseModel):
    """P4: Reports → Dealer Outstanding totals now (no as-of history, so never compared)."""
    as_of: dt.date
    dealers: int
    money_payable: Decimal          # the shop owes dealers
    money_receivable: Decimal       # dealers owe the shop
    metal_payable: Decimal
    metal_receivable: Decimal


class StockCost(BaseModel):
    """K1 (sale:view_cost): Reports → Stock known Purchase Value; pieces without one are never valued at 0."""
    known_value: Decimal
    known_pieces: int
    unknown_cost_pieces: int
    coverage_pct: Decimal | None    # known pieces ÷ all in-stock pieces


class SellThrough(BaseModel):
    """K3: sold in the window ÷ (sold in the window + in stock now)."""
    window_from: dt.date
    window_to: dt.date
    days: int
    sold: int
    in_stock: int
    pct: Decimal | None
    early: bool                     # window shorter than 90 days (records start later)


class RateEffectRow(BaseModel):
    purity_id: int
    purity: str
    pieces: int
    net_wt: Decimal
    rate_then: Decimal
    rate_now: Decimal
    effect: Decimal


class RateEffect(BaseModel):
    """K5: Σ net weight × (rate today − rate 30 days earlier) of in-stock weight-priced pieces.
    Indicative only: it is never profit."""
    state: str                      # ok | waiting (no rate on one of the two days)
    rate_date: dt.date              # today
    then_date: dt.date              # today − 30 days
    available_from: dt.date | None  # waiting: the first day both dates can have rates
    rows: list[RateEffectRow]
    total: Decimal | None
    left_out_pieces: int            # no purity, or no rate for their purity on one of the days


class WeekPieces(BaseModel):
    """K6: pieces tagged and pieces sold in one Monday–Sunday week (clipped to the period)."""
    date_from: dt.date
    date_to: dt.date
    tagged: int
    sold: int


class StockTrends(BaseModel):
    as_of: dt.date                  # current stock (a past stock level is not available)
    pieces: int
    gross_wt: Decimal
    net_wt: Decimal
    cost: StockCost | None          # K1, sale:view_cost
    ageing: list[StockAgeRow]       # K2, as Reports → Stock Ageing (known value only with sale:view_cost)
    tagged_by_records_start: int    # K2 note: in-stock pieces with Inward Date on or before D0
    sell_through: SellThrough | None  # K3, also needs sale:read
    rate_effect: RateEffect | None  # K5, also needs metal_rate:read
    pieces_by_week: list[WeekPieces]  # K6


class TopCustomer(BaseModel):
    customer_id: int
    name: str
    code: str
    bills: int
    net_sales: Decimal


class SharedRecord(BaseModel):
    """Walk-in check (owner 2026-12-27): the customer record with the most bills, when it holds at
    least 20 bills and 10 % of the period's customer bills. Counted, never excluded."""
    customer_id: int
    name: str
    code: str
    bills: int
    share_pct: Decimal


class CustomerTrends(BaseModel):
    buying: int                     # C1 distinct customers of the period's customer bills
    first_in_silvix: int            # C2 their first active Silvix bill falls in the period
    returning: int                  # C2 they have an active bill before the period
    first_early: bool               # C2 is an early observation (fewer than 6 complete months of records)
    customer_bills: int
    customer_net_sales: Decimal
    top: list[TopCustomer]          # C3 the 10 largest by net sales
    top_share_pct: Decimal | None   # C3 their share of customer net sales
    shared_record: SharedRecord | None


class RateHistory(BaseModel):
    """R1: the base purity's rate on each day it was set in the period. Gaps are shown, never filled."""
    purity: str
    points: list[RatePoint]
    days: int                       # days of the period
    days_without_rate: int


# ------------------------------------------------------------------ Phase 3
class ProfitMonth(PLMonth):
    """G6: Profit & Loss by month; ``partial`` when the period covers only part of the month."""
    partial: bool


class ProfitTrends(BaseModel):
    """G1–G7, Reports → Profit & Loss's own figures (docs/ANALYTICS_MODULE.md §3.3). Gross profit is
    always "on bills with known cost" with its coverage; bills without a cost are left out, never
    counted as cost 0; net profit only when every bill of the period has a known cost."""
    bills: int
    net_sales: Decimal
    known_bills: int
    known_net_sales: Decimal
    known_cost: Decimal
    coverage_pct: Decimal | None        # known-cost net sales ÷ net sales
    gross_profit: MoneyFigure           # G1; compared only when both periods are complete
    gross_margin_pct: Decimal | None    # G2; null when hidden or without sales
    margin_hidden: bool                 # coverage below 80 %
    incomplete_bills: int               # G3
    incomplete_net_sales: Decimal
    is_complete: bool
    expenses: Decimal
    scheme_costs: Decimal
    net_profit: Decimal | None          # G4: only when is_complete
    by_category: list[PLCategory]       # G5, known-cost bills only
    by_month: list[ProfitMonth]         # G6
    months_early: bool                  # G6 is an early observation (fewer than 6 complete months)
    expenses_by_category: list[ExpenseCategoryTotal] | None  # G7, also needs expense:read


class Trends(BaseModel):
    date_from: dt.date
    date_to: dt.date
    today: dt.date
    generated_at: dt.datetime       # when these figures were calculated (they may come from the cache)
    coverage: Coverage
    comparison: Comparison
    sales: SalesTrends | None       # sale:read
    purchases: PurchaseTrends | None = None   # purchase:read
    dealers_owed: DealersOwed | None = None   # dealer_transaction:read
    stock: StockTrends | None = None          # inventory:read
    customers: CustomerTrends | None = None   # sale:read
    silver_rate: RateHistory | None = None    # metal_rate:read (null with no base purity)
    profit: ProfitTrends | None = None        # report:profit_loss


# ------------------------------------------------------------------ Phase 4 (Forecast & Suggestions, §5)
class Waiting(BaseModel):
    """A card that is not calculated yet: what it needs, what exists, and the first day it can be."""
    key: str
    title: str
    state: str                          # waiting | not_available
    needs: str
    has: str
    available_from: dt.date | None      # null: no date can be given (no bills yet, or a later phase)


class Range(BaseModel):
    value: Decimal
    low: Decimal
    high: Decimal


class Quality(BaseModel):
    """§5.2: how the method was chosen, how it did on origins held out from that choice, and the label."""
    method: str                         # weekday_average | holt | baseline (the one shown)
    selection: str                      # holdout (older origins chose, newer ones test) | baseline_only (too few)
    horizon_steps: int                  # H: 1 (the 7-day estimate: one whole week of 7 days), 4 weeks, 3 months
    step: str                           # week | month
    selection_origins: int              # complete H-step past forecasts that chose (all ending before the holdout)
    evaluation_origins: int             # complete H-step past forecasts held out
    selection_points: int               # the values the WAPE is over: days for the 7-day estimate, else weeks / months
    evaluation_points: int
    method_select_wape_pct: Decimal | None    # WAPE of the complete selection forecasts; null with baseline_only
    baseline_select_wape_pct: Decimal | None
    wape_pct: Decimal | None            # the method shown, on the evaluation origins
    baseline_wape_pct: Decimal | None   # the baseline, on the same evaluation origins
    inside: int                         # evaluation estimates inside the range known at their origin ...
    tested: int                         # ... of this many
    coverage_pct: Decimal | None        # inside ÷ tested; the range aims at 80 %
    confidence: str                     # high | medium | low | withheld


class DayEstimate(BaseModel):
    day: dt.date
    sales: Decimal
    bills: Decimal
    no_sale_weeks: int                  # of the last ``weeks_seen`` same weekdays, how many recorded no sale
    weeks_seen: int                     # (there is no shop calendar: this is not a closed day)


class NextDays(BaseModel):
    date_from: dt.date
    date_to: dt.date
    sales: Range
    bills: Range
    days: list[DayEstimate]
    sales_quality: Quality
    bills_quality: Quality


class WeekEstimate(BaseModel):
    week_start: dt.date
    week_end: dt.date
    sales: Range


class NextWeeks(BaseModel):
    weeks: list[WeekEstimate]
    total: Decimal                      # the sum of the weekly estimates
    quality: Quality


class MonthEstimate(BaseModel):
    month: str
    sales: Range


class NextMonths(BaseModel):
    months: list[MonthEstimate]
    quality: Quality


class SeasonFactor(BaseModel):
    month: int                          # 1-12
    factor: Decimal                     # the month's average ÷ the average month
    seen: int                           # complete months of that calendar month


class CategoryDemand(BaseModel):
    category: str
    pieces_12w: int                     # pieces sold in the last 12 complete weeks (all active bills)
    expected_pieces: int | None         # pieces_12w × (4-week estimate ÷ net sales of those 12 weeks); null under 30
    value_allocation: Decimal | None    # an allocation, not a separate forecast: the category's share of item
                                        # value in the 12 weeks × the 4-week estimate; null under 30
    confidence: str                     # never above the 4-week estimate's; withheld under 30 pieces


class CoverRow(BaseModel):
    category: str
    in_stock: int                       # the Stock Report's rule
    reserved: int                       # in stock but reserved for a Product Order
    available: int                      # in_stock − reserved
    sold: int                           # from open stock in the last ``weeks_used`` complete weeks (no order bills)
    per_week: Decimal
    needed_for_target: Decimal          # forecast consumption over the cover target: pace per day × target days
    days_of_cover: Decimal | None       # available ÷ pace per day; null under 10 pieces sold
    pace: str                           # ok | too_few_sales | no_sales | waiting (under 4 complete weeks)
    last_sale: dt.date | None           # latest bill date of the category, any active bill
    slow_pieces: int                    # available pieces held ≥ the slow-moving days (0 before that much observation)
    slow_share_pct: Decimal | None
    go_live_pieces: int                 # before enough observation: available pieces tagged at or before go-live
    no_sale_since_go_live: bool         # before enough observation: no sale of the category since go-live
    may_run_out: bool                   # days of cover < the cover target (30 days)
    no_recent_sale: bool                # no recorded sale for ≥ the slow-moving days (90)
    slow_share_high: bool               # > 30 % of the available pieces held ≥ the slow-moving days
    slow_to_clear: bool                 # > 182 days of cover (more than 26 weeks to clear)
    may_stay_unsold: bool               # any of the three above; each is shown on its own


class StockOutlook(BaseModel):
    """K4 and the stock signals (`inventory:read`; owner 2026-12-28: 30-day cover, 90 days without a sale)."""
    state: str                          # ready | early | waiting (days of cover not yet: under 4 weeks)
    weeks_used: int
    cover_target_days: int
    slow_moving_days: int
    observed_days: int                  # complete days since go-live (D0 to yesterday)
    slow_ready: bool                    # observed_days ≥ slow_moving_days
    slow_ready_from: dt.date | None     # D0 + slow_moving_days
    rows: list[CoverRow]


class WeekPoint(BaseModel):
    week_start: dt.date
    week_end: dt.date
    sales: Decimal
    bills: int


class Forecast(BaseModel):
    """Forecast & Suggestions (ERP-DEV-098 Phase 4): as of yesterday, complete days and weeks only."""
    today: dt.date
    as_of: dt.date                      # yesterday
    generated_at: dt.datetime
    records_start: dt.date | None
    complete_weeks: int
    complete_months: int
    bills_in_weeks: int                 # bills in the complete weeks used
    weekly: list[WeekPoint]             # the last 26 complete weeks
    next_days: NextDays | None
    next_weeks: NextWeeks | None
    next_months: NextMonths | None
    seasons: list[SeasonFactor] | None
    categories: list[CategoryDemand] | None
    stock: StockOutlook | None          # needs inventory:read
    waiting: list[Waiting]              # every estimate not calculated, in card order


# ------------------------------------------------------------------ Phase 5: insights (ANALYTICS_MODULE §9)
# Response models only. The shared result the server computes once is internal (``insights._Shared``):
# it is never returned. Each response is built from it for the user's own permissions.
Figure = Decimal | int | str | dt.date | bool | None


class InsightLine(BaseModel):
    rule: str                           # GW1, NA1, ... (the line's own rule)
    kind: str                           # fact | estimate
    figures: dict[str, Figure]          # the numbers the line states; the wording is the screen's


class InactiveCustomer(BaseModel):      # NA11, only with customer:read
    customer_id: int
    name: str
    code: str
    last_purchase: dt.date
    last_activity: dt.date              # the latest active bill, non-cancelled order or active savings payment


class InsightCard(BaseModel):
    key: str                            # stable per subject and column ("Hide for 4 weeks")
    column: str                         # going_well | needs_attention
    rule: str                           # the card's first rule (its place in the fixed order)
    subject: str                        # a category, "shop" or "customers"
    lines: list[InsightLine]
    customers: list[InactiveCustomer] | None = None   # NA11 names: only with customer:read
    more_customers: int = 0             # NA11: customers beyond the names listed (only with customer:read)


class InsightWaiting(BaseModel):
    key: str
    rules: list[str]
    needs: str
    available_from: dt.date | None      # None before the first bill


class InsightWindows(BaseModel):
    earlier_from: dt.date
    earlier_to: dt.date
    latest_from: dt.date
    latest_to: dt.date


class Insights(BaseModel):
    """Suggestions (Going well / Needs attention), for the user's permissions (sale:read)."""
    today: dt.date
    generated_at: dt.datetime
    records_start: dt.date | None
    windows: InsightWindows
    months: list[str]                   # NA8: the last 2 complete calendar months ("YYYY-MM")
    going_well: list[InsightCard]
    needs_attention: list[InsightCard]
    waiting: list[InsightWaiting]
    withheld: bool                      # P1: an insight this user may see could not be checked and is not shown
