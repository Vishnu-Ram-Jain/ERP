"""Dashboard summary (Phase 3, item 12). Read-only; every figure comes from stored data.

A section is ``null`` when the user may not read its data (purchases: purchase:read; stock and
markup: inventory:read, and for markup also sale:view_cost (ERP-DEV-082); rates: metal_rate:read or metal_rate:manage; sales and exchange: sale:read)."""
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


class ProductRow(BaseModel):
    """One category of the period (the saved category name of the sold piece / exchange row)."""
    category: str
    pieces: int
    net_wt: Decimal
    value: Decimal


class SalesSummary(BaseModel):
    """Sales of the period (ERP-DEV-057). Cancelled bills and items removed by a bill edit are
    left out; every figure comes from the saved bills (their current revision).

    Date scopes:
    * bill figures (bills, items, totals, outstanding, pending delivery): ACTIVE bills whose
      Bill Date is in the period; ``outstanding`` and ``pending_delivery`` are what those bills
      still have outstanding / undelivered NOW (not an as-of-date balance);
    * ``received`` / ``refunded``: money that changed hands on any bill, by the date of the
      event (sale, later collection, edit or cancellation refund; dealer settlement money
      allocated to sale bills by its transaction date). Customer Balance, old silver exchange
      and dealer metal settlement are not money and are never counted."""
    bills: int
    items: int
    bill_total: Decimal            # Total Sales Value: after discounts, with GST, before exchange
    exchange_applied: Decimal      # exchange set against the bills (at most each bill's total)
    net_payable: Decimal
    credit_used: Decimal           # Customer Balance used on those bills (not money)
    outstanding: Decimal           # current amount due on those bills
    pending_delivery: int          # items on those bills not yet delivered
    received: Decimal              # money received in the period
    refunded: Decimal              # money refunded in the period
    net_received: Decimal          # received - refunded
    dealer_txn_received: Decimal = Decimal("0")   # part of received: Dealer Transaction money on sale bills
    # Part of received: Product Order advances (money held for orders, not sales). Order advances
    # refunded are part of refunded.
    order_advances: Decimal = Decimal("0")
    by_product: list[ProductRow]


class ProcessRow(BaseModel):
    """ERP-DEV-087: exchange old silver of the period by process status."""
    status: str                    # awaiting / pending / processed
    entries: int
    gross_wt: Decimal
    pure_wt: Decimal


class ShopMetalSummary(BaseModel):
    """ERP-DEV-087: the Shop Metal Stock (pure grams) and its movements dated in the period."""
    balance: Decimal
    melting_in: Decimal
    dealer_received: Decimal
    dealer_paid: Decimal
    adjustments: Decimal           # opening + adjustments (signed)
    transfers: Decimal = Decimal("0")     # from (+) and to (-) other branches


class ExchangeSummary(BaseModel):
    """Old silver taken in on ACTIVE bills dated in the period (ERP-DEV-058), from the saved
    exchange rows (never revalued). Rows of cancelled bills are left out."""
    bills: int                     # bills with an exchange
    entries: int
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    value: Decimal                 # total value of the old silver received
    applied: Decimal               # set against the bills (value = applied + excess)
    excess_credited: Decimal       # excess kept as the party's credit
    excess_paid_out: Decimal       # excess paid out (Cash / UPI / Bank Transfer)
    by_product: list[ProductRow]
    # ERP-DEV-075: the shop's own sold pieces taken back (back in stock, not old silver). They are not in the
    # old-silver figures above, but their value is part of applied + excess:
    # value + own_product_value = applied + excess_credited + excess_paid_out.
    own_product_entries: int = 0
    own_product_value: Decimal = Decimal("0.00")
    process: list[ProcessRow] = []     # ERP-DEV-087: Awaiting Processing / Processing Pending / Processed


class ModeRow(BaseModel):
    mode: str
    received: Decimal              # money in
    paid: Decimal                  # money out: refunds (sales) or paid to dealers
    net: Decimal                   # received - paid


class PaymentsByMode(BaseModel):
    """Actual money by payment mode in the period (owner 2026-12-17, item 3), by the date the
    money moved. Customer Balance, old silver exchange (its value and any excess paid out,
    reported on the Exchange card) and metal are not money and are never counted.

    * ``sales`` (sale:read): ``sale_payments`` on any bill by event date, and Product Order
      advances by the date they moved: received = payments, paid = refunds. The total received + ``SalesSummary.dealer_txn_received`` equals
      ``SalesSummary.received``, and the total paid equals ``SalesSummary.refunded``.
    * ``dealer_transactions`` (dealer_transaction:read): the money rows of every active Dealer
      Transaction (current version) by transaction date: received = Receive, paid = Pay. Money
      received for dealer sale bills is counted here, not in ``sales``."""
    sales: list[ModeRow] | None = None
    sales_total: ModeRow | None = None
    dealer_transactions: list[ModeRow] | None = None
    dealer_transactions_total: ModeRow | None = None


class DashboardSummary(BaseModel):
    date_from: dt.date
    date_to: dt.date
    today: dt.date
    rates_today: list[DailyRateRow] | None
    purchases: PurchaseSummary | None
    stock: StockSummary | None
    markup: MarkupSummary | None
    rate_trend: RateTrend | None
    sales: SalesSummary | None = None          # sale:read
    exchange: ExchangeSummary | None = None    # sale:read
    payments_by_mode: PaymentsByMode | None = None   # sale:read and / or dealer_transaction:read
    shop_metal: ShopMetalSummary | None = None       # shop_metal:read (ERP-DEV-087)
