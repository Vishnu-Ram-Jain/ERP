"""Purchase Return (owner-approved design 2026-12-16): goods sent back to the dealer.

Four tables:

* ``purchase_return_batches`` — one row per submission (the Idempotency-Key and the request
  hash); groups the per-dealer returns of one submission for Print All.
* ``purchase_returns`` — one return (one Purchase Return Note) per dealer: settlement method,
  totals, the agreed financial amount, the ledger effect, how much reduced the source
  purchases and how much the dealer now owes on the note, what Dealer Transaction Receives
  have settled of it, the balance before / after and a frozen copy of the dealer details.
* ``purchase_return_items`` — what one VERSION of a return contains. ``tagged``: one
  inventory piece (``product_id``); ``untagged``: a quantity / weight of a purchase line that
  was never tagged (no product, no Tag Number). Each row keeps a copy of the purchase-line and
  piece details at the time of saving and its own share of the settlement. Rows of earlier
  versions are kept; ``is_current`` marks the rows of the current version of an ACTIVE return
  (a partial unique index stops one piece being on two active returns).
* ``purchase_return_applications`` — where one version's debit went: ``purchase`` = it
  reduced what is still open on the item's own purchase; ``return`` = the rest, which the
  dealer now owes the shop on this note (settled by a Dealer Transaction Receive). Every row
  posts one dealer-ledger entry (``source_type 'purchase_return'``); the rows of a version add
  up exactly to that version's ledger value and metal.

Amounts on the applications and items are positive; the ledger entries carry the sign
(Debit, -). Nothing is ever deleted: an edit is a new version (reversals + new entries), a
cancellation reverses the open entries.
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

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.dealers.models import Dealer

_MONEY = Numeric(14, 2)
_METAL = Numeric(12, 3)
_ZERO = Decimal("0")

ACTIVE = "active"
CANCELLED = "cancelled"

GROSS = "gross"            # Gross Weight treated as pure metal (owner rule)
PURE = "pure"              # actual Pure Weight
VALUE = "value"            # agreed financial amount (default: original Purchase Value)
METAL_VALUE = "metal_value"  # Gross or Pure weight + an agreed financial amount (default: MC)
METHODS = (GROSS, PURE, VALUE, METAL_VALUE)
BASES = (GROSS, PURE)

TAGGED = "tagged"
UNTAGGED = "untagged"

TARGET_PURCHASE = "purchase"   # reduced what is open on the item's own purchase
TARGET_RETURN = "return"       # owed by the dealer on the note


class PurchaseReturnBatch(PKMixin, Base):
    __tablename__ = "purchase_return_batches"

    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class PurchaseReturn(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "purchase_returns"
    __table_args__ = (
        Index("ix_purchase_returns_branch_id_return_date", "branch_id", "return_date"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("method IN ('gross', 'pure', 'value', 'metal_value')", name="method_valid"),
        CheckConstraint("(method = 'metal_value' AND metal_basis IS NOT NULL AND metal_basis IN ('gross', 'pure')) OR "
                        "(method <> 'metal_value' AND metal_basis IS NULL)", name="basis_matches_method"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("applied_value >= 0 AND applied_metal >= 0 AND due_value >= 0 AND due_metal >= 0 "
                        "AND dealer_settled_value >= 0 AND dealer_settled_metal >= 0", name="amounts_not_negative"),
        CheckConstraint("dealer_settled_value <= due_value AND dealer_settled_metal <= due_metal",
                        name="settled_within_due"),
    )

    return_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("purchase_return_batches.id"), nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    dealer_id: Mapped[int] = mapped_column(ForeignKey("dealers.id"), nullable=False, index=True)
    return_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=ACTIVE, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    method: Mapped[str] = mapped_column(String(12), nullable=False)
    metal_basis: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Totals of the current version's items.
    total_pcs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gross_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    net_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    pure_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    purchase_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)   # original cost
    mc_total: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    # Financial amount (Value and Metal + Value): the default and the agreed amount.
    default_amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    settle_amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    amount_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    settle_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    # Ledger effect of the current version (signed: Debit = negative) and where it went.
    ledger_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    ledger_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    applied_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    applied_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    due_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    due_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    # Maintained from the active Dealer Transaction allocations against the note.
    dealer_settled_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    dealer_settled_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO, server_default="0")
    # Dealer balance just before and after the current version (signed, + Cr / - Dr).
    balance_before_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    balance_before_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    balance_after_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    balance_after_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    # Frozen copy of the dealer's details when saved (the note never changes with the master).
    document: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    cancel_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)

    dealer: Mapped[Dealer] = relationship(lazy="joined")


class PurchaseReturnItem(PKMixin, Base):
    __tablename__ = "purchase_return_items"
    __table_args__ = (
        CheckConstraint("kind IN ('tagged', 'untagged')", name="kind_valid"),
        CheckConstraint("(kind = 'tagged' AND product_id IS NOT NULL AND qty = 1) OR "
                        "(kind = 'untagged' AND product_id IS NULL AND qty >= 1)", name="kind_matches_source"),
        CheckConstraint("gross_wt >= 0 AND net_wt >= 0 AND pure_wt >= 0 AND mc_amount >= 0 AND settle_value >= 0 "
                        "AND debit_value >= 0 AND debit_metal >= 0", name="amounts_not_negative"),
        Index("ix_purchase_return_items_return_version", "return_id", "version"),
        # One inventory piece on at most one ACTIVE return (current version).
        Index("uq_purchase_return_items_current_product", "product_id", unique=True,
              sqlite_where=text("is_current = 1 AND product_id IS NOT NULL"),
              postgresql_where=text("is_current AND product_id IS NOT NULL")),
    )

    return_id: Mapped[int] = mapped_column(ForeignKey("purchase_returns.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    purchase_id: Mapped[int] = mapped_column(ForeignKey("purchases.id"), nullable=False, index=True)
    purchase_item_id: Mapped[int] = mapped_column(ForeignKey("purchase_items.id"), nullable=False, index=True)
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Untagged returns: their place in the line's cost sequence (after this asset id).
    seq_after_product_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weighted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Current physical figures (D1) and the original acquisition cost.
    gross_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    net_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    pure_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    mc_amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    purchase_value: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)   # NULL = Not Available
    # Untagged closing return whose exact remainder could not be used (reported, never hidden).
    cost_discrepancy: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    # This item's share of the settlement.
    settle_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    debit_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    debit_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    # Copy of the purchase-line and piece details shown on the note (tag, receipt, date,
    # category, subcategory, purity, rate, piece rate, wastage, MC and their types).
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)


class PurchaseReturnApplication(PKMixin, Base):
    __tablename__ = "purchase_return_applications"
    __table_args__ = (
        CheckConstraint("target IN ('purchase', 'return')", name="target_valid"),
        CheckConstraint("(target = 'purchase' AND purchase_id IS NOT NULL) OR "
                        "(target = 'return' AND purchase_id IS NULL)", name="target_matches_source"),
        CheckConstraint("value >= 0 AND metal >= 0", name="amounts_not_negative"),
        Index("ix_purchase_return_applications_return_version", "return_id", "version"),
    )

    return_id: Mapped[int] = mapped_column(ForeignKey("purchase_returns.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    target: Mapped[str] = mapped_column(String(10), nullable=False)
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"), nullable=True, index=True)
    value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    ledger_entry_id: Mapped[int | None] = mapped_column(ForeignKey("dealer_ledger_entries.id"), nullable=True)
    # GST Phase 2: this row is the GST of the dealer's credit note, not goods. It counts while that note is active.
    credit_note_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_return_credit_notes.id"), nullable=True, index=True)
