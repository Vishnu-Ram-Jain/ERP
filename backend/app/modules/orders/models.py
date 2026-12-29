"""Product Orders (owner-approved 2026-12-21): a customer orders a product, pays an advance, and
the shop delivers it through the normal Sales screen.

* ``product_orders``              one row per order. Order No ``O`` + FY + ``-`` + 5 digits, never reused.
                                  Statuses: ordered -> in_progress -> ready -> delivered, or cancelled
                                  before delivery. The ``advance_*`` columns say where the money received
                                  in advance went; what is left is held against this order only.
* ``product_order_items``         what was ordered (estimates only; never inventory figures).
* ``product_order_events``        the order's history, and the Idempotency-Key of every write.
* ``product_order_payments``      advances received and refunded, by mode. Never revenue.
* ``product_order_acquisitions``  pieces bought directly for an order (no purchase): who was paid.
* ``product_order_acquisition_payments``  that money by mode; it adds up to the cost of the pieces.
* ``product_order_pieces``        the RESERVATION of a piece for an order item (one active per piece).

Where a piece came from is a different thing from its reservation: a piece acquired for an order
keeps ``products.order_item_id`` for ever (like ``purchase_item_id`` / ``old_silver_line_id``), while
its reservation ends when the order is delivered or cancelled.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.common.models import AuditMixin, OfBranchMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base

_MONEY = Numeric(14, 2)
_WT = Numeric(12, 3)
_ZERO = Decimal("0")

ORDERED = "ordered"
IN_PROGRESS = "in_progress"
READY = "ready"
DELIVERED = "delivered"
CANCELLED = "cancelled"
OPEN_STATUSES = (ORDERED, IN_PROGRESS, READY)
# Order Type (owner 2026-12-22, item 7): a New order is tagged and delivered with its pieces; a
# Repair goes Ordered -> In Progress -> Delivered, billed for its repair charge with no stock piece.
NEW = "new"
REPAIR = "repair"
ORDER_TYPES = (NEW, REPAIR)

K_ADVANCE = "advance"
K_REFUND = "refund"

# reservations
RESERVED = "reserved"
CONSUMED = "consumed"      # sold on the order's bill
RELEASED = "released"      # free for normal stock again
# how a reserved piece came to the order
SRC_ORDER = "order"        # acquired for this order (tagged by Order ID)
SRC_PURCHASE = "purchase"  # tagged from a purchase, for this order
SRC_STOCK = "stock"        # already in stock, linked

ACQ_ACTIVE = "active"
ACQ_CANCELLED = "cancelled"

GM = "gm"
PIECE = "piece"


class ProductOrder(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "product_orders"
    __table_args__ = (
        Index("ix_product_orders_branch_id_order_date", "branch_id", "order_date"),
        CheckConstraint("status IN ('ordered', 'in_progress', 'ready', 'delivered', 'cancelled')", name="status_valid"),
        CheckConstraint("advance_received >= 0 AND advance_refunded >= 0 AND advance_credited >= 0 "
                        "AND advance_applied >= 0 "
                        "AND advance_refunded + advance_credited + advance_applied <= advance_received",
                        name="advance_reconciles"),
    )

    order_no: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    order_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    delivery_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    # Set at delivery; and, for a repair, the branch that holds the customer's item (empty for a new order).
    delivery_branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id"), nullable=True)
    item_branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=ORDERED, index=True)
    order_type: Mapped[str] = mapped_column(String(10), nullable=False, default=NEW, server_default=NEW, index=True)
    # Copies taken when the order was placed (the receipt and the list show them).
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_mobile: Mapped[str] = mapped_column(String(20), default="", server_default="")
    customer_address: Mapped[str] = mapped_column(Text, default="", server_default="")
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    employee_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # Who is making it: information only, never a recorded purchase or a payable.
    maker_dealer_id: Mapped[int | None] = mapped_column(ForeignKey("dealers.id"), nullable=True)
    maker_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    progress_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    remark: Mapped[str] = mapped_column(Text, default="", server_default="")
    photo_path: Mapped[str] = mapped_column(String(255), default="", server_default="")
    estimate_total: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    advance_received: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    advance_refunded: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    advance_credited: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    advance_applied: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    delivered_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")

    items: Mapped[list["ProductOrderItem"]] = relationship(
        back_populates="order", order_by="ProductOrderItem.line_no", lazy="selectin")

    @property
    def advance_held(self) -> Decimal:
        """Advance still held against this order."""
        return (Decimal(self.advance_received) - Decimal(self.advance_refunded) - Decimal(self.advance_credited)
                - Decimal(self.advance_applied))

    @property
    def active_items(self) -> list["ProductOrderItem"]:
        return [i for i in self.items if i.is_active]


class ProductOrderItem(PKMixin, Base):
    __tablename__ = "product_order_items"
    __table_args__ = (
        CheckConstraint("qty >= 1", name="qty_positive"),
        CheckConstraint("estimate > 0", name="estimate_positive"),
        CheckConstraint("transaction_type IN ('gm', 'piece')", name="transaction_type_valid"),
        UniqueConstraint("order_id", "line_no", name="uq_product_order_items_order_line"),
    )

    order_id: Mapped[int] = mapped_column(ForeignKey("product_orders.id"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str] = mapped_column(String(200), default="", server_default="")
    transaction_type: Mapped[str] = mapped_column(String(10), nullable=False, default=GM)
    category_id: Mapped[int] = mapped_column(ForeignKey("product_categories.id"), nullable=False)
    subcategory_id: Mapped[int] = mapped_column(ForeignKey("product_subcategories.id"), nullable=False)
    category_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    subcategory_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    purity_id: Mapped[int | None] = mapped_column(ForeignKey("purities.id"), nullable=True)
    size: Mapped[str] = mapped_column(String(60), default="", server_default="")
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    approx_wt: Mapped[Decimal | None] = mapped_column(_WT, nullable=True)      # per piece, approximate
    estimate: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)          # all pieces, approximate
    instructions: Mapped[str] = mapped_column(Text, default="", server_default="")

    order: Mapped[ProductOrder] = relationship(back_populates="items")

    @property
    def label(self) -> str:
        return self.description or self.subcategory_name or self.category_name or f"Item {self.line_no}"


class ProductOrderEvent(PKMixin, OfBranchMixin, Base):
    __tablename__ = "product_order_events"
    __table_args__ = (Index("ix_product_order_events_branch_id_event_date", "branch_id", "event_date"),
                      UniqueConstraint("order_id", "event_no", name="uq_product_order_events_order_event_no"))

    order_id: Mapped[int] = mapped_column(ForeignKey("product_orders.id"), nullable=False, index=True)
    event_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    event_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)      # never cost figures
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)     # tagging: replayed to a retry
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class ProductOrderPayment(PKMixin, OfBranchMixin, Base):
    __tablename__ = "product_order_payments"
    __table_args__ = (
        CheckConstraint("kind IN ('advance', 'refund')", name="kind_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("event_id", "kind", "mode", name="uq_product_order_payments_event_mode"),
    )

    order_id: Mapped[int] = mapped_column(ForeignKey("product_orders.id"), nullable=False, index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("product_order_events.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="")
    # Savings Scheme (Batch C): a scheme transfer (mode "Chit") and its return name the disbursement entry; NULL
    # for money. Never money: not in the Day Book, never refunded as cash or kept as Customer Credit.
    disbursement_entry_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class ProductOrderAcquisition(PKMixin, OfBranchMixin, Base):
    __tablename__ = "product_order_acquisitions"
    __table_args__ = (
        Index("ix_product_order_acquisitions_branch_id_acquired_on", "branch_id", "acquired_on"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("pieces >= 1 AND total_cost > 0", name="amounts_valid"),
    )

    order_id: Mapped[int] = mapped_column(ForeignKey("product_orders.id"), nullable=False, index=True)
    order_item_id: Mapped[int] = mapped_column(ForeignKey("product_order_items.id"), nullable=False, index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("product_order_events.id"), nullable=False, unique=True)
    acquired_on: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    paid_to: Mapped[str] = mapped_column(String(200), nullable=False)
    dealer_id: Mapped[int | None] = mapped_column(ForeignKey("dealers.id"), nullable=True)
    pieces: Mapped[int] = mapped_column(Integer, nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)     # = sum of the pieces' cost
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=ACQ_ACTIVE)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class ProductOrderAcquisitionPayment(PKMixin, OfBranchMixin, Base):
    __tablename__ = "product_order_acquisition_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("acquisition_id", "mode", name="uq_product_order_acquisition_payments_mode"),
    )

    acquisition_id: Mapped[int] = mapped_column(
        ForeignKey("product_order_acquisitions.id"), nullable=False, index=True)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="")


class ProductOrderPiece(PKMixin, Base):
    __tablename__ = "product_order_pieces"
    __table_args__ = (
        CheckConstraint("status IN ('reserved', 'consumed', 'released')", name="status_valid"),
        CheckConstraint("source IN ('order', 'purchase', 'stock')", name="source_valid"),
        # One active reservation per piece, whatever the caller does.
        Index("uq_product_order_pieces_reserved", "product_id", unique=True,
              sqlite_where=text("status = 'reserved'"), postgresql_where=text("status = 'reserved'")),
    )

    order_id: Mapped[int] = mapped_column(ForeignKey("product_orders.id"), nullable=False, index=True)
    order_item_id: Mapped[int] = mapped_column(ForeignKey("product_order_items.id"), nullable=False, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False)
    # Pieces acquired for the order: the acquisition (payment) they were bought in.
    acquisition_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_order_acquisitions.id"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=RESERVED)
    reserved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reserved_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    ended_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    end_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
