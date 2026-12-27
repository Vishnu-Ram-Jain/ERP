"""Request and response shapes of the Dealer Transaction API (ERP-DEV-034)."""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.common.money import Money

_WT_Q = Decimal("0.001")


def _weight(v: Decimal) -> Decimal:
    return Decimal(v).quantize(_WT_Q, rounding=ROUND_HALF_UP)


# Grams, 3 dp ROUND_HALF_UP (the weight rule of the settlement rules).
Weight = Annotated[Decimal, AfterValidator(_weight)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
Direction = Literal["pay", "receive", "adjust"]


class AllocationIn(BaseModel):
    """What this transaction settles on one row: the opening balance, one purchase, (Stage
    5, Receive only) one dealer sale bill or (Receive only) what one Purchase Return Note
    leaves owed by the dealer or (Pay only) credit a dealer sale bill left the dealer
    (``sale_credit``, with ``sale_id``), or the open GST of a silver entry (``metal_gst``, with
    ``gst_txn_id``; money only)."""
    target: Literal["opening", "purchase", "sale", "purchase_return", "sale_credit", "metal_gst"]
    purchase_id: int | None = None
    sale_id: int | None = None
    purchase_return_id: int | None = None
    gst_txn_id: int | None = None
    value_by_money: Money = Field(default=Decimal("0"), ge=0)   # Rs of the row settled with money
    value_by_metal: Money = Field(default=Decimal("0"), ge=0)   # Rs of the row settled with metal
    metal_by_metal: Weight = Field(default=Decimal("0"), ge=0)  # g of the row settled with metal
    metal_by_money: Weight = Field(default=Decimal("0"), ge=0)  # g of the row settled with money
    # ERP-DEV-076: this row's own Silver Rate (default: the transaction's conversion rate).
    conversion_rate: Money | None = Field(default=None, gt=0)


class MoneyIn(BaseModel):
    mode: Annotated[str, StringConstraints(strip_whitespace=True)]
    amount: Money = Field(gt=0)
    reference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""


class MetalIn(BaseModel):
    gross_wt: Weight = Field(gt=0)
    purity_pct: Decimal = Field(gt=0, le=100)


class SupplierGst(BaseModel):
    """The dealer's invoice for silver received (GST Phase 1B). Its number and date may follow later."""
    taxable: Money = Field(ge=0)
    cgst: Money = Field(default=Decimal("0"), ge=0)
    sgst: Money = Field(default=Decimal("0"), ge=0)
    igst: Money = Field(default=Decimal("0"), ge=0)
    round_off: Money = Field(default=Decimal("0"), ge=-1, le=1)
    invoice_no: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    invoice_date: dt.date | None = None


class SupplierInvoice(BaseModel):
    """The number and date of the dealer's invoice, when it arrives after the silver."""
    invoice_no: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    invoice_date: dt.date


class _Body(BaseModel):
    txn_date: dt.date | None = None
    conversion_rate: Money | None = Field(default=None, gt=0)
    allocations: list[AllocationIn] = Field(min_length=1)
    payments: list[MoneyIn] = []
    metals: list[MetalIn] = []
    remark: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    supplier_gst: SupplierGst | None = None
    # The code of the silver given or received (7106 or 7112); not sent = the saved one, else the one in Settings.
    hsn_code: Annotated[str, StringConstraints(strip_whitespace=True, max_length=8)] | None = None


class DealerTxnCreate(_Body):
    dealer_id: int
    direction: Direction


class DealerTxnAmend(_Body):
    """A new version of the transaction (same dealer and direction)."""
    version: int = Field(ge=1)
    reason: Reason


class DealerTxnCancel(BaseModel):
    version: int = Field(ge=1)
    reason: Reason


# ------------------------------------------------------------------ outstanding
class OutstandingRow(BaseModel):
    """One liability of the dealer. Signed: + Credit (shop owes dealer), - Debit."""
    target: Literal["opening", "purchase", "sale", "purchase_return", "sale_credit", "metal_gst"]
    purchase_id: int | None = None
    sale_id: int | None = None
    purchase_return_id: int | None = None
    gst_txn_id: int | None = None
    ref: str                      # "Opening Balance", the Purchase ID, the sale Bill No or the Return ID
    date: dt.date | None = None
    txn_adjust_type: str = ""
    # Sale bills only (Stage 5): the bill's Due Date, Net Payable and money paid at the counter
    # (net of refunds); original_value = -(Net Payable - paid), settled_value = Dealer
    # Transaction settlements already applied.
    due_date: dt.date | None = None
    net_payable: Decimal | None = None
    paid: Decimal | None = None
    original_value: Decimal
    original_metal: Decimal
    settled_value: Decimal        # signed movement already applied by settlements
    settled_metal: Decimal
    # Purchases: signed movement of active Purchase Returns that reduced what is open on it.
    returned_value: Decimal = Decimal("0")
    returned_metal: Decimal = Decimal("0")
    remaining_value: Decimal
    remaining_metal: Decimal


class DealerOutstanding(BaseModel):
    dealer_id: int
    dealer_name: str
    short_code: str
    contact_number: str
    balance_value: Decimal        # opening + every ledger entry
    balance_metal: Decimal
    opening_value: Decimal
    opening_metal: Decimal
    rows: list[OutstandingRow]
    today_rate: Decimal | None    # today's 99.9 rate (default conversion rate), if set
    today_rate_date: dt.date


# ------------------------------------------------------------------ transactions
class AllocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    version: int
    target: str
    purchase_id: int | None
    sale_id: int | None = None
    purchase_return_id: int | None = None
    gst_txn_id: int | None = None
    ref: str = ""
    value_by_money: Decimal
    value_by_metal: Decimal
    value_by_gst: Decimal = Decimal("0")
    metal_by_metal: Decimal
    metal_by_money: Decimal
    conversion_rate: Decimal | None
    side: str | None = None                   # Adjust only: credit = the shop owed it, debit = the dealer owed it
    ledger_entry_id: int | None


class ExchangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    version: int
    kind: str
    line_no: int
    mode: str
    amount: Decimal
    reference: str
    gross_wt: Decimal
    purity_pct: Decimal
    pure_wt: Decimal


class GstOut(BaseModel):
    """GST on the silver of one version. ``open_value``: what no settled row took; it is an item of its own."""
    model_config = ConfigDict(from_attributes=True)
    kind: str
    hsn_code: str
    pure_wt: Decimal
    rate_per_gram: Decimal
    tax_rate: Decimal
    supply: str
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    gst: Decimal
    supplier_invoice_no: str = ""
    supplier_invoice_date: dt.date | None = None
    open_value: Decimal = Decimal("0")


class GstPreview(BaseModel):
    """What saving would do for GST. ``gst`` is None when the entry has none."""
    gst: GstOut | None = None
    charges_gst: bool = False                     # silver received: whether the dealer may charge GST
    rows: list[dict] = []                         # {"ref", "value"}: what the GST takes off each settled row
    documents: list[dict] = []
    warnings: list[str] = []


class VersionOut(BaseModel):
    version: int
    conversion_rate: Decimal | None
    allocations: list[AllocationOut]
    payments: list[ExchangeOut]
    metals: list[ExchangeOut]
    money_total: Decimal
    metal_total: Decimal
    value_movement: Decimal       # signed ledger movement of this version
    metal_movement: Decimal
    value_adjusted: Decimal = Decimal("0")     # Adjust: the amount set off, counted once
    metal_adjusted: Decimal = Decimal("0")
    gst: GstOut | None = None


class HistoryOut(BaseModel):
    action: str
    created_at: dt.datetime | None
    actor_name: str
    reason: str = ""
    version: int | None = None


class DealerTxnListRow(BaseModel):
    id: int
    txn_no: str
    txn_date: dt.date
    dealer_id: int
    dealer_name: str
    short_code: str
    direction: str
    status: str
    version: int
    money_total: Decimal
    metal_total: Decimal
    owner_purchase_id: int | None = None    # the Cash and Carry purchase this silver was given on; changed only there
    value_settled: Decimal        # Rs of liabilities settled (unsigned)
    metal_settled: Decimal        # g of liabilities settled (unsigned)
    conversion_rate: Decimal | None
    remark: str
    created_by_name: str = ""
    created_at: dt.datetime | None = None


class DealerTxnDetail(DealerTxnListRow):
    cancel_reason: str = ""
    cancelled_at: dt.datetime | None = None
    metal_two_supply: bool | None = None
    current: VersionOut
    versions: list[VersionOut]
    history: list[HistoryOut]


class DealerTxnSummary(BaseModel):
    count: int
    money_total: Decimal
    metal_total: Decimal
    value_settled: Decimal
    metal_settled: Decimal


class PagedDealerTxns(BaseModel):
    items: list[DealerTxnListRow]
    total: int
    page: int
    page_size: int
    summary: DealerTxnSummary
