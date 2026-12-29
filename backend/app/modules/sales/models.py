"""Sales (Stage 3, owner approval 2026-12-11): bills to customers and dealers.

Tables (docs/BUSINESS_RULES.md, "Sales"):

* ``sales``            one row per bill. Bill No ``S`` + FY + ``-`` + a 5-digit shop-wide
                       counter (S2627-00001), issued once and never reused. Keeps its own
                       copies (snapshots) of the party, seller, rate, tax and every total.
* ``sale_items``       one row per piece on a bill, with a snapshot of the piece and of its
                       pricing, cost and markup. ``is_active``: one active line per piece
                       (partial unique index), so a piece is never on two active bills.
* ``sale_events``      one row per action on a bill (sale, collection, delivery, cancel, edit), with
                       its Idempotency-Key and details: the bill's history.
* ``sale_payments``    money by mode within one event (payments at the sale or collected
                       later; refunds at cancellation).
* ``old_silver_items`` exchange rows (old silver taken in), status received / cancelled.

A saved bill changes only through delivery, later collections, cancellation and the bill
edit (owner 2026-12-12: remove items, re-set the discount, Due Date, Remark; ``edit.py``).
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import false as sa_false
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.common.models import AuditMixin, OfBranchMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base

_MONEY = Numeric(14, 2)
_WT = Numeric(12, 3)
_PCT = Numeric(7, 3)
_ZERO = Decimal("0")

CUSTOMER = "customer"
DEALER = "dealer"
INTRA = "intra"
INTER = "inter"
ACTIVE = "active"
CANCELLED = "cancelled"
# discount modes
D_NONE = "none"
D_LINE = "line"
D_PERCENT = "percent"
D_FINAL = "final"
# payment / delivery status
PAID = "paid"
PARTLY_PAID = "partly_paid"
UNPAID = "unpaid"
DELIVERED = "delivered"
PARTLY_DELIVERED = "partly_delivered"
NOT_DELIVERED = "not_delivered"
# events
EV_SALE = "sale"
EV_COLLECTION = "collection"
EV_DELIVERY = "delivery"
EV_CANCEL = "cancel"
EV_EDIT = "edit"             # bill edit (owner 2026-12-12): items removed, discount / due date / remark


def is_revision(event) -> bool:
    """Whether a bill event changed the invoice. A gift is kept in the bill's history as an "edit" event too, but it is
    not on the invoice (GST Phase 1B)."""
    return event.kind == EV_EDIT and not (event.details or {}).get("gift")


# payment rows
K_PAYMENT = "payment"
K_REFUND = "refund"
K_PAYOUT = "payout"          # exchange excess paid out to the party (owner 2026-12-12)
K_PAID_BACK = "paid_back"    # that payout returned by the party when the bill is cancelled

EXCESS_CREDIT = "credit"
EXCESS_CASH = "cash"
# old silver
OS_RECEIVED = "received"
OS_CANCELLED = "cancelled"
# ERP-DEV-075: one of the shop's own pieces taken back in exchange and put back in stock
# (the same asset and Tag Number); never unprocessed old silver.
OS_RESTOCKED = "restocked"
# ERP-DEV-087 Old Silver Process: in an active Melting entry or Old Silver Receipt (Processing
# Pending), and processed (melting confirmed, or every receipt line tagged or closed). "received"
# not in an active process is Awaiting Processing.
OS_PROCESSING = "processing"
OS_PROCESSED = "processed"
OS_IN_TRANSIT = "in_transit"     # with a Stock Transfer, or written off as lost on it
OS_LOST = "lost"
# ERP-DEV-074: a sale line's share of a bill % / Final Amount discount (discount_type).
DISC_BILL = "bill"
# Savings Scheme (Batch C): the wastage / making charge a NO_ type scheme waives on a covered line (discount_type).
DISC_SCHEME = "scheme"


class Sale(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "sales"
    __table_args__ = (
        Index("ix_sales_branch_id_bill_date", "branch_id", "bill_date"),
        CheckConstraint("party_type IN ('customer', 'dealer')", name="party_type_valid"),
        CheckConstraint(
            "(party_type = 'customer' AND customer_id IS NOT NULL AND dealer_id IS NULL) OR "
            "(party_type = 'dealer' AND dealer_id IS NOT NULL AND customer_id IS NULL)",
            name="party_matches_type"),
        CheckConstraint("supply IN ('intra', 'inter')", name="supply_valid"),
        CheckConstraint("excess_settlement IN ('', 'credit', 'cash')", name="excess_settlement_valid"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("discount_mode IN ('none', 'line', 'percent', 'final')", name="discount_mode_valid"),
        CheckConstraint("payment_status IN ('paid', 'partly_paid', 'unpaid')", name="payment_status_valid"),
        CheckConstraint("delivery_status IN ('delivered', 'partly_delivered', 'not_delivered')",
                        name="delivery_status_valid"),
        CheckConstraint("dealer_settled >= 0", name="dealer_settled_not_negative"),
        CheckConstraint("amount_paid >= 0 AND credit_used >= 0 AND amount_due >= 0 AND net_payable >= 0 "
                        "AND exchange_excess >= 0", name="amounts_not_negative"),
    )

    bill_no: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    bill_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    party_type: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True, index=True)
    dealer_id: Mapped[int | None] = mapped_column(ForeignKey("dealers.id"), nullable=True, index=True)
    # Party snapshot (as it was when the bill was saved).
    party_code: Mapped[str] = mapped_column(String(40), default="", server_default="")
    party_name: Mapped[str] = mapped_column(String(150), nullable=False)
    party_mobile: Mapped[str] = mapped_column(String(20), default="", server_default="")
    party_address: Mapped[str] = mapped_column(Text, default="", server_default="")
    party_state: Mapped[str] = mapped_column(String(120), default="", server_default="")
    b2b: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    buyer_gstin: Mapped[str] = mapped_column(String(15), default="", server_default="")
    supply: Mapped[str] = mapped_column(String(10), nullable=False)
    # Seller snapshot (print settings at the time of the save): name, address, gstin.
    seller: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Name, address and phone of the branch when it has its own; empty = the ones of the print settings, as on old bills.
    branch_print: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Header Silver Rate (99.9, Rs/g) used; NULL when no line or exchange row needed it.
    silver_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # ERP-DEV-067: the employee who made the sale (chosen; "Billed By" is created_by) and
    # the name as saved, kept if the employee is renamed or leaves. NULL on older bills.
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True, index=True)
    employee_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # Tax snapshot: the Tax Master rows used ([{id, label, type, rate}]) and their rates.
    taxes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    cgst_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=_ZERO)
    sgst_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=_ZERO)
    igst_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=_ZERO)
    # Totals
    subtotal: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)              # sum of Sale Values
    discount_mode: Mapped[str] = mapped_column(String(10), nullable=False, default=D_NONE)
    discount_pct: Mapped[Decimal | None] = mapped_column(_PCT, nullable=True)        # bill %
    final_amount: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)      # agreed Final Amount
    line_discount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    bill_discount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    taxable_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    igst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    bill_total: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    exchange_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    net_payable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    exchange_excess: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    # Cost (internal; sale:view_cost only). NULL when any line's cost is unknown.
    purchase_value: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    gst_cost: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")    # GST in cost, as saved
    markup: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # Payment position of this bill (kept per bill; the ledger is not needed to know it).
    amount_paid: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)   # actual money
    credit_used: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)   # Customer Balance
    # Product Orders (2026-12-21): the order this bill delivers (one bill per order) and the order
    # advance applied to it. The advance is not a payment of this bill: its money was received, and
    # is in the Day Book, on the day it was paid.
    order_id: Mapped[int | None] = mapped_column(ForeignKey("product_orders.id"), nullable=True, unique=True)
    order_advance: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    # Savings Scheme (Batch C): what a scheme disbursement paid on this bill, after GST (mode "Chit", not money).
    # Like the order advance it is not a payment received: it is never in the Day Book, never Customer Credit,
    # and a cancellation returns it to the disbursement with its exact split.
    scheme_paid: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    # A Repair order's bill (owner 2026-12-22, item 7): the Amount Charged, the taxable value before
    # GST. NULL on every other bill. A repair bill has no sale items (no stock piece is sold).
    repair_charge: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    amount_due: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    # Stage 5 (ERP-DEV-042): what active Dealer Transaction allocations settle on a dealer bill.
    # A maintained aggregate of those allocations, written only by the Dealer Transaction
    # service (``dealer_transactions.sale_bills.refresh``); never edited by a user.
    dealer_settled: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    payment_status: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=ACTIVE, index=True)
    remark: Mapped[str] = mapped_column(Text, default="", server_default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    # Cancellation
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_settlement: Mapped[str] = mapped_column(String(10), default="", server_default="")  # refund / credit
    # Owner 2026-12-12: the date by which a due amount is to be paid (only when one is due).
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    # Exchange worth more than the bill (owner 2026-12-12): the excess is "credit" (party's
    # balance) or "cash" (paid out now, in ``excess_payout_mode``); "" when there is none.
    excess_settlement: Mapped[str] = mapped_column(String(10), default="", server_default="")
    excess_payout_mode: Mapped[str] = mapped_column(String(30), default="", server_default="")
    # GST Phase 1B: how the goods left and the place of supply worked out from it. NULL / "" on a bill saved before the
    # GST register started: nothing is worked out for it later. ``supply_date``: a missed sale's real date.
    buyer_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    delivery_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    delivery_address: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    delivery_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    supply_rule: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    supply_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    supply_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)

    items: Mapped[list["SaleItem"]] = relationship(
        back_populates="sale", order_by="SaleItem.line_no", lazy="selectin")
    old_silver: Mapped[list["OldSilverItem"]] = relationship(
        back_populates="sale", order_by="OldSilverItem.line_no", lazy="selectin")


class SaleItem(PKMixin, Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        CheckConstraint("pricing IN ('fixed', 'calculated')", name="pricing_valid"),
        CheckConstraint("sale_value >= 0 AND discount_amount >= 0 AND line_value >= 0", name="amounts_not_negative"),
        UniqueConstraint("sale_id", "line_no", name="uq_sale_items_sale_line"),
        # One ACTIVE sale line per piece: a piece is never on two active bills. A line whose
        # piece was taken back in an own-product exchange (ERP-DEV-075) stays active on its bill
        # but no longer holds the piece, so the piece can be sold again.
        Index("uq_sale_items_active_product", "product_id", unique=True,
              sqlite_where=text("is_active = 1 AND exchanged = 0"),
              postgresql_where=text("is_active AND NOT exchanged")),
    )

    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Snapshot of the piece
    tag_number: Mapped[str] = mapped_column(String(60), nullable=False)
    item_name: Mapped[str] = mapped_column(String(200), default="", server_default="")
    transaction_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    category_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    subcategory_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subcategory_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    hsn_code: Mapped[str] = mapped_column(String(30), default="", server_default="")
    purity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purity: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    pcs: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    gross_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False, default=_ZERO)
    net_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False, default=_ZERO)
    wastage: Mapped[Decimal] = mapped_column(_WT, nullable=False, default=_ZERO)
    wastage_type: Mapped[str] = mapped_column(String(10), default="%", server_default="%")
    wastage_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False, default=_ZERO)
    sale_mc: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    mc_type: Mapped[str] = mapped_column(String(10), default="/gm", server_default="/gm")
    # Pricing
    pricing: Mapped[str] = mapped_column(String(12), nullable=False)       # fixed / calculated
    sale_price: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)   # the piece's Sale Rate / Piece Price
    line_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # ERP-DEV-068/070: the Silver Rate this line was priced at and its pricing purity (purity +
    # % wastages, purity points). NULL on fixed-price lines and lines saved before them.
    silver_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    pricing_purity: Mapped[Decimal | None] = mapped_column(Numeric(7, 3), nullable=True)
    metal_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    mc_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    sale_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    discount_type: Mapped[str | None] = mapped_column(String(10), nullable=True)   # pct / amount
    discount_input: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    discount_amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    line_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    # Product Orders: the final price entered for this piece, GST included (order bills only).
    order_price: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # Cost (internal)
    purchase_value: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    gst_cost: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")    # GST in cost, as saved
    markup: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    markup_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 2), nullable=True)
    # Delivery
    # ERP-DEV-075: the piece was taken back in an own-product exchange (old_silver_items row).
    exchanged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa_false())
    delivered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    delivered_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    delivered_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)

    sale: Mapped[Sale] = relationship(back_populates="items")


class SaleEvent(PKMixin, OfBranchMixin, Base):
    __tablename__ = "sale_events"
    __table_args__ = (
        Index("ix_sale_events_branch_id_event_date", "branch_id", "event_date"),
        CheckConstraint("kind IN ('sale', 'collection', 'delivery', 'cancel', 'edit')", name="kind_valid"),
        UniqueConstraint("sale_id", "event_no", name="uq_sale_events_sale_event_no"),
    )

    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    event_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    event_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class SalePayment(PKMixin, OfBranchMixin, Base):
    __tablename__ = "sale_payments"
    __table_args__ = (
        CheckConstraint("kind IN ('payment', 'refund', 'payout', 'paid_back')", name="kind_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("event_id", "mode", name="uq_sale_payments_event_mode"),
    )

    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("sale_events.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="")
    # Customer Balance rows: the customer ledger entry that spent the credit.
    ledger_entry_id: Mapped[int | None] = mapped_column(ForeignKey("customer_ledger_entries.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class OldSilverItem(PKMixin, OfBranchMixin, Base):
    __tablename__ = "old_silver_items"
    __table_args__ = (
        Index("ix_old_silver_items_branch_id_status", "branch_id", "status"),
        CheckConstraint("status IN ('received', 'cancelled', 'restocked', 'processing', 'processed', 'in_transit', 'lost')",
                        name="status_valid"),
        CheckConstraint("gross_wt > 0 AND less_wt >= 0 AND net_wt > 0 AND rate_per_g > 0 AND value >= 0",
                        name="amounts_valid"),
        CheckConstraint("purity_pct > 0 AND purity_pct <= 100", name="purity_range"),
        CheckConstraint("(own_product AND product_id IS NOT NULL AND source_sale_item_id IS NOT NULL "
                        "AND source_value IS NOT NULL) OR (NOT own_product AND product_id IS NULL "
                        "AND source_sale_item_id IS NULL AND status <> 'restocked')", name="own_product_source"),
        UniqueConstraint("sale_id", "line_no", name="uq_old_silver_items_sale_line"),
        # A sale line is taken back at most once while that exchange stands (ERP-DEV-075).
        Index("uq_old_silver_items_restocked_source", "source_sale_item_id", unique=True,
              sqlite_where=text("status = 'restocked'"), postgresql_where=text("status = 'restocked'")),
    )

    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False, index=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("product_categories.id"), nullable=True)
    category_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    subcategory_id: Mapped[int | None] = mapped_column(ForeignKey("product_subcategories.id"), nullable=True)
    subcategory_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    gross_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False)
    less_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False, default=_ZERO)
    net_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False)
    purity_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    rate_per_g: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    pure_wt: Mapped[Decimal] = mapped_column(_WT, nullable=False)
    value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=OS_RECEIVED, index=True)
    # ERP-DEV-075 own-product exchange: the shop's piece (back in stock on the exchange bill),
    # the sale line it was sold on, and that line's Original Net Sale Value (after discount,
    # without GST). Value = source_value x purity / 100; rate_per_g = source_value / net_wt.
    own_product: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=sa_false())
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    source_sale_item_id: Mapped[int | None] = mapped_column(ForeignKey("sale_items.id"), nullable=True, index=True)
    source_value: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), onupdate=func.now(), nullable=False)

    sale: Mapped[Sale] = relationship(back_populates="old_silver")
    product: Mapped["Product | None"] = relationship("Product", lazy="selectin")  # noqa: F821

    @property
    def tag_number(self) -> str:
        return self.product.tag_number if self.own_product and self.product is not None else ""
