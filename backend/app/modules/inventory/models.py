"""Inventory — a tagged product item in stock.

Each row is one physical piece (identified by its Tag Number). Weights are in
grams; N.Wt = G.Wt - L.Wt and Pure.Wt = N.Wt x purity% are computed on save.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.common.types import UTCDateTime
from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.dealers.models import Dealer
from app.modules.gst.triggers import changed, protect
from app.modules.instance.models import NO_DELETE, REFUSED_UPDATES
from app.modules.lookups.models import LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.product_categories.models import ProductCategory
from app.modules.product_labels.models import ProductLabel
from app.modules.product_sections.models import ProductSection
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType

_WT = Numeric(12, 3)
_MONEY = Numeric(14, 2)

# products.status
IN_STOCK = "in_stock"
IN_TRANSIT = "in_transit"      # on its way to another branch; ``branch_id`` stays the sender until it arrives
LOST = "lost"                  # written off on the way (app/modules/transfers)


class Product(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        Index("ix_products_branch_id_inward_date", "branch_id", "inward_date"),
        CheckConstraint("purchase_item_id IS NULL OR tagged_branch_id IS NOT NULL", name="tagged_branch_given"),
    )

    # Identity
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    # Where it was tagged; never changes. Untagged goods of its purchase line left that branch's balance.
    tagged_branch_id: Mapped[int | None] = mapped_column(
        ForeignKey("branches.id"), nullable=True, index=True, default=lambda c: c.get_current_parameters()["branch_id"])
    tag_number: Mapped[str] = mapped_column(
        String(60), unique=True, nullable=False, index=True
    )
    rfid_tag_number: Mapped[str] = mapped_column(String(60), default="")
    # Tray Number (owner 2026-12-22, item 11): where the piece is kept. Optional, free text, shared by
    # many pieces; never part of the Tag Number and never printed on the tag.
    tray_no: Mapped[str] = mapped_column(String(30), default="", server_default="")
    huid: Mapped[str] = mapped_column(String(30), default="")
    receipt_number: Mapped[str] = mapped_column(String(60), default="", index=True)  # purchase Receipt No
    purchase_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("purchase_items.id"), nullable=True, index=True
    )  # the purchase line this piece was tagged from
    # ERP-DEV-087: the Old Silver Receipt line this piece was tagged from (exchange old silver
    # retagged for sale; no purchase and no dealer). Set once at tagging, never changed.
    # GST Phase 2: the GST bill of a Non-Tag Entry (the cost stays without the GST that can be claimed).
    supplier_bill_id: Mapped[int | None] = mapped_column(
        ForeignKey("supplier_bills.id"), index=True, nullable=True
    )
    old_silver_line_id: Mapped[int | None] = mapped_column(
        ForeignKey("old_silver_batch_lines.id"), nullable=True, index=True
    )
    # Product Orders (2026-12-21): the order item this piece was ACQUIRED for (tagged by Order ID, no
    # purchase). Its acquisition source: set once, never changed. A reservation is separate
    # (``product_order_pieces``) and ends with the order.
    order_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_order_items.id"), nullable=True, index=True
    )
    # Pricing method inherited from that purchase line at tagging ("piece" / "gm") and
    # never changed afterwards. NULL: a direct (Non-Tag) entry or a piece tagged from a
    # legacy line. A "piece" asset has no weight or purity; its value is its piece rate.
    transaction_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    inward_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)

    # Classification
    product_type_id: Mapped[int | None] = mapped_column(ForeignKey("product_types.id"), nullable=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("product_categories.id"), nullable=True)
    subcategory_id: Mapped[int | None] = mapped_column(ForeignKey("product_subcategories.id"), nullable=True)
    purity_id: Mapped[int | None] = mapped_column(ForeignKey("purities.id"), nullable=True)
    floor_id: Mapped[int | None] = mapped_column(ForeignKey("lookup_items.id"), nullable=True)
    section_id: Mapped[int | None] = mapped_column(ForeignKey("product_sections.id"), nullable=True)
    weight_range_id: Mapped[int | None] = mapped_column(ForeignKey("lookup_items.id"), nullable=True)
    inward_type_id: Mapped[int | None] = mapped_column(ForeignKey("lookup_items.id"), nullable=True)
    order_type_id: Mapped[int | None] = mapped_column(ForeignKey("lookup_items.id"), nullable=True)
    product_label_id: Mapped[int | None] = mapped_column(ForeignKey("product_labels.id"), nullable=True)
    dealer_id: Mapped[int | None] = mapped_column(ForeignKey("dealers.id"), nullable=True)
    purchase_order_number: Mapped[str] = mapped_column(String(60), default="")

    # Quantity & weight
    pcs: Mapped[int] = mapped_column(Integer, default=1)
    pcs_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    purchase_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    gross_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    less_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    net_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    pure_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    avail_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))

    # Charges
    net_mc: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    mc: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    mc_type: Mapped[str] = mapped_column(String(10), default="/gm")
    # Phase 3, item 9. ``mc`` above is shown as "Purchase MC". ``sale_mc`` is the making
    # charge to sell at, in the same MC Type; 0 = not set (pieces tagged before Phase 3).
    # ``net_sale_mc`` is its amount for this piece (like ``net_mc``): internal, not shown.
    sale_mc: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    net_sale_mc: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    wastage: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    wastage_type: Mapped[str] = mapped_column(String(10), default="%")
    hm_charge: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    hm_tax_pct: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    hm_with_tax: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    # Stage 2 of Sales (owner 2026-12-11, inventory/costing.py):
    # * purchase_value - the piece's cost: its share of the purchase line's Sub Total (no GST).
    #   Calculated, never typed. NULL = cost unknown ("Not Available"), never treated as 0.
    # * sale_price - weight piece: the Sale Rate (0 = priced at sale; > 0 = the whole sale
    #   value); Piece-line piece: the Sale Piece Price (> 0). NULL = "Not Set".
    #   pcs_rate keeps the purchase-side Piece Rate (Purchase Piece Price on Piece lines).
    purchase_value: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # GST of its purchase that can never be claimed: a cost beside the Purchase Value (itc/cost.py, the only writer).
    gst_cost: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"), server_default="0", nullable=False)
    sale_price: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # Sale charges (owner 2026-12-12, decision E), separate from the purchase ones (``mc``,
    # ``mc_type``, ``wastage``, ``wastage_type``, which a tagged piece takes from its
    # purchase line): used to price the piece at sale when its Sale Rate is 0.
    # ``sale_mc`` is in ``sale_mc_type`` (/gm, /pcs, or % of the metal value at sale).
    sale_mc_type: Mapped[str] = mapped_column(String(10), default="/gm", server_default="/gm")
    sale_wastage: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"), server_default="0")
    sale_wastage_type: Mapped[str] = mapped_column(String(10), default="%", server_default="%")

    # Stone
    is_stone_product: Mapped[bool] = mapped_column(Boolean, default=False)
    stone_pcs: Mapped[int] = mapped_column(Integer, default=0)
    stone_wt: Mapped[Decimal] = mapped_column(_WT, default=Decimal("0"))
    stone_cost: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    # Repeatable data (kept as JSON: [{...}])
    specifications: Mapped[list | None] = mapped_column(JSON, nullable=True)
    additional_charges: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Images / media
    portrait_image_path: Mapped[str] = mapped_column(String(255), default="")
    landscape_image_path: Mapped[str] = mapped_column(String(255), default="")
    product_video: Mapped[str] = mapped_column(String(120), default="")

    # Display / meta
    brand: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    placeholder1: Mapped[str] = mapped_column(String(120), default="")
    placeholder2: Mapped[str] = mapped_column(String(120), default="")
    likes: Mapped[int] = mapped_column(Integer, default=0)
    wish: Mapped[int] = mapped_column(Integer, default=0)
    allow_ecatalogue: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="in_stock", index=True)
    reason_for_edit: Mapped[str] = mapped_column(String(255), default="")
    # Void record (status 'voided'; the row also stays soft-deleted so it is never stock)
    voided_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    voided_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    void_reason: Mapped[str] = mapped_column(Text, default="")

    # Relationships (labels)
    product_type: Mapped[ProductType | None] = relationship(foreign_keys=[product_type_id], lazy="joined")
    category: Mapped[ProductCategory | None] = relationship(foreign_keys=[category_id], lazy="joined")
    subcategory: Mapped[ProductSubcategory | None] = relationship(foreign_keys=[subcategory_id], lazy="joined")
    purity: Mapped[Purity | None] = relationship(foreign_keys=[purity_id], lazy="joined")
    floor: Mapped[LookupItem | None] = relationship(foreign_keys=[floor_id], lazy="joined")
    section: Mapped[ProductSection | None] = relationship(foreign_keys=[section_id], lazy="joined")
    weight_range: Mapped[LookupItem | None] = relationship(foreign_keys=[weight_range_id], lazy="joined")
    inward_type: Mapped[LookupItem | None] = relationship(foreign_keys=[inward_type_id], lazy="joined")
    order_type: Mapped[LookupItem | None] = relationship(foreign_keys=[order_type_id], lazy="joined")
    product_label: Mapped[ProductLabel | None] = relationship(foreign_keys=[product_label_id], lazy="joined")
    dealer: Mapped[Dealer | None] = relationship(foreign_keys=[dealer_id], lazy="joined")


class TagRequestRecord(PKMixin, TimestampMixin, Base):
    """One completed receipt-tagging operation, by its client-generated idempotency key.

    Written in the SAME transaction as the pieces it created, so a key exists if and
    only if its pieces were committed. A retry with the same key (and the same
    request) gets ``response`` back instead of creating pieces again; the unique
    constraint on the key is the final guard against concurrent duplicates.
    """

    __tablename__ = "inventory_tag_requests"

    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    actor_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    purchase_item_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_items.id"), nullable=False, index=True
    )
    receipt_no: Mapped[str] = mapped_column(String(60), default="")
    # SHA-256 of the canonical request body: the same key with another body is refused.
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # The TagResult returned for the original request (replayed verbatim).
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)


TAGGED_REFUSED = (("products", "tagged_branch_fixed", "OLD.tagged_branch_id IS NOT NULL AND (" + changed("tagged_branch_id") + ")",
                   "The branch where a piece was tagged cannot be changed"),)
protect((Product,), TAGGED_REFUSED, (), ())

# Tag Numbers (owner-approved format, 2026-12-16): 8 digits = a 7-digit shop-wide serial plus
# a Luhn check digit. A serial is 1000000 to 9999999; each instance has its own million (instance/identity.py).
TAG_SERIAL_FIRST = 1_000_000
TAG_SERIAL_LAST = 9_999_999


class TagNumberCounter(PKMixin, TimestampMixin, Base):
    """The single shop-wide Tag Number counter (one row, id 1).

    ``next_value`` is the next 7-digit serial to issue. It is read and advanced under its own
    row lock in the SAME transaction that creates the pieces, so a rolled-back creation gives
    its numbers back and two transactions never issue the same serial. It only ever moves
    forward: numbers of voided pieces stay with them and are never issued again.
    ``first_value`` to ``last_value`` is the range of this instance, fixed by its setup, so two instances never make
    the same Tag Number. ``next_value`` = ``last_value`` + 1 means every serial has been issued.
    """

    __tablename__ = "tag_number_counter"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("next_value >= first_value AND next_value <= last_value + 1", name="next_value_range"),
        CheckConstraint(f"first_value >= {TAG_SERIAL_FIRST} AND last_value > first_value AND last_value <= {TAG_SERIAL_LAST}",
                        name="tag_range"),
    )

    next_value: Mapped[int] = mapped_column(Integer, nullable=False)
    first_value: Mapped[int] = mapped_column(Integer, nullable=False)
    last_value: Mapped[int] = mapped_column(Integer, nullable=False)


protect((TagNumberCounter,), REFUSED_UPDATES, (), NO_DELETE)
