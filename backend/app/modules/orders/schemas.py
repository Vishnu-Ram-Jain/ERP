"""Product Order request and response shapes. Cost (what was paid for a piece) is returned only to
holders of ``sale:view_cost``; the printed receipt has no cost field at all."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.common.money import Money
from app.modules.inventory.schemas import TagItemInput, TaggedItemOut
from app.modules.itc.bill_schemas import GstBillIn, GstBillOut
from app.modules.sales.schemas import InvoiceSeller, ModeAmount, PaymentIn

MAX_ITEMS = 50
REASON_MIN = 5
REASON_MAX = 255


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OrderItemIn(_In):
    id: int | None = Field(default=None, ge=1)          # an existing item (edit)
    description: str = Field(default="", max_length=200)
    transaction_type: Literal["gm", "piece"] = "gm"     # weighed, or sold by the piece
    category_id: int = Field(ge=1)
    subcategory_id: int = Field(ge=1)
    purity_id: int | None = Field(default=None, ge=1)
    size: str = Field(default="", max_length=60)
    qty: int = Field(default=1, ge=1, le=500)
    approx_wt: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    estimate: Money = Field(gt=0)                       # for all the pieces of the item
    instructions: str = Field(default="", max_length=1000)


class OrderBase(_In):
    delivery_date: dt.date
    employee_id: int | None = Field(default=None, ge=1)
    remark: str = Field(default="", max_length=1000)
    items: list[OrderItemIn] = Field(min_length=1, max_length=MAX_ITEMS)


class OrderCreate(OrderBase):
    customer_id: int = Field(ge=1)
    # New: tagged and delivered with its pieces. Repair: the customer's own item, billed for the repair charge
    # (owner 2026-12-22). It never changes after the order is saved.
    order_type: Literal["new", "repair"] = "new"
    payments: list[PaymentIn] = Field(default_factory=list, max_length=10)      # the advance (required, > 0)


class MakerIn(_In):
    """Who is making it, for information only (no purchase, no payable)."""
    maker_dealer_id: int | None = Field(default=None, ge=1)
    maker_name: str = Field(default="", max_length=200)
    progress_note: str = Field(default="", max_length=1000)


class OrderUpdate(OrderBase, MakerIn):
    pass


class AdvanceIn(_In):
    payments: list[PaymentIn] = Field(min_length=1, max_length=10)


class LinkIn(_In):
    """Reserve a piece already in stock."""
    order_item_id: int = Field(ge=1)
    tag_number: str = Field(min_length=1, max_length=60)


class ReleaseIn(_In):
    product_id: int = Field(ge=1)
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class ReasonIn(_In):
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class OrderCancel(ReasonIn):
    # The whole advance still held is refunded (rows by mode, adding up exactly) or kept as credit.
    settlement: Literal["refund", "credit"] | None = None
    refunds: list[PaymentIn] = Field(default_factory=list, max_length=10)


# ------------------------------------------------------------------ tagging by Order ID
class OrderTagItem(TagItemInput):
    cost: Money = Field(gt=0, description="What this one piece cost, without GST")


class OrderTagRequest(_In):
    """Tag pieces acquired directly for an order item (no purchase)."""
    order_no: str = Field(min_length=1, max_length=20)
    order_item_id: int = Field(ge=1)
    transaction_type: Literal["gm", "piece"] = "gm"
    inward_type_id: int | None = Field(default=None, ge=1)
    # Weighed pieces: one row each.
    purity_id: int | None = Field(default=None, ge=1)
    items: list[OrderTagItem] = Field(default_factory=list, max_length=200)
    # Pieces sold by the piece: a count, one price and one cost per piece.
    quantity: int | None = Field(default=None, ge=1, le=200)
    category_id: int | None = Field(default=None, ge=1)
    subcategory_id: int | None = Field(default=None, ge=1)
    section_id: int | None = Field(default=None, ge=1)
    sale_price: Money | None = Field(default=None, ge=0)
    unit_cost: Money | None = Field(default=None, ge=0)
    # Who was paid and how; the payments add up exactly to the cost of the pieces.
    paid_to: str = Field(default="", max_length=200)
    dealer_id: int | None = Field(default=None, ge=1)
    payments: list[PaymentIn] = Field(min_length=1, max_length=10)
    # GST Phase 2: with a GST bill the payments also cover its GST and round-off.
    gst_bill: GstBillIn | None = None


class OrderTagResult(BaseModel):
    created: list[TaggedItemOut] = []
    order_id: int
    order_no: str
    order_item_id: int
    order_status: str
    reserved_qty: int
    qty: int
    warnings: list[str] = []


class OrderTagStatus(BaseModel):
    """A completed order tagging recorded under a request key, for its own user."""
    status: Literal["recorded"] = "recorded"
    order_no: str
    order_item_id: int
    recorded_at: dt.datetime | None = None
    result: OrderTagResult


# ------------------------------------------------------------------ responses
class Ref(BaseModel):
    id: int
    name: str


class OrderPieceOut(BaseModel):
    product_id: int
    tag_number: str
    name: str
    status: str                 # reserved / consumed / released
    source: str                 # order / purchase / stock
    source_ref: str = ""        # the piece's Purchase ID, Old Silver Receipt or Order ID
    stock_status: str
    gross_wt: Decimal
    net_wt: Decimal
    sale_price: Decimal | None = None
    reserved_at: dt.datetime
    reserved_by_name: str = ""
    ended_at: dt.datetime | None = None
    end_reason: str = ""
    purchase_value: Decimal | None = None
    branch_name: str = ""       # where the piece is; with several branches


class OrderItemOut(BaseModel):
    id: int
    line_no: int
    description: str
    label: str
    transaction_type: str
    category_id: int
    category_name: str
    subcategory_id: int
    subcategory_name: str
    purity_id: int | None
    purity_label: str = ""
    size: str
    qty: int
    approx_wt: Decimal | None
    estimate: Decimal
    instructions: str
    is_active: bool = True              # False: taken off the order (kept for its released pieces)
    reserved_qty: int = 0
    pieces: list[OrderPieceOut] = []


class OrderPaymentOut(BaseModel):
    id: int
    event_no: int
    receipt_no: str
    date: dt.date
    kind: str
    mode: str
    amount: Decimal
    reference: str
    # Savings Scheme (Batch C): the transfer (mode "Chit") this row records, NULL for money. ``returnable`` when it
    # is a transfer still on the order.
    disbursement_entry_id: int | None = None
    returnable: bool = False
    branch_name: str = ""       # where the money was taken or given; with several branches


class OrderEventOut(BaseModel):
    event_no: int
    kind: str
    date: dt.date
    reason: str
    details: dict | None
    actor_name: str
    created_at: dt.datetime
    branch_name: str = ""


class AcquisitionOut(BaseModel):
    id: int
    order_item_id: int
    acquired_on: dt.date
    paid_to: str
    pieces: int
    tags: list[str]
    status: str
    cancel_reason: str = ""
    total_cost: Decimal | None = None           # sale:view_cost only
    payments: list[ModeAmount] = []             # sale:view_cost only
    can_cancel: bool = False
    cancel_blocker: str = ""
    gst_bill: GstBillOut | None = None          # sale:view_cost only


class OrderBillOut(BaseModel):
    id: int | None              # None: a bill of a branch that is not the person's
    bill_no: str
    bill_date: dt.date
    status: str
    net_payable: Decimal
    amount_due: Decimal


class OrderRow(BaseModel):
    id: int
    order_no: str
    order_date: dt.date
    delivery_date: dt.date
    status: str
    order_type: str = "new"
    customer_id: int
    customer_name: str
    customer_mobile: str
    employee_name: str
    summary: str                 # "Ring, Chain x2"
    qty: int
    tagged: int
    estimate_total: Decimal
    advance_received: Decimal
    advance_held: Decimal
    balance: Decimal             # open: estimate - advance; delivered: still due on the bill; otherwise 0
    days_left: int | None = None  # open orders: delivery date - today (negative = overdue)
    sale_id: int | None = None
    bill_no: str = ""
    bill_status: str = ""
    bill_total: Decimal | None = None    # the delivery bill's final total
    branch_id: int              # the branch that booked it; its pieces, details and photo are changed there
    branch_name: str = ""       # with several branches
    created_at: dt.datetime


class OrderDetail(OrderRow):
    customer_address: str = ""
    employee_id: int | None = None
    maker_dealer_id: int | None = None
    maker_dealer_name: str = ""
    maker_name: str = ""
    progress_note: str = ""
    remark: str = ""
    has_photo: bool = False
    advance_refunded: Decimal
    advance_credited: Decimal
    advance_applied: Decimal
    advance_by_mode: list[ModeAmount] = []      # money still held, by the modes it was paid in (never "Chit")
    item_at: str = ""                           # Repair: where the customer's item is; with several branches
    delivered_at: str = ""                      # the branch that delivered it; with several branches
    scheme_held: Decimal = Decimal("0")         # savings scheme transfers in the advance held (not money)
    items: list[OrderItemOut]
    payments: list[OrderPaymentOut]
    acquisitions: list[AcquisitionOut]
    events: list[OrderEventOut]
    bill: OrderBillOut | None = None
    cancel_reason: str = ""
    cancelled_at: dt.datetime | None = None
    created_by_name: str = ""
    cost_visible: bool = False


class OrderSummary(BaseModel):
    count: int
    estimate_total: Decimal
    advance_held: Decimal


class PagedOrders(BaseModel):
    items: list[OrderRow]
    total: int
    page: int
    page_size: int
    summary: OrderSummary


class OrderDashboard(BaseModel):
    overdue: int
    due_today: int
    due_soon: int               # the next 3 days (after today)
    ordered: int
    in_progress: int
    ready: int
    advances_held: Decimal
    rows: list[OrderRow]
    total_open: int
    # The cards above count New orders only; open Repair orders are counted here (owner 2026-12-22).
    new_open: int = 0
    repairs: int = 0
    repairs_in_progress: int = 0


class OrderSuggestion(BaseModel):
    order_no: str
    customer_name: str
    delivery_date: dt.date
    pending_qty: int


class OrderReceiptItem(BaseModel):
    line_no: int
    description: str
    category: str
    purity: str
    size: str
    qty: int
    approx_wt: Decimal | None
    estimate: Decimal
    instructions: str


class OrderReceipt(BaseModel):
    """The printed Order Receipt: not a tax invoice, no GST, no cost."""
    order_no: str
    order_type: str = "new"             # "repair": an advance for a repair service (owner 2026-12-22)
    receipt_no: str
    receipt_date: dt.date
    order_date: dt.date
    delivery_date: dt.date
    status: str
    seller: InvoiceSeller
    customer_name: str
    customer_mobile: str
    customer_address: str
    employee_name: str
    remark: str
    items: list[OrderReceiptItem]
    estimate_total: Decimal
    payments: list[ModeAmount]          # this receipt's payment
    amount: Decimal
    advance_total: Decimal              # everything received up to and including this receipt
    balance: Decimal                    # estimate - advance_total
    # "advance" (Order Receipt of an advance) or "cancellation" (the advance given back when the order
    # was cancelled: refunded by ``payments``, or kept as Customer Credit when ``settlement`` is "credit").
    kind: str = "advance"
    settlement: str = ""
    cancel_reason: str = ""


class DeliveryLine(BaseModel):
    """A reserved piece, for the Add Sale screen."""
    product_id: int
    tag_number: str
    item_name: str
    order_item_id: int
    item_label: str
    qty: int
    category_name: str
    subcategory_name: str
    hsn_code: str
    transaction_type: str | None
    purity_label: str
    gross_wt: Decimal
    net_wt: Decimal
    sale_price: Decimal | None
    estimate: Decimal                   # the item's estimate shared per piece (reference only)
    purchase_value: Decimal | None = None
    gst_cost: Decimal | None = None


class DeliveryContext(BaseModel):
    order_id: int
    order_no: str
    status: str
    order_type: str = "new"             # a Repair bill has no lines: only the Amount Charged
    summary: str = ""
    blocked: str = ""                   # why it cannot be delivered now
    customer_id: int
    customer_name: str
    customer_mobile: str
    employee_id: int | None
    delivery_date: dt.date
    estimate_total: Decimal
    advance_held: Decimal
    advance_by_mode: list[ModeAmount]
    lines: list[DeliveryLine]
    cost_visible: bool = False
