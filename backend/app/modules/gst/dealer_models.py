"""GST Phase 1B, batch 2: GST on silver given to or received from a dealer, the credit notes of dealers for returned
goods, and the gift items (docs/proposals/GST_PHASE_1B.md sections 4.10, 4.11 and 4.13).

``dealer_transaction_gst`` is the tax record of one version of a Dealer Transaction that moved silver. The silver, its
settlement and its stock movement stay in the Dealer Transaction; the only entry made for this record is one dealer
ledger line for the GST. Phase 2 may mark the GST of silver received as claimed or not; it posts nothing again.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text, true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.triggers import changed, protect

_MONEY = Numeric(14, 2)
_RATE = Numeric(6, 3)
_ZERO = Decimal("0")

GIVEN, RECEIVED = "given", "received"
NOTE_ACTIVE, NOTE_CANCELLED = "active", "cancelled"
CREDIT_NOTE, DEBIT_NOTE = "CN", "DN"


class DealerTransactionGst(PKMixin, Base):
    __tablename__ = "dealer_transaction_gst"
    __table_args__ = (
        CheckConstraint("kind IN ('given', 'received')", name="kind_valid"),
        CheckConstraint("version >= 1 AND pure_wt > 0 AND rate_per_gram > 0", name="silver_positive"),
        CheckConstraint("tax_rate >= 0 AND tax_rate <= 100", name="tax_rate_range"),
        CheckConstraint("(supply = 'intra' AND igst = 0) OR (supply = 'inter' AND cgst = 0 AND sgst = 0)",
                        name="tax_matches_supply"),
        CheckConstraint("taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0", name="amounts_not_negative"),
        CheckConstraint("round_off >= -1 AND round_off <= 1", name="round_off_small"),
        CheckConstraint("kind = 'received' OR (round_off = 0 AND supplier_invoice_no = '' AND "
                        "supplier_invoice_date IS NULL)", name="supplier_details_on_received"),
        UniqueConstraint("transaction_id", "version"),
        UniqueConstraint("ledger_entry_id"),
        Index("ix_dealer_transaction_gst_supplier_invoice_no", "supplier_invoice_no"),
    )

    transaction_id: Mapped[int] = mapped_column(ForeignKey("dealer_transactions.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False)
    pure_wt: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    rate_per_gram: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_rate: Mapped[Decimal] = mapped_column(_RATE, nullable=False)
    supply: Mapped[str] = mapped_column(String(5), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    round_off: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    supplier_invoice_no: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    supplier_invoice_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    ledger_entry_id: Mapped[int | None] = mapped_column(ForeignKey("dealer_ledger_entries.id"), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)

    @property
    def gst(self) -> Decimal:
        """What the one ledger line carries."""
        return self.cgst + self.sgst + self.igst + self.round_off


class GiftItem(PKMixin, TimestampMixin, AuditMixin, Base):
    """An article the shop buys to give away. It has no stock count."""

    __tablename__ = "gift_items"
    __table_args__ = (
        CheckConstraint("trim(name) <> ''", name="name_given"),
        CheckConstraint("gst_rate >= 0 AND gst_rate <= 100", name="gst_rate_range"),
        CheckConstraint("usual_cost IS NULL OR usual_cost >= 0", name="cost_not_negative"),
        Index("ux_gift_items_name", text("lower(name)"), unique=True),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(_RATE, nullable=False)
    usual_cost: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)


class PurchaseReturnCreditNote(PKMixin, TimestampMixin, AuditMixin, Base):
    """The dealer's own credit or debit note. For goods sent back it belongs to our Purchase Return Note, and its GST is
    taken off the dealer's account once (``purchase_returns.credit_notes``). For a changed price it belongs to the amended
    purchase and moves no money. It never moves stock, and it is cancelled, never edited."""

    __tablename__ = "purchase_return_credit_notes"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_when_cancelled"),
        CheckConstraint("trim(note_no) <> ''", name="note_no_given"),
        CheckConstraint("taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0", name="amounts_not_negative"),
        CheckConstraint("kind IN ('CN', 'DN')", name="kind_valid"),
        CheckConstraint("(purchase_return_id IS NULL) <> (purchase_id IS NULL) AND (kind = 'CN' OR purchase_id IS NOT NULL)",
                        name="one_source"),
        Index("ix_purchase_return_credit_notes_purchase_return_id", "purchase_return_id"),
        Index("ix_purchase_return_credit_notes_purchase_id", "purchase_id"),
        # The same note is entered once, on whichever return or purchase.
        Index("ux_purchase_return_credit_notes_active", "dealer_id", "kind", text("lower(note_no)"), "fy", unique=True,
              sqlite_where=text("status = 'active'"), postgresql_where=text("status = 'active'")),
    )

    kind: Mapped[str] = mapped_column(String(2), default=CREDIT_NOTE, server_default=CREDIT_NOTE, nullable=False)
    dealer_id: Mapped[int] = mapped_column(ForeignKey("dealers.id"), nullable=False)
    fy: Mapped[str] = mapped_column(String(4), nullable=False)                    # of the note's date
    purchase_return_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_returns.id"), nullable=True)
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"), nullable=True)
    note_no: Mapped[str] = mapped_column(String(60), nullable=False)
    note_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    received_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=NOTE_ACTIVE, server_default=NOTE_ACTIVE, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


# What the database itself refuses. The migration carries its own copy; a test compares the two.
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("dealer_transaction_gst", "fixed",
     changed("transaction_id", "version", "kind", "hsn_code", "pure_wt", "rate_per_gram", "tax_rate", "supply", "taxable",
             "cgst", "sgst", "igst", "round_off", "ledger_entry_id", "created_at", "created_by")
     + " OR (OLD.supplier_invoice_no <> '' AND (" + changed("supplier_invoice_no") + "))"
     + " OR (OLD.supplier_invoice_date IS NOT NULL AND (" + changed("supplier_invoice_date") + "))",
     "The GST record of a silver entry cannot be changed"),
)
NO_DELETE = ("dealer_transaction_gst",)

protect((DealerTransactionGst,), REFUSED_UPDATES, (), NO_DELETE)
