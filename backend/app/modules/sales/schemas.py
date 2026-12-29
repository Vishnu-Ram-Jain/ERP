"""Sales request and response shapes (Stage 3).

Cost fields (Purchase Value, markup) are present in the internal bill and list responses
but are None unless the user holds ``sale:view_cost`` (``cost_visible`` says which). The
customer invoice (``InvoiceOut``) has no cost field at all.
"""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common import gstin as gstin_rules
from app.common.gst_states import STATES
from app.common.money import Money

MAX_LINES = 200
MAX_EXCHANGE = 50
REASON_MIN = 5
REASON_MAX = 255


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SaleLineIn(_In):
    product_id: int = Field(ge=1)
    delivered: bool = True
    # Line discount mode only: "pct" or "amount" and a value >= 0 (0 allowed).
    discount_type: Literal["pct", "amount"] | None = None
    discount_value: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    # Product Order delivery only: the piece's final price, GST included.
    order_price: Money | None = Field(default=None, ge=0)
    # Owner 2026-12-24: this sale's Sale MC (in the line's MC type) or Sale Value, edited; never both. Not on a Product
    # Order or Repair bill. The asset keeps its own figures (pricing.reprice).
    sale_mc: Money | None = None
    sale_value: Money | None = None


class ExchangeIn(_In):
    # ERP-DEV-075: one of the shop's own pieces, found by its Tag Number. Its Original Net Sale
    # Value and Net Wt come from its latest sale; only the purity is entered; no weights,
    # category or rate are sent.
    own_product: bool = False
    tag_number: str | None = Field(default=None, max_length=60)
    category_id: int | None = Field(default=None, ge=1)
    subcategory_id: int | None = Field(default=None, ge=1)
    gross_wt: Decimal | None = Field(default=None, max_digits=12, decimal_places=3)
    less_wt: Decimal = Field(default=Decimal("0"), max_digits=12, decimal_places=3)
    purity_pct: Decimal = Field(max_digits=6, decimal_places=3)
    # Default: round2(Silver Rate x purity / 100); editable.
    rate_per_g: Money | None = None


class PaymentIn(_In):
    mode: str = Field(min_length=1, max_length=30)
    amount: Money
    reference: str = Field(default="", max_length=60)


class SchemePayIn(_In):
    """Savings Scheme (Batch C): pay part of this bill from a closed chit's disbursement (mode "Chit", non-cash).
    The waiver of the two NO_ types is worked out by the server; ``cover_lines`` (line indexes) limits it to the
    lines the cashier keeps ticked (None: every calculated line). ``amount``: what the disbursement pays after GST
    (None: as much as it can). ``expected_*``: the figures the cashier saw; the bill is refused if they changed."""
    disbursement_id: int = Field(ge=1)
    amount: Money | None = Field(default=None, gt=0)
    cover_lines: list[int] | None = Field(default=None, max_length=MAX_LINES)
    expected_amount: Money | None = None
    expected_waiver: Money | None = None


class SaleCreate(_In):
    bill_date: dt.date | None = None
    party_type: Literal["customer", "dealer"]
    customer_id: int | None = Field(default=None, ge=1)
    dealer_id: int | None = Field(default=None, ge=1)
    b2b: bool = False
    buyer_gstin: str = ""
    supply: Literal["intra", "inter"] = "intra"
    silver_rate: Money | None = None
    # ERP-DEV-067: the employee who made the sale (required on a new bill).
    employee_id: int | None = Field(default=None, ge=1)
    discount_mode: Literal["none", "line", "percent", "final"] = "none"
    discount_pct: Decimal | None = Field(default=None, max_digits=7, decimal_places=3)
    final_amount: Money | None = None
    # At least one line, except on a Repair bill, which has none (checked by the server).
    lines: list[SaleLineIn] = Field(default_factory=list, max_length=MAX_LINES)
    exchange: list[ExchangeIn] = Field(default_factory=list, max_length=MAX_EXCHANGE)
    payments: list[PaymentIn] = Field(default_factory=list, max_length=10)
    remark: str = Field(default="", max_length=500)
    # Owner 2026-12-12. Required when an amount is left due; on or after the bill date.
    due_date: dt.date | None = None
    # An exchange worth more than the bill: kept as the party's credit, or paid out now in
    # cash (Cash, UPI or Bank Transfer: ``excess_payout_mode``).
    excess_settlement: Literal["credit", "cash"] = "credit"
    excess_payout_mode: str = Field(default="", max_length=30)
    # Product Order delivery (2026-12-21). The advance applied is read by the server, never sent;
    # what the bill does not need is refunded (rows by mode, exactly) or kept as Customer Credit.
    order_id: int | None = Field(default=None, ge=1)
    # A Repair order's bill (owner 2026-12-22): the Amount Charged for the repair, before GST (18 %).
    repair_charge: Money | None = None
    advance_excess: Literal["refund", "credit"] | None = None
    advance_refunds: list[PaymentIn] = Field(default_factory=list, max_length=10)
    scheme: SchemePayIn | None = None
    # GST Phase 1B: how the goods leave, for the place of supply; used only once the GST register has started.
    delivery_mode: Literal["collected", "delivered", "courier"] | None = None
    delivery_address: str = Field(default="", max_length=500)
    delivery_state_code: str | None = None
    # Required when the tax type differs from the place-of-supply rule; listed for the accountant.
    supply_reason: str = Field(default="", max_length=500)

    @field_validator("delivery_state_code")
    @classmethod
    def _state(cls, v: str | None) -> str | None:
        if v and v not in STATES:
            raise ValueError("Choose a State from the list")
        return v or None

    @field_validator("buyer_gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        return gstin_rules.check(v)


class MissedSale(SaleCreate):
    """A sale of an earlier month that was never entered (GST Phase 1B): dated today, with its real date."""
    supply_date: dt.date
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class SaleCancel(_In):
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)
    # What happens to the money paid (actual modes): refunded (rows by mode, adding up to
    # it exactly) or kept as credit. Required only when money was paid.
    settlement: Literal["refund", "credit"] | None = None
    refunds: list[PaymentIn] = Field(default_factory=list, max_length=10)
    items_returned: bool = False        # every delivered item is physically back in the shop
    old_silver_returned: bool = False   # the old silver taken in is returned to the party
    payout_returned: bool = False       # the exchange excess paid out has been paid back


class EditAddLine(_In):
    """ERP-DEV-070: an in-stock piece added to a saved bill."""
    product_id: int = Field(ge=1)
    delivered: bool = True
    # Line-discount bills only (each line has its discount; 0 allowed).
    discount_type: Literal["pct", "amount"] | None = None
    discount_value: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    # Owner 2026-12-24: as on a new bill (``SaleLineIn``).
    sale_mc: Money | None = None
    sale_value: Money | None = None


class EditRepriceLine(_In):
    """Owner 2026-12-24 (D4): a line already on the bill with its Sale MC or Sale Value edited (one of the two). Its
    metal value and Silver Rate stay as saved."""
    product_id: int = Field(ge=1)
    sale_mc: Money | None = None
    sale_value: Money | None = None


class SaleEditDraft(_In):
    """What a bill edit changes (owner 2026-12-12); also the body of the edit preview."""
    # Pieces to take off the bill (they go back to stock). The bill keeps at least one item.
    remove_product_ids: list[int] = Field(default_factory=list, max_length=MAX_LINES)
    # ERP-DEV-070: pieces added (in stock), priced at today's Silver Rate (``silver_rate``, or
    # today's 99.9 rate when not sent); the lines already on the bill keep their prices.
    add_lines: list[EditAddLine] = Field(default_factory=list, max_length=MAX_LINES)
    reprice: list[EditRepriceLine] = Field(default_factory=list, max_length=MAX_LINES)
    silver_rate: Money | None = None
    # ERP-DEV-067: a new employee for the bill (None keeps the saved one).
    employee_id: int | None = Field(default=None, ge=1)
    # The bill discount, re-set: a line-discount bill stays line (each line keeps its discount);
    # otherwise none / percent / final. A Final Amount is entered again for what remains.
    discount_mode: Literal["none", "line", "percent", "final"]
    discount_pct: Decimal | None = Field(default=None, max_digits=7, decimal_places=3)
    final_amount: Money | None = None


class SaleEdit(SaleEditDraft):
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)
    due_date: dt.date | None = None
    remark: str = Field(default="", max_length=500)
    items_returned: bool = False        # every delivered item removed is physically back in the shop
    # Money paid above the new Net Payable: refunded (rows by mode, adding up to it exactly)
    # or kept as credit. Required only when there is such money.
    settlement: Literal["refund", "credit"] | None = None
    refunds: list[PaymentIn] = Field(default_factory=list, max_length=10)
    # A NEW exchange excess (the bill had none): kept as credit or paid out now.
    excess_settlement: Literal["credit", "cash"] | None = None
    excess_payout_mode: str = Field(default="", max_length=30)


# ------------------------------------------------------------------ responses
class SellablePiece(BaseModel):
    product_id: int
    tag_number: str
    item_name: str
    category_name: str
    subcategory_name: str
    hsn_code: str
    transaction_type: str | None
    purity: Decimal | None
    purity_label: str
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    wastage: Decimal
    wastage_type: str
    # ERP-DEV-068: the purchase wastage, whose % adds purity points at sale.
    purchase_wastage: Decimal = Decimal("0")
    purchase_wastage_type: str = "%"
    sale_mc: Decimal
    mc_type: str
    sale_price: Decimal | None
    pricing: str
    purchase_value: Decimal | None = None
    gst_cost: Decimal | None = None
    cost_visible: bool = False


class SaleLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    line_no: int
    product_id: int
    is_active: bool
    tag_number: str
    item_name: str
    transaction_type: str | None
    category_name: str
    subcategory_name: str
    hsn_code: str
    purity: Decimal | None
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    wastage: Decimal
    wastage_type: str
    wastage_wt: Decimal
    sale_mc: Decimal
    mc_type: str
    pricing: str
    sale_price: Decimal | None
    line_rate: Decimal | None
    silver_rate: Decimal | None = None
    pricing_purity: Decimal | None = None
    metal_value: Decimal
    mc_value: Decimal
    sale_value: Decimal
    discount_type: str | None
    discount_input: Decimal | None
    discount_amount: Decimal
    line_value: Decimal
    purchase_value: Decimal | None = None
    gst_cost: Decimal | None = None
    markup: Decimal | None = None
    markup_pct: Decimal | None = None
    delivered: bool
    delivered_at: dt.datetime | None
    order_price: Decimal | None = None       # Product Order bills: final price including GST


class ExchangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    line_no: int
    category_id: int | None
    category_name: str
    subcategory_id: int | None
    subcategory_name: str
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    purity_pct: Decimal
    rate_per_g: Decimal
    pure_wt: Decimal
    value: Decimal
    status: str
    own_product: bool = False
    product_id: int | None = None
    tag_number: str = ""
    source_sale_item_id: int | None = None
    source_value: Decimal | None = None


class PaymentOut(BaseModel):
    id: int
    event_no: int
    event_kind: str
    date: dt.date
    kind: str
    mode: str
    amount: Decimal
    reference: str
    branch_name: str = ""          # where the money was taken or given; with several branches


class EventOut(BaseModel):
    event_no: int
    kind: str
    date: dt.date
    reason: str
    details: dict | None
    actor_name: str
    created_at: dt.datetime


class DealerSettlementOut(BaseModel):
    """One active Dealer Transaction allocation settling this dealer bill (Stage 5)."""
    transaction_id: int
    txn_no: str
    txn_date: dt.date
    version: int
    value_by_money: Decimal       # settled with money received
    value_by_metal: Decimal       # settled with metal received (at the conversion rate)
    value_by_gst: Decimal = Decimal("0")   # settled with the GST of that metal
    conversion_rate: Decimal | None = None


class SaleDetail(BaseModel):
    id: int
    branch_id: int
    branch_name: str = ""          # with several branches
    bill_no: str
    bill_date: dt.date
    party_type: str
    customer_id: int | None
    dealer_id: int | None
    party_code: str
    party_name: str
    party_mobile: str
    party_address: str
    party_state: str
    b2b: bool
    buyer_gstin: str
    supply: str
    delivery_mode: str = ""
    delivery_address: str = ""
    delivery_state_code: str | None = None
    supply_reason: str = ""
    silver_rate: Decimal | None
    taxes: list | None
    cgst_rate: Decimal
    sgst_rate: Decimal
    igst_rate: Decimal
    subtotal: Decimal
    discount_mode: str
    discount_pct: Decimal | None
    final_amount: Decimal | None
    line_discount: Decimal
    bill_discount: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    bill_total: Decimal
    exchange_value: Decimal
    net_payable: Decimal
    exchange_excess: Decimal
    amount_paid: Decimal
    credit_used: Decimal
    amount_due: Decimal
    dealer_settled: Decimal = Decimal("0")   # Stage 5: settled through Dealer Transactions (dealer bills)
    payment_status: str
    delivery_status: str
    status: str
    remark: str
    cancel_reason: str
    cancelled_at: dt.datetime | None
    cancelled_by_name: str
    cancel_settlement: str
    due_date: dt.date | None = None
    excess_settlement: str = ""
    excess_payout_mode: str = ""
    created_by_name: str
    created_at: dt.datetime
    employee_id: int | None = None
    employee_name: str = ""
    order_id: int | None = None              # the Product Order this bill delivers
    order_no: str = ""
    order_advance: Decimal = Decimal("0")    # its advance applied to this bill (not a payment here)
    scheme_paid: Decimal = Decimal("0")      # paid from a savings scheme disbursement (mode "Chit", not money)
    scheme: "SchemeOnBill | None" = None
    repair_charge: Decimal | None = None     # a Repair order's bill: the Amount Charged (no lines)
    repair_summary: str = ""                 # what was repaired (the order's items)
    purchase_value: Decimal | None = None
    gst_cost: Decimal | None = None
    markup: Decimal | None = None
    cost_visible: bool = False
    items: list[SaleLineOut]
    exchange: list[ExchangeOut]
    dealer_settlements: list[DealerSettlementOut] = []
    payments: list[PaymentOut]
    events: list[EventOut]


class SchemeOnBill(BaseModel):
    """The savings scheme use of a bill (Batch C), as stored: never recalculated."""
    disbursement_id: int
    disb_no: str
    chit_id: int
    chit_no: str
    adjustment_type: str
    amount: Decimal
    waiver: Decimal
    covered_grams: Decimal
    grams: Decimal | None        # grams used (Weight basis)
    rate: Decimal | None
    rounding: Decimal
    reversed: bool


class SaleListRow(BaseModel):
    id: int
    bill_no: str
    bill_date: dt.date
    party_type: str
    customer_id: int | None
    dealer_id: int | None
    party_name: str
    party_mobile: str
    b2b: bool
    supply: str
    items: int
    bill_total: Decimal
    exchange_value: Decimal
    net_payable: Decimal
    amount_paid: Decimal
    credit_used: Decimal
    amount_due: Decimal
    dealer_settled: Decimal = Decimal("0")
    due_date: dt.date | None = None
    payment_status: str
    delivery_status: str
    status: str
    created_by_name: str
    created_at: dt.datetime
    employee_name: str = ""
    order_id: int | None = None
    order_no: str = ""
    order_advance: Decimal = Decimal("0")
    repair_charge: Decimal | None = None
    purchase_value: Decimal | None = None
    gst_cost: Decimal | None = None
    markup: Decimal | None = None


class SaleSummary(BaseModel):
    """Totals over every matching ACTIVE bill (cancelled bills are left out)."""
    count: int
    bill_total: Decimal
    exchange_value: Decimal
    net_payable: Decimal
    amount_paid: Decimal
    amount_due: Decimal
    markup: Decimal | None = None
    credit_used: Decimal = Decimal("0")     # Customer Balance used (not money)
    order_advance: Decimal = Decimal("0")   # Product Order advances applied (received earlier)
    overdue_count: int = 0                  # bills with an amount due past their Due Date
    overdue_amount: Decimal = Decimal("0")


class PagedSales(BaseModel):
    items: list[SaleListRow]
    total: int
    page: int
    page_size: int
    summary: SaleSummary
    cost_visible: bool = False


class CancelPiece(BaseModel):
    product_id: int
    tag_number: str
    item_name: str
    delivered: bool
    delivered_at: dt.datetime | None


class ModeAmount(BaseModel):
    mode: str
    amount: Decimal


class CancelPreview(BaseModel):
    sale_id: int
    bill_no: str
    party_type: str
    party_name: str
    can_cancel: bool
    blocked: list[str]
    pieces: list[CancelPiece]
    any_delivered: bool
    money_paid: Decimal                         # includes a Product Order's advance applied
    order_no: str = ""
    order_advance: Decimal = Decimal("0")
    scheme_returned: Decimal = Decimal("0")     # savings scheme value that goes back to its disbursement(s)
    paid_by_mode: list[ModeAmount]
    credit_used: Decimal
    exchange_excess: Decimal
    excess_paid_out: Decimal = Decimal("0")     # cash given for the excess: to be paid back
    excess_payout_mode: str = ""
    exchange: list[ExchangeOut]
    needs_settlement: bool
    refund_modes: list[str]
    cost_review: list[str] = Field(default_factory=list)
    # GST Phase 1B: the tax documents saving will issue, and warnings that never stop it.
    documents: list["PlannedDocumentOut"] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class PlannedDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: str
    text: str
    number: str
    taxable: Decimal
    tax: Decimal
    total: Decimal


class SupplyTaxes(BaseModel):
    """The Tax Master rows one supply would use; ``error`` when the master is not set up."""
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    igst: Decimal = Decimal("0")
    labels: list[str] = Field(default_factory=list)
    error: str = ""


class SaleContext(BaseModel):
    """What the Add Sale form needs before saving: the bill date's 99.9 rate (the Silver
    Rate default) and the GST rates of each supply. The server reads them again on save."""
    bill_date: dt.date
    silver_rate: Decimal | None
    intra: SupplyTaxes
    inter: SupplyTaxes
    # A Repair order's bill (owner 2026-12-22): the Tax Master's "Repair" / "Repair_Others" rows.
    repair_intra: SupplyTaxes | None = None
    repair_inter: SupplyTaxes | None = None
    # ERP-DEV-067: active employees to choose who made the sale.
    employees: list["EmployeeOption"] = Field(default_factory=list)


class EmployeeOption(BaseModel):
    id: int
    code: str
    name: str


class OwnProductOut(BaseModel):
    """ERP-DEV-075: a shop piece that can be taken back in exchange, valued from its sale."""
    product_id: int
    tag_number: str
    item_name: str
    category_id: int | None
    category_name: str
    subcategory_id: int | None
    subcategory_name: str
    gross_wt: Decimal
    net_wt: Decimal
    source_value: Decimal          # Original Net Sale Value (after discount, without GST)
    rate_per_g: Decimal            # source_value / Net Wt (information)
    source_bill_no: str
    source_bill_date: dt.date
    source_sale_item_id: int


SaleContext.model_rebuild()


class BalanceOut(BaseModel):
    customer_id: int
    balance: Decimal
    available_credit: Decimal


class OpenBill(BaseModel):
    """A customer's bill with an amount outstanding, of any branch: what a branch needs to collect it (ERP-DEV-099)."""
    sale_id: int
    bill_no: str
    bill_date: dt.date
    branch_name: str               # "" with one branch
    amount_due: Decimal
    can_open: bool                 # the person has the bill's branch


class BalanceEntry(BaseModel):
    id: int
    date: dt.date
    source_ref: str
    sale_id: int | None
    order_id: int | None = None
    operation: str
    operation_label: str
    amount: Decimal
    running_balance: Decimal
    narration: str
    actor_name: str
    created_at: dt.datetime
    branch_name: str = ""          # with several branches


class BalanceHistory(BaseModel):
    customer_id: int
    balance: Decimal
    entries: list[BalanceEntry]


# ------------------------------------------------------------------ invoice (customer-safe)
class InvoiceParty(BaseModel):
    name: str
    code: str
    mobile: str
    address: str
    state: str
    gstin: str


class InvoiceSeller(BaseModel):
    name: str
    address: str
    gstin: str
    # Only on a bill saved after the shop's GST registration was entered (GST Phase 1A): its own copy.
    trade_name: str = ""
    registered_address: str = ""
    issued_from: str = ""              # the address of the branch, printed in place of the registered one; "" on earlier bills
    state_code: str = ""


class InvoiceLine(BaseModel):
    serial: int
    tag: str
    category: str
    description: str
    hsn: str
    purity: Decimal | None
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    rate: Decimal | None
    silver_rate: Decimal | None = None     # the Silver Rate the line was priced at (ERP-DEV-070)
    wastage: Decimal
    wastage_type: str
    wastage_wt: Decimal
    sale_mc: Decimal
    mc_type: str
    mc_value: Decimal
    pricing: str
    sale_value: Decimal
    discount: Decimal
    amount: Decimal
    delivered: bool
    order_price: Decimal | None = None


class InvoiceExchange(BaseModel):
    serial: int
    description: str
    own_product: bool = False
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    purity_pct: Decimal
    rate_per_g: Decimal
    value: Decimal


class InvoicePayment(BaseModel):
    date: dt.date
    kind: str
    mode: str
    amount: Decimal
    reference: str


class InvoiceOut(BaseModel):
    """Everything the printed bill may show. No internal cost field exists here."""
    bill_no: str
    bill_date: dt.date
    # Invoice formats (owner 2026-12-24): when the bill was saved, in the shop's time zone ("1:27 PM").
    bill_time: str = ""
    status: str
    cancelled_at: dt.datetime | None
    # Owner 2026-12-12: the date of the latest bill edit ("Revised on <date>"); null = never edited.
    revised_on: dt.date | None = None
    party_type: str
    b2b: bool
    supply: str
    seller: InvoiceSeller
    buyer: InvoiceParty
    employee_name: str = ""
    silver_rate: Decimal | None
    cgst_rate: Decimal
    sgst_rate: Decimal
    igst_rate: Decimal
    lines: list[InvoiceLine]
    exchange: list[InvoiceExchange]
    payments: list[InvoicePayment]
    subtotal: Decimal
    line_discount: Decimal
    bill_discount: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    bill_total: Decimal
    exchange_value: Decimal
    net_payable: Decimal
    exchange_excess: Decimal
    amount_paid: Decimal
    credit_used: Decimal
    amount_due: Decimal
    due_date: dt.date | None = None
    excess_settlement: str = ""
    excess_payout_mode: str = ""
    payment_status: str
    delivery_status: str
    order_no: str = ""
    order_advance: Decimal = Decimal("0")
    scheme_paid: Decimal = Decimal("0")     # paid from a savings scheme disbursement (mode "Chit")
    scheme_ref: str = ""                      # its Dis. ID and Chit ID, e.g. "M2627DISB0001 / MS30001"
    # A Repair order's bill: one service line, "Repair charges" (what was repaired), taxable value
    # = repair_charge. A SAC code can be added here later.
    repair_charge: Decimal | None = None
    repair_summary: str = ""
    repair_code: str = ""                    # the service code (SAC) printed on the repair line
    # GST Phase 1B, on the saved copy of a tax invoice. ``bill_no`` is then the invoice's own number.
    revision_no: int = 0                      # 0 = not a saved copy (before the GST register, or the Bill Statement)
    place_of_supply: str = ""                 # e.g. "36-Telangana"
    delivery_address: str = ""
    supply_date: dt.date | None = None        # a missed sale billed later
    round_off: Decimal = Decimal("0")
    added_to: str = ""                        # "Added to bill S2627-00040": payments are on that bill
    replaces: str = ""                        # the invoice this one replaces after a correction
    statement: bool = False                   # the Bill Statement: the bill as it is today, not a tax invoice


class EditPreview(BaseModel):
    """The bill as an edit would leave it (owner 2026-12-12). Nothing is saved."""
    sale_id: int
    bill_no: str
    can_edit: bool
    blocked: list[str]
    error: str = ""                     # the draft cannot be priced (e.g. the Final Amount)
    pieces: list[CancelPiece]           # the active items (to choose from)
    removed: list[str] = Field(default_factory=list)   # tags taken off
    removed_delivered: bool = False
    discount_mode: str
    subtotal: Decimal
    line_discount: Decimal
    bill_discount: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    bill_total: Decimal
    exchange_value: Decimal
    net_payable: Decimal
    exchange_excess: Decimal
    max_final_amount: Decimal
    old_bill_total: Decimal
    old_net_payable: Decimal
    old_amount_due: Decimal
    amount_paid: Decimal                # money still on the bill after the edit
    credit_used: Decimal                # Customer Balance still used
    amount_due: Decimal
    money_excess: Decimal               # money to refund or keep as credit
    credit_returned: Decimal            # Customer Balance given back (automatic)
    paid_by_mode: list[ModeAmount]
    refund_modes: list[str]
    excess_settlement: str = ""         # fixed when the bill already had an excess
    excess_payout_mode: str = ""
    extra_payout: Decimal = Decimal("0")   # more exchange excess to pay out (cash bills)
    payout_modes: list[str] = Field(default_factory=list)
    # ERP-DEV-070: the pieces added and the Silver Rate they are priced at.
    added: list["AddedLineOut"] = Field(default_factory=list)
    silver_rate: Decimal | None = None
    order_id: int | None = None         # a Product Order bill: prices kept, no additions or discounts
    # Savings scheme reapplied by the edit (owner 2026-12-23); empty when the bill has no scheme use or only its
    # details change. Not money: what is no longer used goes back to the disbursement.
    scheme_disb_no: str = ""
    scheme_before: Decimal | None = None
    scheme_paid: Decimal | None = None
    scheme_returned: Decimal | None = None
    scheme_waiver_before: Decimal | None = None
    scheme_waiver: Decimal | None = None
    scheme_rate: Decimal | None = None
    scheme_grams_before: Decimal | None = None
    scheme_grams: Decimal | None = None
    order_advance: Decimal = Decimal("0")   # its advance still applied after the edit
    # ERP-DEV-074: each remaining or added line after the edit (discount share, line value).
    lines: list["EditLineOut"] = Field(default_factory=list)
    documents: list["PlannedDocumentOut"] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AddedLineOut(BaseModel):
    product_id: int
    tag_number: str
    item_name: str
    pricing: str
    line_rate: Decimal | None
    sale_value: Decimal


class EditLineOut(BaseModel):
    product_id: int
    tag_number: str
    sale_value: Decimal
    discount_amount: Decimal
    line_value: Decimal
    added: bool = False
    # Owner 2026-12-24: the line's making charge and Sale MC after the edit (re-priced or as saved).
    pricing: str = ""
    mc_value: Decimal = Decimal("0")
    sale_mc: Decimal | None = None
    repriced: bool = False


EditPreview.model_rebuild()
CancelPreview.model_rebuild()


# ------------------------------------------------------------------ Stage 4: delivery, collection, Sold Items
class DeliverIn(_In):
    """Mark sold items delivered (ERP-DEV-040). ``sale_item_ids``: active, undelivered lines of
    active bills; they may belong to several bills (one delivery event per bill)."""
    sale_item_ids: list[int] = Field(min_length=1, max_length=MAX_LINES)


class CollectIn(_In):
    """Collect money against the outstanding amount of a customer bill (ERP-DEV-041).
    Money modes only (no Customer Balance in this release), each mode once, amounts > 0,
    adding up to at most the outstanding amount. Optionally mark items delivered too."""
    payments: list[PaymentIn] = Field(min_length=1, max_length=10)
    deliver_product_ids: list[int] = Field(default_factory=list, max_length=MAX_LINES)
    remark: str = Field(default="", max_length=255)


class CollectionReceipt(BaseModel):
    """Money collected on a bill, as recorded with the payment. The answer to a branch that may not open the bill, and the printed
    receipt of money another branch took."""
    sale_id: int
    event_no: int
    receipt_no: str
    date: dt.date
    seller: InvoiceSeller          # the branch that took the money
    bill_no: str
    bill_date: dt.date
    bill_branch: str               # "" with one branch
    elsewhere: bool                # taken at another branch than the bill's
    customer_name: str
    customer_mobile: str
    payments: list[PaymentIn]
    received: Decimal
    due_before: Decimal
    due_after: Decimal
    cancelled: bool                # the bill, since then


class SoldItemRow(BaseModel):
    """One active sold piece: an active line of an active bill (the saved snapshot)."""
    sale_item_id: int
    sale_id: int
    bill_no: str
    bill_date: dt.date
    party_type: str
    customer_id: int | None
    dealer_id: int | None
    party_name: str
    party_mobile: str
    product_id: int
    tag_number: str
    item_name: str
    category_name: str
    subcategory_name: str
    purity: Decimal | None
    pcs: int
    net_wt: Decimal
    sale_value: Decimal              # the line as priced (before any discount)
    discount_amount: Decimal         # line discount, or the line's share of a bill discount (ERP-DEV-074)
    discount_type: str | None = None  # pct / amount (line discount) or bill (share of the bill discount)
    line_value: Decimal
    employee_name: str = ""
    # ERP-DEV-075: the piece was later taken back in an own-product exchange (this sale stands).
    exchanged: bool = False
    purchase_value: Decimal | None = None   # sale:view_cost only
    gst_cost: Decimal | None = None
    markup: Decimal | None = None           # sale:view_cost only (line value - Purchase Value - GST in cost)
    payment_status: str              # the bill's
    delivered: bool
    delivered_at: dt.datetime | None
    delivered_by_name: str = ""


class SoldItemSummary(BaseModel):
    """Totals over every matching active sold item (not only the page)."""
    count: int
    net_wt: Decimal
    sale_value: Decimal
    line_value: Decimal
    delivered: int
    pending_delivery: int
    purchase_value: Decimal | None = None   # only when every matching item's cost is known
    gst_cost: Decimal | None = None
    markup: Decimal | None = None


class PagedSoldItems(BaseModel):
    items: list[SoldItemRow]
    total: int
    page: int
    page_size: int
    summary: SoldItemSummary
    cost_visible: bool = False


SaleDetail.model_rebuild()


# ------------------------------------------------------------------ correct an invoice (GST Phase 1B)
class HsnCorrection(_In):
    sale_item_id: int = Field(ge=1)
    hsn_code: str = Field(pattern=r"^([0-9]{4}|[0-9]{6}|[0-9]{8})$")


class InvoiceCorrectionDraft(_In):
    """The bill's tax details as they should be. ``buyer_gstin`` empty: a consumer's bill."""
    supply: Literal["intra", "inter"]
    buyer_gstin: str = ""
    # A wrongly written name on the invoice; the customer's account stays the same. Empty = as it is.
    buyer_name: str = Field(default="", max_length=200)
    delivery_mode: Literal["collected", "delivered", "courier"] = "collected"
    delivery_address: str = Field(default="", max_length=500)
    delivery_state_code: str | None = None
    supply_reason: str = Field(default="", max_length=500)
    hsn: list[HsnCorrection] = Field(default_factory=list, max_length=MAX_LINES)

    @field_validator("delivery_state_code")
    @classmethod
    def _state(cls, v: str | None) -> str | None:
        return SaleCreate._state(v)

    @field_validator("buyer_gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        return gstin_rules.check(v)


class InvoiceCorrection(InvoiceCorrectionDraft):
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class CorrectionPreview(BaseModel):
    documents: list[PlannedDocumentOut]
    warnings: list[str]
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    bill_total: Decimal
