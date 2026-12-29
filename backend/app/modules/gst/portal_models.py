"""What the GST portal shows and what was paid there (GST Phase 2, batch 4; section 12 of the design).

Both are typed by the Admin: the ERP is not connected to the portal and never pays. ``portal.py`` is the only writer.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import OfBranchMixin, PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.triggers import changed, protect

_MONEY = Numeric(14, 2)
_ZERO = Decimal("0")
# gst_portal_balances.ledger: Electronic Credit Ledger, Electronic Cash Ledger (tax only), the statement of credit given back
# and claimed again, and the statement of reverse charge tax and its credit.
CREDIT, CASH, RECLAIM, REVERSE_CHARGE = "credit", "cash", "reclaim", "reverse_charge"
LEDGERS = (CREDIT, CASH, RECLAIM, REVERSE_CHARGE)
OPENING, CLOSING = "opening", "closing"
CURRENT, REPLACED = "current", "replaced"
ACTIVE, CANCELLED = "active", "cancelled"


class GstPortalBalance(PKMixin, Base):
    """A balance of one month as the portal shows it. A corrected figure is a new version; the earlier one stays."""

    __tablename__ = "gst_portal_balances"
    __table_args__ = (
        CheckConstraint("ledger IN ('credit', 'cash', 'reclaim', 'reverse_charge')", name="ledger_valid"),
        CheckConstraint("kind IN ('opening', 'closing')", name="kind_valid"),
        CheckConstraint("status IN ('current', 'replaced')", name="status_valid"),
        CheckConstraint("length(period) = 7", name="period_length"),
        CheckConstraint("version >= 1", name="version_positive"),
        # The reverse charge statement may be below zero; the other three never are.
        CheckConstraint("ledger = 'reverse_charge' OR (cgst >= 0 AND sgst >= 0 AND igst >= 0)", name="amounts_not_negative"),
        UniqueConstraint("period", "ledger", "kind", "version"),
        Index("ux_gst_portal_balances_current", "period", "ledger", "kind", unique=True, sqlite_where=text("status = 'current'"),
              postgresql_where=text("status = 'current'")),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    ledger: Mapped[str] = mapped_column(String(14), nullable=False)
    kind: Mapped[str] = mapped_column(String(7), nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    status: Mapped[str] = mapped_column(String(8), default=CURRENT, server_default=CURRENT, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)


class GstPayment(PKMixin, OfBranchMixin, Base):
    """Money that left the shop for GST: one challan. The Day Book shows it once. Using a balance that is already on the
    portal is not a payment and is never entered here."""

    __tablename__ = "gst_payments"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("length(period) = 7", name="period_length"),
        CheckConstraint("cgst >= 0 AND sgst >= 0 AND igst >= 0 AND interest >= 0 AND late_fee >= 0", name="amounts_not_negative"),
        CheckConstraint("cgst + sgst + igst + interest + late_fee > 0", name="total_above_zero"),
        CheckConstraint("(status = 'cancelled') = (trim(cancel_reason) <> '')", name="cancel_reason_given"),
        UniqueConstraint("idempotency_key"),
        Index("ix_gst_payments_paid_on", "paid_on"),
        Index("ix_gst_payments_period", "period"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    paid_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    interest: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    late_fee: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    reference: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=ACTIVE, server_default=ACTIVE, nullable=False)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)

    @property
    def total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst + self.interest + self.late_fee


# What the database itself refuses. The migration carries its own copy; a test compares the two.
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_portal_balances", "fixed",
     changed("period", "ledger", "kind", "cgst", "sgst", "igst", "version", "reason", "created_at", "created_by")
     + " OR (OLD.status = 'replaced' AND NEW.status <> 'replaced')", "A portal balance cannot be changed: enter the new figure"),
    ("gst_payments", "fixed",
     changed("period", "paid_on", "cgst", "sgst", "igst", "interest", "late_fee", "mode", "reference", "idempotency_key", "request_hash",
             "created_at", "created_by") + " OR (OLD.status = 'cancelled' AND (" + changed("status", "cancel_reason") + "))",
     "A GST payment cannot be changed: cancel it and enter it again"),
)
NO_DELETE = ("gst_portal_balances", "gst_payments")
protect((GstPortalBalance, GstPayment), REFUSED_UPDATES, (), NO_DELETE)
