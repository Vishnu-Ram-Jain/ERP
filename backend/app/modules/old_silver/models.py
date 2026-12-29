"""Old Silver Process (ERP-DEV-087, owner-approved 2026-12-17).

Exchange old silver taken on sales bills (``old_silver_items``, not the shop's own pieces) is
processed in one of two ways:

* **Melting** (``kind = 'melting'``): the items are melted; once the recovered Pure Weight is
  confirmed (Process), that pure metal enters the Shop Metal Stock (``metal_stock``). Melting
  % = recovered pure / Gross Wt x 100 (Gross is the basis); the loss is shown in grams.
  Status: ``pending`` -> ``processed``; ``cancelled`` (before Process, or after it when the
  stock reversal keeps the stock non-negative).
* **Old Silver Receipt** (``kind = 'receipt'``): the items are retagged for sale. Each line is
  one exchange item; its pieces get Tag Numbers and their Purchase Value is the exact
  allocation of the item's exchange value over its Gross Wt (``inventory.costing``). No
  purchase and no dealer exist for these pieces. Status: ``open`` -> ``completed`` (every
  line fully tagged or closed); ``cancelled`` only while none of its lines has a tagged piece.

``old_silver_batch_lines`` keeps a copy of each item and its bill. The partial unique index
``uq_old_silver_batch_lines_active_item`` allows one ACTIVE line per exchange item: an item can
never be processed twice at once, and a cancelled entry releases it for processing again (its
lines stay, inactive, as history).
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base

_MONEY = Numeric(14, 2)
_METAL = Numeric(12, 3)
_ZERO = Decimal("0")

MELTING = "melting"
RECEIPT = "receipt"
KINDS = (MELTING, RECEIPT)

PENDING = "pending"        # melting: not yet processed
PROCESSED = "processed"    # melting: recovered weight confirmed (stock added)
OPEN = "open"              # receipt: being tagged
COMPLETED = "completed"    # receipt: every line fully tagged or closed
CANCELLED = "cancelled"


class OldSilverBatch(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "old_silver_batches"
    __table_args__ = (
        Index("ix_old_silver_batches_branch_id_batch_date", "branch_id", "batch_date"),
        CheckConstraint("kind IN ('melting', 'receipt')", name="kind_valid"),
        CheckConstraint("(kind = 'melting' AND status IN ('pending', 'processed', 'cancelled')) OR "
                        "(kind = 'receipt' AND status IN ('open', 'completed', 'cancelled'))",
                        name="status_valid"),
        CheckConstraint("item_count >= 1 AND gross_wt > 0 AND net_wt >= 0 AND pure_wt >= 0 AND value >= 0",
                        name="totals_valid"),
        CheckConstraint("recovered_pure_wt IS NULL OR recovered_pure_wt > 0", name="recovered_positive"),
    )

    batch_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    batch_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # Totals of the lines (copied when the entry is made).
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    gross_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False)
    net_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    pure_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)   # as taken on the bills
    value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)     # exchange value
    # Melting: what was actually recovered (authoritative), its % of the Gross Wt and the loss.
    recovered_pure_wt: Mapped[Decimal | None] = mapped_column(_METAL, nullable=True)
    melting_pct: Mapped[Decimal | None] = mapped_column(Numeric(7, 3), nullable=True)
    loss_wt: Mapped[Decimal | None] = mapped_column(_METAL, nullable=True)
    processed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    processed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")

    lines: Mapped[list["OldSilverBatchLine"]] = relationship(
        back_populates="batch", lazy="selectin", order_by="OldSilverBatchLine.line_no")


class OldSilverBatchLine(PKMixin, Base):
    __tablename__ = "old_silver_batch_lines"
    __table_args__ = (
        CheckConstraint("gross_wt > 0 AND net_wt >= 0 AND pure_wt >= 0 AND value >= 0", name="amounts_valid"),
        CheckConstraint("purity_pct > 0 AND purity_pct <= 100", name="purity_range"),
        # One active line per exchange item: never processed twice at once; reprocessing after
        # a cancellation is allowed (the cancelled entry's lines become inactive).
        Index("uq_old_silver_batch_lines_active_item", "old_silver_item_id", unique=True,
              sqlite_where=text("is_active = 1"), postgresql_where=text("is_active")),
    )

    batch_id: Mapped[int] = mapped_column(ForeignKey("old_silver_batches.id"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    old_silver_item_id: Mapped[int] = mapped_column(ForeignKey("old_silver_items.id"), nullable=False, index=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Copy of the exchange item and its bill when the entry was made.
    bill_no: Mapped[str] = mapped_column(String(40), nullable=False, default="", server_default="")
    bill_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("product_categories.id"), nullable=True)
    category_name: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    subcategory_id: Mapped[int | None] = mapped_column(ForeignKey("product_subcategories.id"), nullable=True)
    subcategory_name: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    gross_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False)
    net_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    purity_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    pure_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    # Receipt lines: the Purity master row used for the Tag Numbers, and whether the line was
    # closed with weight left untagged (its value is then shared by the pieces tagged).
    purity_id: Mapped[int | None] = mapped_column(ForeignKey("purities.id"), nullable=True)
    closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    closed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)

    batch: Mapped[OldSilverBatch] = relationship(back_populates="lines")


class OldSilverTagRequest(PKMixin, Base):
    """Idempotency of Old Silver Receipt tagging (like ``inventory_tag_requests``)."""
    __tablename__ = "old_silver_tag_requests"

    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    actor_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    line_id: Mapped[int] = mapped_column(ForeignKey("old_silver_batch_lines.id"), nullable=False, index=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
