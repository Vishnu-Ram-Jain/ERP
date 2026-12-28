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


class SaleGroupRow(BaseModel):
    """A breakdown row from the bills' active items (an item belongs to one group; a bill with
    items in several groups is in each of them, so these rows are not added to the bill totals)."""
    key: str
    label: str
    bills: int
    items: int
    net_wt: Decimal
    value: Decimal                  # Σ line value (after line discounts, before bill discount, excl. GST)


class SalesExtra(BaseModel):
    pieces: int
    credit_used: Decimal            # Customer Balance used (not money)
    customer_outstanding: Decimal   # amount due on these customer bills (current)
    dealer_outstanding: Decimal     # amount due on these dealer bills (current, before settlements)
    pending_delivery: int           # items not yet delivered
    received: Decimal               # money by payment date (payments)
    refunded: Decimal
    net_received: Decimal


class SalesReport(BaseModel):
    period: Period
    extra: SalesExtra | None = None
    by_subcategory: list[SaleGroupRow] = []
    by_product_type: list[SaleGroupRow] = []
    by_section: list[SaleGroupRow] = []
    by_party_type: list[SaleGroupRow] = []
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
    figures: "PurchaseRows | None" = None       # totals over every matching purchase (items empty)
    by_month: list[PurchaseDay] = []
    by_category: list["PurchaseItemGroup"] = []
    by_subcategory: list["PurchaseItemGroup"] = []
    by_product_type: list[DealerPurchaseRow] = []


class PurchaseItemGroup(BaseModel):
    """From the purchases' active lines (a purchase with lines in several groups is in each)."""
    key: str
    label: str
    purchases: int
    pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    mc: Decimal
    sub_total: Decimal              # Σ line sub-totals (purchases with the current calculation)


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
    current_value: Decimal = Decimal("0")     # opening + the whole ledger (today)
    current_metal: Decimal = Decimal("0")


class DealerBranchRow(BaseModel):
    """The entries of the period made at one branch: parts of the dealer's one balance, never a balance of their own."""
    dealer_id: int
    dealer: str
    branch: str
    entries: int
    debit_value: Decimal
    credit_value: Decimal
    debit_metal: Decimal
    credit_metal: Decimal


class DealerLedgerReport(BaseModel):
    period: Period
    items: list[DealerLedgerRow]
    totals: DealerLedgerRow
    by_branch: list[DealerBranchRow] = []        # with several branches


# ----------------------------------------------------------------- Expense report
class ExpenseGroupRow(BaseModel):
    category_id: int
    category: str
    subcategory_id: int | None
    subcategory: str                # "" for the category's total row
    count: int
    amount: Decimal
    pct: Decimal = Decimal("0")     # of the report's total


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
    by_paid_to: list[ExpenseModeRow] = []   # mode = the Paid To name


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


class GstCostRow(BaseModel):
    """One amount of GST that can never be claimed, behind a line of the Profit & Loss."""
    line: str                       # in_cost, not_recoverable, gifts, expenses, interest, transfer_loss
    day: dt.date
    amount: Decimal
    about: str
    supplier: str = ""
    doc_no: str = ""
    document_id: int | None = None  # its record in the input credit register
    sale_id: int | None = None


class ProfitLoss(BaseModel):
    period: Period
    # Every active bill dated in the period.
    bills: int
    net_sales: Decimal              # excluding GST
    gst: Decimal                    # collected for the government: not income
    # Bills whose every item has a recorded acquisition cost.
    known_bills: int
    known_net_sales: Decimal
    known_cost: Decimal             # Purchase Value
    gst_in_cost: Decimal = Decimal("0")     # GST that could never be claimed, saved with these bills (GST Phase 2)
    gross_profit: Decimal
    gross_margin_pct: Decimal | None
    # Bills with an unknown or unreliable cost: left out of the profit, never counted as cost 0.
    incomplete_bills: int
    incomplete_net_sales: Decimal
    incomplete: list[IncompleteBill]
    incomplete_items: list[IncompleteItem]
    # GST that became a cost after its goods were sold, or of silver received: in the month it became known.
    gst_not_recoverable: Decimal = Decimal("0")
    gst_interest: Decimal = Decimal("0")    # interest and late fee of the GSTR-3B returns filed in the period
    gst_interest_elsewhere: Decimal = Decimal("0")    # the same, left out of a single branch: it is of the whole registration
    # Operating expenses dated in the period (active), without the GST that can still be claimed.
    expenses: Decimal
    expenses_by_category: list[ExpenseCategoryTotal]
    # Tagged pieces given away, at their Purchase Value (GST Phase 1B). Articles bought as gifts are in the expenses.
    gifts_given: Decimal = Decimal("0")
    gifts_unknown: list[str] = []   # given away with no known cost: never counted as 0
    # Goods written off as lost on the way to another branch, at their cost, with the GST that can no longer be claimed.
    transfer_loss: Decimal = Decimal("0")
    transfer_loss_unknown: list[str] = []   # lost with no known cost: never counted as 0
    # gross profit (known-cost bills) - GST not recoverable - GST interest and late fee - expenses - gifts given - stock lost in
    # transfer - scheme costs
    net_profit: Decimal
    is_complete: bool
    warning: str
    # Own products taken back in an exchange in the period (ERP-DEV-077): not a loss or income.
    own_product_takebacks: int
    own_product_takeback_value: Decimal
    notes: list[str]
    gross_sales: Decimal = Decimal("0")         # before discounts, excluding GST
    discount: Decimal = Decimal("0")            # line + bill discounts
    operating_margin_pct: Decimal | None = None  # net profit / known-cost net sales
    by_month: list["PLMonth"] = []
    by_category: list["PLCategory"] = []
    # Savings Scheme (P7, owner 2026-12-23), each part apart; their total is taken from the net profit.
    scheme_benefits: Decimal = Decimal("0")         # bonus + offer at closure (less cancellations, forfeits)
    scheme_rate_difference: Decimal = Decimal("0")  # Weight: value of principal grams used - ₹ collected for them
    scheme_rounding: Decimal = Decimal("0")         # stored rounding of grams -> ₹ on each use
    scheme_costs: Decimal = Decimal("0")
    gst_costs: list[GstCostRow] = []


class PLMonth(BaseModel):
    month: str
    net_sales: Decimal
    known_net_sales: Decimal
    known_cost: Decimal
    gst_in_cost: Decimal = Decimal("0")
    gross_profit: Decimal           # known-cost bills only
    gst_not_recoverable: Decimal = Decimal("0")
    gst_interest: Decimal = Decimal("0")
    expenses: Decimal
    net_profit: Decimal
    gross_margin_pct: Decimal | None
    operating_margin_pct: Decimal | None
    incomplete_bills: int
    gifts_given: Decimal = Decimal("0")
    transfer_loss: Decimal = Decimal("0")
    scheme_costs: Decimal = Decimal("0")   # Savings Scheme benefits + rate difference + rounding of the month


class PLCategory(BaseModel):
    """Gross profit by item category, known-cost bills only (line value - Purchase Value and GST in cost; bill
    discounts are not spread over categories, so these rows can differ from the bill totals by the
    bill discounts of those bills)."""
    category: str
    items: int
    value: Decimal
    cost: Decimal
    gross_profit: Decimal
    margin_pct: Decimal | None


# ----------------------------------------------------------------- Collected / paid for other branches
class AcrossRow(BaseModel):
    key: str
    day: dt.date
    source: str
    txn_type: str
    doc_no: str
    doc_id: int
    can_open: bool
    party: str
    mode: str
    amount: Decimal
    grams: Decimal                   # a dealer settled in silver
    way: str                         # collected | paid
    at: str                          # the branch that took or gave the money
    of: str                          # the branch it belongs to


class AcrossPair(BaseModel):
    at: str
    of: str
    collected: Decimal
    paid: Decimal
    net: Decimal                     # + the first branch holds money of the second
    grams_collected: Decimal
    grams_paid: Decimal


class AcrossReport(BaseModel):
    period: Period
    rows: list[AcrossRow]
    total: int
    amount: Decimal
    grams: Decimal
    pairs: list[AcrossPair]
    hidden_sources: list[str]


# ----------------------------------------------------------------- Day Book (Phase 2)
class DayBookRow(BaseModel):
    day: dt.date
    branch: str = ""                 # where the money moved; when several branches are shown together
    can_open: bool = True            # its document is of a branch of the person
    source: str
    source_label: str
    txn_type: str
    doc_no: str
    doc_id: int
    party: str
    mode: str
    reference: str
    money_in: Decimal
    money_out: Decimal
    user: str
    status: str
    key: str


class DayBookMode(BaseModel):
    mode: str
    money_in: Decimal
    money_out: Decimal
    net: Decimal
    count: int


class DayBookSource(BaseModel):
    source: str
    label: str
    money_in: Decimal
    money_out: Decimal
    count: int


class DayBook(BaseModel):
    period: Period
    sources: list[dict]            # sources this user may see: {key, label}
    hidden_sources: list[str]      # sources left out for lack of permission
    rows: list[DayBookRow]         # one page
    total: int
    money_in: Decimal
    money_out: Decimal
    net: Decimal
    count: int
    by_mode: list[DayBookMode]
    by_source: list[DayBookSource]
    cash_only: bool
    notes: list[str]


# ----------------------------------------------------------------- Outstanding (Phase 2)
class AgeingBucket(BaseModel):
    bucket: str
    count: int
    value: Decimal


class CustomerOutstandingRow(BaseModel):
    customer_id: int
    name: str
    code: str
    mobile: str
    bills: int                       # bills with an amount due
    receivable: Decimal              # Σ amount due (the customer owes)
    credit: Decimal                  # credit the ledger holds for the customer (the shop owes)
    net_balance: Decimal             # ledger balance: + Cr / - Dr
    oldest_bill_date: dt.date | None
    earliest_due_date: dt.date | None
    overdue: Decimal
    overdue_bills: int
    days_overdue: int                # of the earliest overdue Due Date
    last_payment_date: dt.date | None
    mismatch: bool                   # the ledger and the bills disagree (never expected)


class CustomerOutstanding(BaseModel):
    as_of: dt.date                   # current position (today)
    one_branch: bool = False         # bills due are of the chosen branch; credit and balance are always of the whole shop
    customers: int
    customers_owing: int
    receivable: Decimal
    credit: Decimal
    bills: int
    overdue: Decimal
    overdue_bills: int
    ageing: list[AgeingBucket]
    mismatches: int
    total: int
    rows: list[CustomerOutstandingRow]


class OutstandingBill(BaseModel):
    sale_id: int
    bill_no: str
    bill_date: dt.date
    due_date: dt.date | None
    customer_id: int | None
    customer: str
    mobile: str
    net_payable: Decimal
    paid: Decimal
    order_advance: Decimal = Decimal("0")
    credit_used: Decimal
    due: Decimal
    bucket: str
    days_overdue: int
    age_days: int                    # from the bill date


class OutstandingBills(BaseModel):
    total: int
    items: list[OutstandingBill]


class ShopHeader(BaseModel):
    """The shop's name, address and GSTIN for printed reports (from Bill Print Configuration)."""
    name: str
    address: str
    gstin: str
    has_logo: bool = False        # the invoice logo is uploaded and shown (GET /reports/shop-header/logo)
    scope: str = ""               # with several branches: whose figures a report shows ("Gachibowli", "All branches")


class CreditMovement(BaseModel):
    """One open movement of a customer's credit (owner 2026-12-20): where it came from or where it was used."""
    entry_id: int
    date: dt.date
    customer_id: int
    customer: str
    mobile: str
    sale_id: int | None              # None: a bill of a branch that is not the person's
    order_id: int | None = None
    branch: str = ""                 # with several branches
    bill_no: str
    source: str                      # "Exchange credit", "Kept as credit (bill cancelled)", "Customer Balance used"…
    credit: Decimal                  # added to the credit
    used: Decimal                    # taken from it


class CreditMovements(BaseModel):
    total: int
    credit: Decimal                  # Σ credit of every matching movement (all pages)
    used: Decimal
    items: list[CreditMovement]


class DealerOutstandingItem(BaseModel):
    target: str                      # opening | purchase | sale | purchase_return
    branch: str = ""                 # with several branches
    can_open: bool = True            # its document is of a branch of the person
    ref: str
    date: dt.date | None
    due_date: dt.date | None
    purchase_id: int | None
    sale_id: int | None
    purchase_return_id: int | None
    original_value: Decimal
    original_metal: Decimal
    settled_value: Decimal
    settled_metal: Decimal
    returned_value: Decimal
    returned_metal: Decimal
    remaining_value: Decimal         # + Cr (shop owes) / - Dr (dealer owes)
    remaining_metal: Decimal
    bucket: str
    days_overdue: int


class DealerOutstandingRow(BaseModel):
    dealer_id: int
    dealer: str
    code: str
    contact: str
    opening_value: Decimal
    opening_metal: Decimal
    balance_value: Decimal           # current: opening + every ledger entry
    balance_metal: Decimal
    opening_remaining_value: Decimal
    opening_remaining_metal: Decimal
    purchases_value: Decimal         # open on credit purchases
    purchases_metal: Decimal
    sales_receivable: Decimal        # open on dealer sale bills (Dr)
    returns_value: Decimal           # open on Purchase Returns (Dr)
    bill_credit_value: Decimal = Decimal("0")   # credit kept from dealer sale bills (Cr), owner 2026-12-19
    returns_metal: Decimal
    last_transaction_date: dt.date | None
    oldest_document_date: dt.date | None
    overdue_value: Decimal
    overdue_metal: Decimal
    unexplained_value: Decimal       # balance - Σ open items (0 when they reconcile)
    unexplained_metal: Decimal
    items: list[DealerOutstandingItem]


class DealerOutstandingReport(BaseModel):
    as_of: dt.date
    dealers: int
    money_payable: Decimal
    money_receivable: Decimal
    metal_payable: Decimal
    metal_receivable: Decimal
    net_money: Decimal               # optional net, labelled as such (never the only figure)
    net_metal: Decimal
    rows: list[DealerOutstandingRow]


# ----------------------------------------------------------------- Stock (Phase 2)
class StockSummaryOut(BaseModel):
    pieces: int
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    known_value: Decimal | None          # Σ recorded Purchase Value (sale:view_cost only)
    known_value_pieces: int
    unknown_cost_pieces: int             # no Purchase Value (blank or 0): never valued at 0
    metal_value: Decimal | None          # indicative, at today's rates (None: no rate today)
    valued_pieces: int
    unrated_pieces: int
    no_purity_pieces: int
    rate_date: dt.date
    expected_markup: Decimal | None      # sale:view_cost only


class StockGroupRow(BaseModel):
    key: str
    label: str
    product_type: str = ""          # Purity rows only: a purity belongs to one product type (owner 2026-12-20)
    pieces: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    known_value: Decimal | None
    unknown_cost_pieces: int


class StockAgeRow(BaseModel):
    category: str = ""
    bucket: str
    pieces: int
    gross_wt: Decimal
    pure_wt: Decimal
    known_value: Decimal | None
    pct: Decimal                         # % of the pieces (of the category, for category rows)


class StockPiece(BaseModel):
    id: int
    tag_number: str
    name: str
    source: str
    source_label: str
    purchase_id: int | None
    receipt_no: str
    batch_id: int | None
    batch_no: str
    order_id: int | None = None          # the Product Order it was acquired for
    dealer: str
    inward_date: dt.date | None
    returned_to_stock: dt.date | None    # reacquired own product: the take-back bill date
    product_type: str
    category: str
    subcategory: str
    section: str
    purity: str
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    purchase_mc: Decimal | None
    mc_type: str
    sale_mc: Decimal
    sale_mc_type: str
    purchase_value: Decimal | None
    cost_known: bool
    sale_value: Decimal | None
    status: str
    age_days: int | None
    age_bucket: str


class StockComponent(BaseModel):
    key: str
    label: str
    count: int | None
    gross_wt: Decimal | None
    pure_wt: Decimal | None
    note: str


class StockReport(BaseModel):
    as_of: dt.date                       # current stock (no historical reconstruction)
    can_view_cost: bool
    summary: StockSummaryOut
    groups: dict[str, list[StockGroupRow]]
    ageing: list[StockAgeRow]
    ageing_by_category: list[StockAgeRow]
    components: list[StockComponent]
    rows: list[StockPiece]               # one page
    total: int


# ----------------------------------------------------------------- Detail rows (Phase 2)
class SaleBillTotals(BaseModel):
    bills: int
    items: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    subtotal: Decimal
    discount: Decimal
    taxable: Decimal
    gst: Decimal
    bill_total: Decimal
    exchange_applied: Decimal
    net_payable: Decimal
    paid: Decimal
    order_advance: Decimal = Decimal("0")    # Product Order advances applied (received earlier)
    repair_charge: Decimal = Decimal("0")    # Repair bills' Amount Charged (in taxable; owner 2026-12-22)
    credit_used: Decimal
    due: Decimal
    purchase_value: Decimal | None       # sale:view_cost only
    gst_cost: Decimal | None
    markup: Decimal | None


class SaleBillRow(BaseModel):
    id: int
    bill_no: str
    bill_date: dt.date
    party_type: str
    customer_id: int | None
    dealer_id: int | None
    party_name: str
    employee: str
    billed_by: str
    items: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    subtotal: Decimal
    discount: Decimal
    taxable: Decimal
    gst: Decimal
    bill_total: Decimal
    exchange_applied: Decimal
    net_payable: Decimal
    paid: Decimal
    order_advance: Decimal = Decimal("0")
    repair_charge: Decimal | None = None     # set on a Repair order bill only
    credit_used: Decimal
    due: Decimal
    delivery_status: str
    payment_status: str
    status: str
    purchase_value: Decimal | None
    gst_cost: Decimal | None
    markup: Decimal | None


class SaleBillRows(BaseModel):
    total: int
    totals: SaleBillTotals
    items: list[SaleBillRow]


class PurchaseRow(BaseModel):
    id: int
    receipt_no: str
    date: dt.date | None
    dealer_id: int | None
    dealer: str
    invoice_no: str
    business_model: str
    product_type: str
    pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    rate_from: Decimal | None            # lowest / highest line Silver Rate per gram
    rate_to: Decimal | None
    mc: Decimal
    purchase_value: Decimal | None       # None: historical purchase (earlier calculation)
    gst: Decimal
    net_payable: Decimal
    paid_at_purchase: Decimal
    outstanding_value: Decimal | None    # credit purchases: still open (+ Cr), None otherwise
    outstanding_metal: Decimal | None
    status: str
    historical: bool
    settle_pure_wt: Decimal
    credit_date: dt.date | None


class PurchaseRows(BaseModel):
    total: int
    count: int
    pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    purchase_value: Decimal
    mc: Decimal
    gst: Decimal
    net_payable: Decimal
    paid_at_purchase: Decimal
    cash_and_carry: Decimal
    credit: Decimal
    cash_and_carry_count: int
    historical: int
    items: list[PurchaseRow]


class ReturnRow(BaseModel):
    id: int
    return_no: str
    date: dt.date
    dealer_id: int
    dealer: str
    purchases: str                       # original Purchase IDs
    products: str                        # Tag Numbers ("untagged" for an untagged return line)
    pcs: int
    gross_wt: Decimal
    pure_wt: Decimal                     # actual returned Pure Wt
    purchase_value: Decimal
    method: str
    metal_basis: str
    metal_adjustment: Decimal            # commercial metal settlement (Gross basis: the gross weight)
    value_adjustment: Decimal
    status: str


class ReturnRows(BaseModel):
    total: int
    count: int
    pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    purchase_value: Decimal
    metal_adjustment: Decimal
    value_adjustment: Decimal
    items: list[ReturnRow]


# ----------------------------------------------------------------- Old Silver Register (Phase 2)
class ExchangeRegisterRow(BaseModel):
    id: int
    sale_id: int
    bill_no: str
    bill_date: dt.date
    customer: str
    own_product: bool
    tag_number: str
    category: str
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    purity_pct: Decimal
    pure_wt: Decimal
    value: Decimal | None                # exchange value (sale:view_cost... see service)
    status: str
    reference: str                       # the melting / receipt it is in
    reference_kind: str


class BatchRow(BaseModel):
    id: int
    batch_no: str
    kind: str
    date: dt.date
    status: str
    bills: str
    items: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    value: Decimal | None
    tagged_pieces: int
    tagged_wt: Decimal
    pending_wt: Decimal
    allocated_cost: Decimal | None
    remaining_cost: Decimal | None
    melting_pct: Decimal | None
    recovered_pure_wt: Decimal | None
    loss_wt: Decimal | None
    processed_by: str


class OldSilverSummary(BaseModel):
    items: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    value: Decimal | None
    own_items: int
    own_gross_wt: Decimal
    other_items: int
    other_gross_wt: Decimal
    awaiting_items: int
    awaiting_gross_wt: Decimal
    pending_items: int
    pending_gross_wt: Decimal
    processed_items: int
    processed_gross_wt: Decimal
    receipts: int                        # by processing date
    receipt_gross_wt: Decimal
    meltings_completed: int
    melting_input_wt: Decimal
    recovered_pure_wt: Decimal
    melting_loss_wt: Decimal


class OldSilverRegister(BaseModel):
    period: Period
    summary: OldSilverSummary
    items: list[ExchangeRegisterRow]     # one page
    total: int
    receipts: list[BatchRow]
    meltings: list[BatchRow]


# ----------------------------------------------------------------- Shop Metal Stock (Phase 2)
class MetalMovementRow(BaseModel):
    id: int
    date: dt.date
    source: str
    movement: str
    reference: str
    gross_wt: Decimal | None
    purity_pct: Decimal | None
    pure_in: Decimal
    pure_out: Decimal
    running: Decimal
    user: str
    remarks: str
    is_reversal: bool


class MetalReport(BaseModel):
    period: Period
    brought_forward: Decimal
    metal_in: Decimal                    # melting recovered, dealer metal received
    metal_out: Decimal                   # dealer metal paid
    adjustments: Decimal                 # opening stock and adjustments (signed)
    transfers: Decimal                   # from (+) and to (-) other branches
    closing: Decimal
    current: Decimal                     # available now
    movements: int
    items: list[MetalMovementRow]
    total: int


# ----------------------------------------------------------------- Employee Sales (Phase 2)
class EmployeeSalesRow(BaseModel):
    employee_id: int | None
    employee: str
    branch: str = ""                 # only in ``by_branch``
    bills: int
    items: int
    gross_sales: Decimal
    discount: Decimal
    net_sales: Decimal
    bill_total: Decimal
    average_bill: Decimal
    gross_wt: Decimal
    pure_wt: Decimal
    removed_items: int
    known_cost_bills: int | None
    gross_profit: Decimal | None         # sale:view_cost, known-cost bills only


class EmployeeSalesReport(BaseModel):
    period: Period
    rows: list[EmployeeSalesRow]
    totals: EmployeeSalesRow
    can_view_cost: bool
    incomplete_bills: int
    by_branch: list[EmployeeSalesRow] = []       # when several branches are shown together


PurchaseReport.model_rebuild()
ProfitLoss.model_rebuild()
