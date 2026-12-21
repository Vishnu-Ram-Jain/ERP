import datetime as dt
from decimal import Decimal

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    # Sale MC (Phase 3), in mc_type: required > 0 on a new direct entry
    # (service.validate_non_tag_entry); its amount net_sale_mc is calculated like tagging.
    sale_mc: Money = Decimal("0")
    # Sale MC Type (owner 2026-12-12, decision E): /gm, /pcs or %; blank = the MC Type.
    sale_mc_type: str | None = None
    wastage: Decimal = Decimal("0")
    wastage_type: str = "%"
    # Sale Wastage and its type (decision E): used to price the piece at sale.
    sale_wastage: Decimal = Field(default=Decimal("0"), ge=0)
    sale_wastage_type: Literal["%", "/gm", "/pcs"] = "%"
    # H/M Charge and H/M Tax are no longer entered (owner 2026-12-12, decision G): still
    # accepted from earlier clients, but a new direct entry ignores them and stores 0.
    hm_charge: Money = Decimal("0")
    hm_tax_pct: Decimal = Decimal("0")
    total_amount: Money | None = None  # editable; computed if omitted
    # Sale Rate of a direct entry (Sales Stage 2): 0 = priced at sale.
    sale_price: Money = Field(default=Decimal("0"), ge=0)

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
    # Set on a piece retagged from old silver (Old Silver Receipt): it has no dealer, and the screens show
    # "Exchange" in place of one (owner 2026-12-20).
    old_silver_line_id: int | None = None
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
    # Sale MC (Phase 3, item 9), in sale_mc_type (decision E, 2026-12-12); 0 = not set.
    sale_mc: Decimal = Decimal("0")
    sale_mc_type: str = "/gm"
    wastage: Decimal
    wastage_type: str
    sale_wastage: Decimal = Decimal("0")
    sale_wastage_type: str = "%"
    hm_with_tax: Decimal
    total_amount: Decimal
    # Sales Stage 2. purchase_value: the cost (null = Not Available); only sent to users
    # with sale:view_cost (``strip_cost``). sale_price: Sale Rate / Sale Piece Price
    # (null = Not Set).
    purchase_value: Decimal | None = None
    sale_price: Decimal | None = None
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


class ProductEdit(BaseModel):
    """Edit of an inventory asset (ERP-DEV-033, owner 2026-12-09). Only the fields sent are
    changed; every other field keeps its value. ``reason`` is required (5 characters or
    more). Which fields an asset accepts depends on how it was created (see
    ``inventory/editing.py``): Tag Number, Purchase ID, purchase line, Dealer, status and
    creation details are never editable, and sending a different value for one of them is
    refused (``model_extra`` holds anything sent outside this list)."""

    model_config = ConfigDict(extra="allow")

    reason: str = Field(default="", max_length=255)

    name: str | None = Field(default=None, max_length=200)
    huid: str | None = Field(default=None, max_length=30)
    rfid_tag_number: str | None = Field(default=None, max_length=60)
    product_type_id: int | None = None
    category_id: int | None = None
    subcategory_id: int | None = None
    section_id: int | None = None
    purity_id: int | None = None
    floor_id: int | None = None
    weight_range_id: int | None = None
    inward_type_id: int | None = None
    order_type_id: int | None = None
    product_label_id: int | None = None
    purchase_order_number: str | None = Field(default=None, max_length=60)

    pcs: int | None = Field(default=None, ge=1)
    pcs_rate: Money | None = Field(default=None, ge=0)
    # Sale Rate (weight piece / direct entry, >= 0) or Sale Piece Price (Piece-line piece, > 0).
    sale_price: Money | None = Field(default=None, ge=0)
    purchase_rate: Money | None = Field(default=None, ge=0)
    gross_wt: Decimal | None = Field(default=None, ge=0)
    less_wt: Decimal | None = Field(default=None, ge=0)
    mc: Decimal | None = Field(default=None, ge=0)
    mc_type: Literal["/gm", "%", "/pcs"] | None = None
    net_mc: Money | None = Field(default=None, ge=0)
    sale_mc: Money | None = Field(default=None, ge=0)
    sale_mc_type: Literal["/gm", "/pcs", "%"] | None = None
    wastage: Decimal | None = Field(default=None, ge=0)
    wastage_type: Literal["%", "/gm", "/pcs"] | None = None
    sale_wastage: Decimal | None = Field(default=None, ge=0)
    sale_wastage_type: Literal["%", "/gm", "/pcs"] | None = None
    # No longer editable (decision G): the same value is ignored, another one refused.
    hm_charge: Money | None = Field(default=None, ge=0)
    hm_tax_pct: Decimal | None = Field(default=None, ge=0, le=100)
    total_amount: Money | None = Field(default=None, ge=0)

    is_stone_product: bool | None = None
    stone_pcs: int | None = Field(default=None, ge=0)
    stone_wt: Decimal | None = Field(default=None, ge=0)
    stone_cost: Money | None = Field(default=None, ge=0)

    specifications: list[SpecItem] | None = None
    additional_charges: list[ChargeItem] | None = None

    product_video: str | None = Field(default=None, max_length=120)
    brand: str | None = Field(default=None, max_length=120)
    description: str | None = None
    placeholder1: str | None = Field(default=None, max_length=120)
    placeholder2: str | None = Field(default=None, max_length=120)
    allow_ecatalogue: bool | None = None


class AssetHistoryEntry(BaseModel):
    """One audit-log entry of an asset, oldest first (Change History on the asset screen)."""

    id: int
    action: str
    created_at: dt.datetime
    actor_name: str = ""
    before: dict | None = None
    after: dict | None = None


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
    # Returned to the dealer untagged (Purchase Return): no longer pending.
    returned_qty: int = 0
    returned_g_wt: Decimal = Decimal("0")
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
    # The line's Rate/Grm (per gram of pure weight): shown as the weight pieces' Purchase Rate.
    rate_per_gram: Decimal = Decimal("0")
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
    # Returned to the dealer untagged (Purchase Return): neither tagged nor pending.
    returned_qty: int = 0
    returned_g_wt: Decimal = Decimal("0")
    lines: list[ReceiptLine] = []


class ReceiptSuggestion(BaseModel):
    """A purchase offered by the Add Product Purchase ID type-ahead (Phase 3, item 8):
    posted, with pieces still to tag."""
    receipt_no: str
    original_receipt_no: str | None = None
    dealer_name: str = ""
    transaction_date: dt.date | None = None
    pending_qty: int


class TagItemInput(BaseModel):
    # Weight Details are captured per individual piece.
    gross_wt: Decimal = Field(gt=0, description="G.Wt of this one piece (> 0)")
    # Purchase MC, MC Type, Wastage and Wst Type are taken from the purchase line (owner
    # 2026-12-12, decision D, ``inventory/charges.py``); values sent here are ignored, except
    # that ``mc_type`` is the Sale MC Type when ``sale_mc_type`` is not sent (earlier clients).
    mc: Decimal = Field(default=Decimal("0"), ge=0)
    mc_type: Literal["/gm", "/pcs"] = "/gm"
    # Sale MC (Phase 3, item 9), in the Sale MC Type (decision E): never negative; > 0 unless
    # a Sale Value > 0 is set (owner 2026-12-17, item 6; ``charges.sale_mc_error``).
    sale_mc: Decimal = Field(default=Decimal("0"), ge=0, description="Sale MC of this piece, in sale_mc_type")
    sale_mc_type: Literal["/gm", "/pcs", "%"] | None = None
    # Sale Wastage and its type (decision E): used to price the piece at sale. Not sent:
    # the default of ERP-DEV-066 (``charges.default_sale_wastage``).
    sale_wastage: Decimal | None = Field(default=None, ge=0)
    sale_wastage_type: Literal["%", "/gm", "/pcs"] | None = None
    # Classification of this piece (Phase 3, item 10): defaults to the purchase line's.
    category_id: int | None = None
    subcategory_id: int | None = None
    section_id: int | None = None
    wastage: Decimal = Field(default=Decimal("0"), ge=0)
    wastage_type: Literal["%", "/gm", "/pcs"] = "%"
    # Sale Rate (Sales Stage 2): 0 = priced at sale from the silver rate, wastage and Sale
    # MC; > 0 = the piece's whole sale value. ``piece_rate`` is the earlier name of this
    # value and is used when ``sale_price`` is not sent.
    sale_price: Decimal | None = Field(default=None, ge=0)
    piece_rate: Decimal = Field(default=Decimal("0"), ge=0)
    # No longer entered (decision G): ignored, the piece gets 0.
    hm_charge: Decimal = Field(default=Decimal("0"), ge=0)
    hm_tax_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)

    @model_validator(mode="after")
    def _sale_mc_rule(self):
        from app.modules.inventory.charges import sale_mc_error
        error = sale_mc_error(self.sale_mc, self.sale_price if self.sale_price is not None else self.piece_rate)
        if error:
            raise ValueError(error)
        return self


class TagRequest(BaseModel):
    """Tag N pending pieces of one purchase line.

    Product Type and Purity are NOT accepted from the client: they come from the purchase
    line (any such keys are ignored). Category, Subcategory and Section default to the
    line's and may be chosen per piece (Phase 3, item 10): on each item of a gm line, or
    here (``category_id`` / ``subcategory_id`` / ``section_id``) for a Piece line.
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
    # Piece lines only (gm lines give these per item): the pieces' classification.
    category_id: int | None = None
    subcategory_id: int | None = None
    section_id: int | None = None
    # Piece lines only: the Sale Piece Price of these pieces (required, > 0). Ignored on
    # gm lines, whose items carry their own Sale Rate.
    sale_price: Decimal | None = Field(default=None, ge=0)


class TaggedItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tag_number: str
    transaction_type: str | None = None
    gross_wt: Decimal
    net_wt: Decimal
    pcs_rate: Decimal = Decimal("0")
    sale_price: Decimal | None = None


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
