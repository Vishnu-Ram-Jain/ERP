import datetime as dt
from decimal import Decimal

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.common.money import Money


class LabelRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class NameRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class SpecItem(BaseModel):
    name: str = ""
    value: str = ""


class ChargeItem(BaseModel):
    charge_type: str = ""
    units: str = ""
    pieces: int = 0
    value: Decimal = Decimal("0")


class ProductBase(BaseModel):
    tag_number: str = ""  # blank => auto-generated on save
    rfid_tag_number: str = ""
    huid: str = ""
    receipt_number: str = ""
    inward_date: dt.date | None = None
    name: str = ""  # optional in the UI; defaults to a placeholder / category name

    product_type_id: int | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    purity_id: int | None = None
    floor_id: int | None = None
    section_id: int | None = None
    weight_range_id: int | None = None
    inward_type_id: int | None = None
    order_type_id: int | None = None
    product_label_id: int | None = None
    dealer_id: int | None = None
    purchase_order_number: str = ""

    pcs: int = 1
    # Money inputs are normalised to the nearest paisa (ROUND_HALF_UP) on receipt.
    pcs_rate: Money = Decimal("0")
    purchase_rate: Money = Decimal("0")
    # Required on a Non-Tag Entry (> 0); checked in service.validate_non_tag_entry.
    gross_wt: Decimal = Decimal("0")
    less_wt: Decimal = Decimal("0")

    net_mc: Money = Decimal("0")
    mc: Decimal = Decimal("0")
    mc_type: str = "/gm"
    wastage: Decimal = Decimal("0")
    wastage_type: str = "%"
    hm_charge: Money = Decimal("0")
    hm_tax_pct: Decimal = Decimal("0")
    total_amount: Money | None = None  # editable; computed if omitted

    is_stone_product: bool = False
    stone_pcs: int = 0
    stone_wt: Decimal = Decimal("0")
    stone_cost: Money = Decimal("0")

    specifications: list[SpecItem] = []
    additional_charges: list[ChargeItem] = []

    product_video: str = ""
    brand: str = ""
    description: str = ""
    placeholder1: str = ""
    placeholder2: str = ""
    allow_ecatalogue: bool = False


class ProductCreate(ProductBase):
    pass


class ProductListRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    tag_number: str
    receipt_number: str = ""
    # "piece" | "gm" (inherited from the purchase line); null = direct entry / legacy.
    transaction_type: str | None = None
    # The purchase line a receipt-tagged asset came from; null for a Non-Tag (direct)
    # entry. With transaction_type it decides the Purchase Rate unit (INV-015).
    purchase_item_id: int | None = None
    inward_date: dt.date | None
    age_days: int = 0
    name: str
    pcs: int
    pcs_rate: Decimal
    dealer: NameRef | None = None
    purchase_rate: Decimal
    gross_wt: Decimal
    less_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    avail_wt: Decimal
    product_type: LabelRef | None = None
    category: NameRef | None = None
    subcategory: NameRef | None = None
    purity: LabelRef | None = None
    net_mc: Decimal
    mc: Decimal
    mc_type: str
    wastage: Decimal
    wastage_type: str
    hm_with_tax: Decimal
    total_amount: Decimal
    inward_type: LabelRef | None = None
    floor: LabelRef | None = None
    section: LabelRef | None = None
    weight_range: LabelRef | None = None
    rfid_tag_number: str
    huid: str
    added_by_name: str = ""
    purchase_order_number: str
    order_type: LabelRef | None = None
    likes: int
    wish: int
    brand: str
    description: str
    placeholder1: str
    placeholder2: str
    product_video: str
    status: str


class ProductDetail(ProductListRow):
    # Resolved live from the linked purchase line (source of truth).
    purchase_id: int | None = None
    purchase_line_no: int | None = None
    purchase_date: dt.date | None = None
    created_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None
    updated_by_name: str = ""
    is_stone_product: bool
    stone_pcs: int
    stone_wt: Decimal
    stone_cost: Decimal
    hm_charge: Decimal
    hm_tax_pct: Decimal
    product_label: NameRef | None = None
    specifications: list[SpecItem] = []
    additional_charges: list[ChargeItem] = []
    portrait_image_path: str
    landscape_image_path: str
    allow_ecatalogue: bool
    reason_for_edit: str
    # Void record (status 'voided')
    voided_at: dt.datetime | None = None
    voided_by_name: str = ""
    void_reason: str = ""


class InventorySummary(BaseModel):
    count: int
    total_pcs: int
    total_gross_wt: Decimal
    total_net_wt: Decimal
    total_pure_wt: Decimal
    total_amount: Decimal


class PagedInventory(BaseModel):
    items: list[ProductListRow]
    total: int
    page: int
    page_size: int
    summary: InventorySummary


class PhotoOut(BaseModel):
    field: str
    path: str


# ---------- Receipt-based tagging ----------
class ReceiptLine(BaseModel):
    purchase_item_id: int
    line_no: int = 0
    # The line's pricing method (source of truth for how its pieces are tagged):
    # "piece" -> tagged by quantity, no weight/purity; "gm" or null (legacy) -> per-piece weights.
    transaction_type: str | None = None
    category: NameRef | None = None
    subcategory: NameRef | None = None
    section: NameRef | None = None
    purity: Decimal
    total_qty: int
    total_g_wt: Decimal
    wst: Decimal
    mc: Decimal
    stone_cost: Decimal
    tagged_qty: int
    tagged_g_wt: Decimal
    pending_qty: int
    pending_g_wt: Decimal
    # prefill hints for the tagging dialog
    product_type_id: int | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    section_id: int | None = None
    mc_value: Decimal = Decimal("0")
    mc_units: str = "flat"
    wastage: Decimal = Decimal("0")
    wst_type: str = "%"
    piece_rate: Decimal = Decimal("0")
    piece_rate_units: str = "flat"
    # Purchase value of the whole line (Piece: Qty x Piece Rate). Tagging never changes it.
    sub_total: Decimal = Decimal("0")


class ReceiptStatus(BaseModel):
    receipt_no: str
    purchase_id: int | None = None
    invoice_no: str = ""
    dealer: NameRef | None = None
    transaction_date: dt.date | None = None
    product_type: LabelRef | None = None
    product_type_id: int | None = None
    total_qty: int
    tagged_qty: int
    pending_qty: int
    total_g_wt: Decimal
    tagged_g_wt: Decimal
    pending_g_wt: Decimal
    lines: list[ReceiptLine] = []


class TagItemInput(BaseModel):
    # Weight Details are captured per individual piece.
    gross_wt: Decimal = Field(gt=0, description="G.Wt of this one piece (> 0)")
    mc: Decimal = Field(default=Decimal("0"), ge=0)
    mc_type: Literal["/gm", "/pcs"] = "/gm"
    wastage: Decimal = Field(default=Decimal("0"), ge=0)
    wastage_type: Literal["%", "/gm", "/pcs"] = "%"
    piece_rate: Decimal = Field(default=Decimal("0"), ge=0)
    hm_charge: Decimal = Field(default=Decimal("0"), ge=0)
    hm_tax_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)


class TagRequest(BaseModel):
    """Tag N pending pieces of one purchase line.

    Product Type, Category, Subcategory, Section and Purity are NOT accepted from the
    client: they are derived from the purchase line (source of truth). Any such keys
    sent by older clients are ignored.
    """

    receipt_no: str
    purchase_item_id: int
    inward_type_id: int | None = None
    is_stone_product: bool = False
    stone_wt: Decimal = Field(default=Decimal("0"), ge=0)
    stone_cost: Decimal = Field(default=Decimal("0"), ge=0)
    product_video: str = ""
    # gm (and legacy) lines: one entry per physical piece, with its weight details.
    items: list[TagItemInput] = Field(default_factory=list)
    # Piece lines: how many pending pieces to tag (no weight details). One asset with
    # its own Tag Number is created per piece. The line's Transaction Type decides
    # which of the two is required; the other must be left out.
    quantity: int | None = Field(default=None, ge=1)


class TaggedItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tag_number: str
    transaction_type: str | None = None
    gross_wt: Decimal
    net_wt: Decimal
    pcs_rate: Decimal = Decimal("0")


class TagResult(BaseModel):
    created: list[TaggedItemOut] = []
    line: ReceiptLine
    warnings: list[str] = []


class TagRequestStatus(BaseModel):
    """A completed tagging recorded under an idempotency key, for its own user."""

    status: Literal["recorded"] = "recorded"
    receipt_no: str
    purchase_item_id: int
    recorded_at: dt.datetime | None = None
    result: TagResult
