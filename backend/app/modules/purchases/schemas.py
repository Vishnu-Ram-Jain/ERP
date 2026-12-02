"""Pydantic schemas for the Dealer Purchase module."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.common.money import Money

# A reason a user must give (amendment, cancellation): 5-500 characters AFTER trimming
# surrounding whitespace, so blank or padded-short text is rejected and the reason that
# is stored is the trimmed text.
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]


class LabelRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class NameRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class DealerRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    short_code: str
    contact_number: str


# ---------- Line items ----------
class PurchaseItemBase(BaseModel):
    # Existing line id: updates that line IN PLACE. Omit for a new line.
    id: int | None = None
    hsn_id: int | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    section_id: int | None = None
    # Pricing method of this line: "piece" or "gm". Omitted: a NEW line is "gm"; an
    # existing line keeps its stored method (legacy lines stay legacy until chosen).
    transaction_type: Literal["piece", "gm"] | None = None
    pcs: int = Field(default=0, ge=0)
    gross_wt: Decimal = Field(default=Decimal("0"), ge=0)
    net_wt: Decimal = Field(default=Decimal("0"), ge=0)
    purity: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    # Money inputs are normalised to the nearest paisa (ROUND_HALF_UP) on receipt.
    misc_cost: Money = Field(default=Decimal("0"), ge=0)
    stone_cost: Money = Field(default=Decimal("0"), ge=0)
    calc_type: str = "Touch in %"
    wastage: Decimal = Field(default=Decimal("0"), ge=0)
    wst_type: str = "%"
    touch_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    mc_value: Money = Field(default=Decimal("0"), ge=0)
    mc_units: str = "flat"
    piece_rate: Money = Field(default=Decimal("0"), ge=0)
    piece_rate_units: str = "flat"
    rate_per_gram: Money = Field(default=Decimal("0"), ge=0)
    tax_id: int | None = None
    remark: str = ""


class PurchaseItemRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    line_no: int
    hsn: LabelRef | None = None
    category: NameRef | None = None
    subcategory: NameRef | None = None
    section: NameRef | None = None
    # "piece" | "gm"; null = legacy line (combined calculation, pre-dates the field).
    transaction_type: str | None = None
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    purity: Decimal
    misc_cost: Decimal
    stone_cost: Decimal
    calc_type: str
    wastage: Decimal
    wst_type: str
    tot_wst: Decimal
    touch_pct: Decimal
    pure_wt: Decimal
    mc_value: Decimal
    mc_units: str
    mc_per_gram: Decimal
    mc_amt: Decimal
    piece_rate: Decimal
    piece_rate_units: str
    tot_piece_rate: Decimal
    rate_per_gram: Decimal
    sub_total: Decimal
    tax: LabelRef | None = None
    tax_val: Decimal
    total_with_tax: Decimal
    remark: str
    # Tagging status of this line (inventory already created from it).
    tagged_qty: int = 0
    tagged_g_wt: Decimal = Decimal("0")
    pending_qty: int = 0
    # Fields that can no longer change because pieces are tagged from this line.
    locked_fields: list[str] = Field(default_factory=list)

    # HSN uses hsn_name; expose it as {id, label}
    @staticmethod
    def hsn_label(hsn) -> "LabelRef | None":
        return LabelRef(id=hsn.id, label=hsn.hsn_name) if hsn else None


# ---------- Header ----------
class PurchaseBase(BaseModel):
    # Leading/trailing spaces are never part of a dealer invoice number (PUR-029).
    invoice_no: Annotated[str, StringConstraints(strip_whitespace=True)] = ""
    dealer_id: int | None = None
    product_type_id: int | None = None
    received_type: str = "Direct Purchase"
    txn_type: str = "Metal"
    txn_adjust_type: str = ""
    business_model: str = "Credit"
    cr_days: int = 0
    credit_date: dt.date | None = None
    transaction_date: dt.date | None = None
    bill_value_by: str = "Net Weight & Value"
    # Money inputs are normalised to the nearest paisa (ROUND_HALF_UP) on receipt.
    hallmark_charge: Money = Field(default=Decimal("0"), ge=0)
    hm_tax_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    current_rate: Money = Field(default=Decimal("0"), ge=0)
    tax_detail_id: int | None = None
    round_off: Money = Decimal("0")
    tcs_collected: Money = Decimal("0")
    payment_mode: str = ""
    remark: str = ""
    tds_applicable_amt: Money = Field(default=Decimal("0"), ge=0)
    tds_slab_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    items: list[PurchaseItemBase] = Field(default_factory=list)


class PurchaseCreate(PurchaseBase):
    pass


class PurchaseUpdate(PurchaseBase):
    pass


class PurchaseAmend(PurchaseBase):
    """Controlled amendment of a POSTED purchase. A reason is mandatory."""

    reason: Reason


class PurchaseCancel(BaseModel):
    reason: Reason


class ChangeLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    amendment_no: int
    change_type: str
    purchase_item_id: int | None = None
    line_no: int | None = None
    field: str
    old_value: str
    new_value: str
    reason: str
    changed_by: int | None = None
    changed_by_name: str = ""
    changed_at: dt.datetime


class DealerCrDr(BaseModel):
    credit_value: Decimal = Decimal("0")
    debit_value: Decimal = Decimal("0")
    credit_metal: Decimal = Decimal("0")
    debit_metal: Decimal = Decimal("0")
    curr_txn_value: Decimal = Decimal("0")
    curr_txn_metal: Decimal = Decimal("0")
    bal_value: Decimal = Decimal("0")


class PurchaseListRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    receipt_no: str | None = None
    status: str = "draft"
    posted_at: dt.datetime | None = None
    invoice_no: str
    transaction_date: dt.date | None
    dealer: DealerRef | None = None
    product_type: LabelRef | None = None
    received_type: str
    category_display: str = ""
    subcategory_display: str = ""
    floor_display: str = ""
    section_display: str = ""
    gross_wt: Decimal
    net_wt: Decimal
    tot_piece_rate: Decimal
    pure_wt: Decimal
    bill_value: Decimal
    tax_amount: Decimal
    total_with_tax: Decimal
    current_rate: Decimal
    updated_at: dt.datetime


class PurchaseDetail(PurchaseListRow):
    branch_id: int
    dealer_id: int | None = None
    product_type_id: int | None = None
    txn_type: str
    txn_adjust_type: str
    business_model: str
    cr_days: int
    credit_date: dt.date | None = None
    bill_value_by: str
    hallmark_charge: Decimal
    hm_tax_pct: Decimal
    hm_tax_value: Decimal
    hm_tax_with_charge: Decimal
    tax_detail_id: int | None = None
    tax_detail: LabelRef | None = None
    round_off: Decimal
    tcs_collected: Decimal
    payment_mode: str
    remark: str
    image_path: str
    tds_applicable_amt: Decimal
    tds_slab_pct: Decimal
    tds_amount: Decimal
    pay_amount: Decimal
    total_pcs: int
    mc_amt: Decimal
    stone_cost: Decimal
    misc_cost: Decimal
    posted_by_name: str = ""
    cancelled_at: dt.datetime | None = None
    cancelled_by_name: str = ""
    cancel_reason: str = ""
    amendment_count: int = 0
    tagged_qty: int = 0
    items: list[PurchaseItemRow] = Field(default_factory=list)
    cr_dr: DealerCrDr = Field(default_factory=DealerCrDr)


class PurchaseSummary(BaseModel):
    count: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    bill_value: Decimal
    total_with_tax: Decimal


class PagedPurchases(BaseModel):
    items: list[PurchaseListRow]
    total: int
    page: int
    page_size: int
    summary: PurchaseSummary


class PhotoOut(BaseModel):
    path: str
