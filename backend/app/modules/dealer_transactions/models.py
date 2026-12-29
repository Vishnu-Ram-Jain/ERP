"""Dealer Transactions (ERP-DEV-034): settlements of a dealer's outstanding balance.

Three tables (owner-approved design, docs/proposals/DEALER_TRANSACTIONS_DESIGN.md):

* ``dealer_transactions`` — one row per transaction (the header). Its Transaction ID is
  issued on save and never changes; a cancelled transaction keeps it.
* ``dealer_transaction_allocations`` — what one VERSION of a transaction settles, per
  liability (the dealer's opening balance or one posted Credit purchase). Rows of earlier
  versions are kept as history; only the rows of the header's current version count, and
  only while the header is active.
* ``dealer_transaction_exchanges`` — the money and metal that actually changed hands in
  one version (money rows per payment mode; metal rows with gross, purity and pure weight).

The ledger itself is ``dealer_ledger_entries`` (append-only, unchanged): every allocation
posts one entry with ``source_type = "dealer_txn"``; an amendment or a cancellation appends
reversals, never rewrites.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, OfBranchMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.dealers.models import Dealer

_MONEY = Numeric(14, 2)
_METAL = Numeric(12, 3)
_RATE = Numeric(12, 2)
_ZERO = Decimal("0")

PAY = "pay"            # the shop pays money / gives metal: settles Credit (+) balances
RECEIVE = "receive"    # the shop receives money / metal: settles Debit (-) balances
# Set-off (GST Phase 2, owner decision 4): what the shop owes against what the dealer owes. Nothing changes hands and the
# dealer's total stays the same, so every row carries its own ``side``.
ADJUST = "adjust"
DIRECTIONS = (PAY, RECEIVE, ADJUST)
CREDIT_SIDE, DEBIT_SIDE = "credit", "debit"
ACTIVE = "active"
CANCELLED = "cancelled"
OPENING = "opening"
PURCHASE = "purchase"
SALE = "sale"          # a dealer sale bill (Stage 5, ERP-DEV-042): Receive only
PURCHASE_RETURN = "purchase_return"   # what a Purchase Return Note leaves owed by the dealer: Receive only
METAL_GST = "metal_gst"     # GST on silver that was more than the money open on the rows it settled (Phase 1B)
SALE_CREDIT = "sale_credit"   # credit a dealer sale bill left the dealer (cancelled / exchange excess): Pay only
MONEY = "money"
METAL = "metal"


class DealerTransaction(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, OfBranchMixin, Base):
    __tablename__ = "dealer_transactions"
    __table_args__ = (
        CheckConstraint("direction IN ('pay', 'receive', 'adjust')", name="direction_valid"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("conversion_rate IS NULL OR conversion_rate > 0", name="rate_positive"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    txn_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    dealer_id: Mapped[int] = mapped_column(ForeignKey("dealers.id"), nullable=False, index=True)
    txn_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=ACTIVE, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # Rupees per ledger (pure) gram used by the current version's conversions (D-B: the
    # 99.9 rate applied as it is). Stored; never recalculated.
    conversion_rate: Mapped[Decimal | None] = mapped_column(_RATE, nullable=True)
    remark: Mapped[str] = mapped_column(Text, default="", server_default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # GST Phase 1B: "silver settlement as two sales" as it was when saved; empty = before the GST register.
    metal_two_supply: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    dealer: Mapped[Dealer] = relationship(lazy="joined")


class DealerTransactionAllocation(PKMixin, Base):
    __tablename__ = "dealer_transaction_allocations"
    __table_args__ = (
        CheckConstraint("target IN ('opening', 'purchase', 'sale', 'purchase_return', 'sale_credit', 'metal_gst')",
                        name="target_valid"),
        CheckConstraint(
            "(target = 'opening' AND purchase_id IS NULL AND sale_id IS NULL AND purchase_return_id IS NULL "
            "AND gst_txn_id IS NULL) OR "
            "(target IN ('sale', 'sale_credit') AND sale_id IS NOT NULL AND purchase_id IS NULL "
            "AND purchase_return_id IS NULL AND gst_txn_id IS NULL) OR "
            "(target = 'purchase' AND purchase_id IS NOT NULL AND sale_id IS NULL AND purchase_return_id IS NULL "
            "AND gst_txn_id IS NULL) OR "
            "(target = 'purchase_return' AND purchase_return_id IS NOT NULL AND purchase_id IS NULL "
            "AND sale_id IS NULL AND gst_txn_id IS NULL) OR "
            "(target = 'metal_gst' AND gst_txn_id IS NOT NULL AND purchase_id IS NULL AND sale_id IS NULL "
            "AND purchase_return_id IS NULL)",
            name="target_matches_source"),
        CheckConstraint("value_by_money >= 0 AND value_by_metal >= 0 AND metal_by_metal >= 0 "
                        "AND metal_by_money >= 0 AND value_by_gst >= 0", name="amounts_not_negative"),
        CheckConstraint("side IN ('credit', 'debit')", name="side_valid"),
        Index("ix_dealer_transaction_allocations_txn_version", "transaction_id", "version"),
    )

    transaction_id: Mapped[int] = mapped_column(ForeignKey("dealer_transactions.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    target: Mapped[str] = mapped_column(String(20), nullable=False)
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"), nullable=True, index=True)
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"), nullable=True, index=True)   # Stage 5
    purchase_return_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_returns.id"), nullable=True,
                                                           index=True)   # Purchase Return (2026-12-16)
    value_by_money: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)   # Rs settled with money
    value_by_metal: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)   # Rs settled with metal
    metal_by_metal: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)   # g settled with metal
    metal_by_money: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)   # g settled with money
    # GST Phase 1B: the part of the silver's GST used on this row (it has one ledger line of its own), and the silver
    # entry whose open GST this row settles.
    value_by_gst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    gst_txn_id: Mapped[int | None] = mapped_column(ForeignKey("dealer_transactions.id"), nullable=True, index=True)
    conversion_rate: Mapped[Decimal | None] = mapped_column(_RATE, nullable=True)
    side: Mapped[str | None] = mapped_column(String(6), nullable=True)      # Adjust only: the balance this row settles
    ledger_entry_id: Mapped[int | None] = mapped_column(ForeignKey("dealer_ledger_entries.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class DealerTransactionExchange(PKMixin, Base):
    __tablename__ = "dealer_transaction_exchanges"
    __table_args__ = (
        CheckConstraint("kind IN ('money', 'metal')", name="kind_valid"),
        CheckConstraint("amount >= 0 AND gross_wt >= 0 AND pure_wt >= 0", name="amounts_not_negative"),
        CheckConstraint("purity_pct >= 0 AND purity_pct <= 100", name="purity_range"),
        Index("ix_dealer_transaction_exchanges_txn_version", "transaction_id", "version"),
    )

    transaction_id: Mapped[int] = mapped_column(ForeignKey("dealer_transactions.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    mode: Mapped[str] = mapped_column(String(30), nullable=False, default="", server_default="")
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    reference: Mapped[str] = mapped_column(String(60), nullable=False, default="", server_default="")
    gross_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    purity_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False, default=_ZERO)
    pure_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
