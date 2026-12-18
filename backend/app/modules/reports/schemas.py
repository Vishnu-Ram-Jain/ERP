import datetime as dt
from decimal import Decimal

from pydantic import BaseModel

from app.modules.dashboard.schemas import ModeRow, ProductRow, PurchaseDay, PurchaseGroup, SalesSummary


class Period(BaseModel):
    date_from: dt.date
    date_to: dt.date


# ----------------------------------------------------------------- Sales report
class RevenueTotals(BaseModel):
    """Bills dated in the period (active bills, current figures after any edit)."""
    bills: int
    subtotal: Decimal
    discount: Decimal               # line + bill discounts
    taxable: Decimal                # net sales, excluding GST
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    gst: Decimal
    bill_total: Decimal
    exchange_applied: Decimal
    net_payable: Decimal


class RevenueRow(BaseModel):
    period: str                     # YYYY-MM-DD or YYYY-MM
    bills: int
    taxable: Decimal
    gst: Decimal
    bill_total: Decimal
    exchange_applied: Decimal
    net_payable: Decimal


class EmployeeRow(BaseModel):
    employee: str
    bills: int
    taxable: Decimal
    bill_total: Decimal


class SalesReport(BaseModel):
    period: Period
    revenue: RevenueTotals          # by bill date
    by_period: list[RevenueRow]
    by_category: list[ProductRow]
    by_employee: list[EmployeeRow]
    # Money by the date it moved (payment date), on any bill: not the same as revenue.
    collections: list[ModeRow]
    collections_total: ModeRow
    summary: SalesSummary


# ----------------------------------------------------------------- Purchase report
class DealerPurchaseRow(BaseModel):
    dealer_id: int | None
    dealer: str
    purchases: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    gross_value: Decimal            # purchases with the current calculation (earlier ones: count only)
    mc: Decimal
    tax: Decimal
    net_payable: Decimal
    earlier_calculation: int


class DealerReturnRow(BaseModel):
    dealer_id: int
    dealer: str
    notes: int
    pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    purchase_value: Decimal         # the returned goods' original cost
    value_returned: Decimal         # financial amount the dealer owes for the note
    metal_returned: Decimal         # pure grams the dealer owes for the note


class ReturnsSection(BaseModel):
    totals: DealerReturnRow
    by_dealer: list[DealerReturnRow]


class PurchaseReport(BaseModel):
    period: Period
    totals: PurchaseGroup
    by_business_model: list[PurchaseGroup]
    by_dealer: list[DealerPurchaseRow]
    daily: list[PurchaseDay]
    returns: ReturnsSection | None  # only with purchase_return:read; shown apart, never netted


# ----------------------------------------------------------------- Dealer ledger
class DealerLedgerRow(BaseModel):
    dealer_id: int
    dealer: str
    code: str
    brought_forward_value: Decimal  # + Credit (the shop owes) / - Debit (the dealer owes)
    brought_forward_metal: Decimal
    debit_value: Decimal
    credit_value: Decimal
    debit_metal: Decimal
    credit_metal: Decimal
    closing_value: Decimal
    closing_metal: Decimal
    entries: int


class DealerLedgerReport(BaseModel):
    period: Period
    items: list[DealerLedgerRow]
    totals: DealerLedgerRow


# ----------------------------------------------------------------- Expense report
class ExpenseGroupRow(BaseModel):
    category_id: int
    category: str
    subcategory_id: int | None
    subcategory: str                # "" for the category's total row
    count: int
    amount: Decimal


class ExpenseMonthRow(BaseModel):
    month: str
    count: int
    amount: Decimal


class ExpenseModeRow(BaseModel):
    mode: str
    amount: Decimal


class ExpenseReport(BaseModel):
    period: Period
    count: int
    amount: Decimal
    by_category: list[ExpenseGroupRow]      # each category, then its subcategories
    by_month: list[ExpenseMonthRow]
    by_mode: list[ExpenseModeRow]


# ----------------------------------------------------------------- Profit & Loss
class IncompleteItem(BaseModel):
    sale_id: int
    bill_no: str
    bill_date: dt.date
    tag_number: str
    item_name: str
    line_value: Decimal
    reason: str                     # "cost unknown" / "reacquired own product (ERP-DEV-077)"


class IncompleteBill(BaseModel):
    sale_id: int
    bill_no: str
    bill_date: dt.date
    party_name: str
    taxable: Decimal
    items: int                      # affected items on the bill


class ExpenseCategoryTotal(BaseModel):
    category: str
    amount: Decimal


class ProfitLoss(BaseModel):
    period: Period
    # Every active bill dated in the period.
    bills: int
    net_sales: Decimal              # excluding GST
    gst: Decimal                    # collected for the government: not income
    # Bills whose every item has a recorded acquisition cost.
    known_bills: int
    known_net_sales: Decimal
    known_cost: Decimal
    gross_profit: Decimal
    gross_margin_pct: Decimal | None
    # Bills with an unknown or unreliable cost: left out of the profit, never counted as cost 0.
    incomplete_bills: int
    incomplete_net_sales: Decimal
    incomplete: list[IncompleteBill]
    incomplete_items: list[IncompleteItem]
    # Operating expenses dated in the period (active).
    expenses: Decimal
    expenses_by_category: list[ExpenseCategoryTotal]
    net_profit: Decimal             # gross profit (known-cost bills) - expenses
    is_complete: bool
    warning: str
    # Own products taken back in an exchange in the period (ERP-DEV-077): not a loss or income.
    own_product_takebacks: int
    own_product_takeback_value: Decimal
    notes: list[str]
