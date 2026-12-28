"""Cash Transfer and Cash Book (ERP-DEV-099, database design version 2).

* ``CashTransfer`` / ``CashTransferEvent``: money on its way from one branch to another, and each step of it.
* ``CashCount``: what was counted in the drawer of a branch in the evening, and what the ERP showed at that moment.
* ``CashBookEntry``: cash that no other screen records (opening cash, bank, the owner's money, an accepted difference). All
  other cash is read from the payments themselves, so nothing is entered twice.

Steps and counts are only added. A cash book entry is corrected by a reversal and a new entry.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, false, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.document_models import _in
from app.modules.gst.triggers import changed, protect

_MONEY = Numeric(14, 2)
_ZERO = Decimal("0")

IN_TRANSIT, COMING_BACK, COMPLETED = "in_transit", "coming_back", "completed"
SENT, RECEIVED, CALLED_BACK, RETURNED, DIFFERENCE, DIFFERENCE_REVERSED = (
    "sent", "received", "called_back", "returned", "difference", "difference_reversed")
OPENING, DEPOSIT, WITHDRAWAL, OWNER_IN, OWNER_OUT, COUNT_DIFFERENCE = (
    "opening", "bank_deposit", "bank_withdrawal", "owner_in", "owner_out", "count_difference")
KINDS = (OPENING, DEPOSIT, WITHDRAWAL, OWNER_IN, OWNER_OUT, COUNT_DIFFERENCE)

_LEFT = "round(amount - received_amount - returned_amount - difference_amount, 2)"


class CashTransfer(PKMixin, TimestampMixin, Base):
    __tablename__ = "cash_transfers"
    __table_args__ = (
        CheckConstraint("from_branch_id <> to_branch_id", name="branches_differ"),
        CheckConstraint(_in("status", (IN_TRANSIT, COMING_BACK, COMPLETED)), name="status_valid"),
        CheckConstraint("amount > 0 AND received_amount >= 0 AND returned_amount >= 0 AND difference_amount >= 0", name="amounts_valid"),
        CheckConstraint(f"{_LEFT} >= 0", name="never_more_than_sent"),
        CheckConstraint(f"(status = 'completed') = ({_LEFT} = 0)", name="completed_when_nothing_left"),
        CheckConstraint("version >= 1", name="version_valid"),
        Index("ix_cash_transfers_from_branch_id_transfer_date", "from_branch_id", "transfer_date"),
        Index("ix_cash_transfers_to_branch_id_transfer_date", "to_branch_id", "transfer_date"),
    )

    transfer_no: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    from_branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    to_branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    transfer_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    method: Mapped[str] = mapped_column(String(30), nullable=False)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    received_amount: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    returned_amount: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    difference_amount: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    remark: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class CashTransferEvent(PKMixin, Base):
    __tablename__ = "cash_transfer_events"
    __table_args__ = (
        UniqueConstraint("transfer_id", "event_no", name="uq_cash_transfer_events_transfer_id_event_no"),
        CheckConstraint(_in("kind", (SENT, RECEIVED, CALLED_BACK, RETURNED, DIFFERENCE, DIFFERENCE_REVERSED)), name="kind_valid"),
        CheckConstraint("amount >= 0 AND (kind = 'called_back' OR amount > 0)", name="amount_valid"),
        CheckConstraint("(kind = 'difference_reversed') = (reverses_id IS NOT NULL)", name="reversal_named"),
        CheckConstraint("kind NOT IN ('difference', 'difference_reversed', 'called_back') OR trim(reason) <> ''", name="reason_given"),
        Index("ix_cash_transfer_events_branch_id_event_date", "branch_id", "event_date"),
    )

    transfer_id: Mapped[int] = mapped_column(ForeignKey("cash_transfers.id"), nullable=False)
    event_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    event_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("cash_transfer_events.id"), unique=True, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="", nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class CashCount(PKMixin, Base):
    __tablename__ = "cash_counts"
    __table_args__ = (
        UniqueConstraint("branch_id", "count_date", "count_no", name="uq_cash_counts_branch_id_count_date_count_no"),
        CheckConstraint("counted >= 0 AND count_no >= 1", name="counted_valid"),
        CheckConstraint("round(counted - expected - difference, 2) = 0", name="difference_exact"),
        CheckConstraint("difference = 0 OR trim(reason) <> ''", name="reason_given"),
    )

    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    count_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    count_no: Mapped[int] = mapped_column(Integer, nullable=False)
    expected: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    counted: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    difference: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


class CashBookEntry(PKMixin, Base):
    __tablename__ = "cash_book_entries"
    __table_args__ = (
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint("reverses_id IS NOT NULL OR (kind = 'opening' AND amount >= 0) OR "
                        "(kind IN ('bank_withdrawal', 'owner_in') AND amount > 0) OR "
                        "(kind IN ('bank_deposit', 'owner_out') AND amount < 0) OR (kind = 'count_difference' AND amount <> 0)",
                        name="sign_fits_kind"),
        CheckConstraint("(kind = 'count_difference') = (count_id IS NOT NULL)", name="count_named"),
        CheckConstraint("(kind <> 'count_difference' AND reverses_id IS NULL) OR trim(reason) <> ''", name="reason_given"),
        CheckConstraint("reverses_id IS NULL OR NOT is_reversed", name="reversal_stays"),
        # One valid opening for each branch, one valid adjustment for each count.
        Index("uq_cash_book_entries_opening", "branch_id", unique=True,
              sqlite_where=text("kind = 'opening' AND reverses_id IS NULL AND is_reversed = 0"),
              postgresql_where=text("kind = 'opening' AND reverses_id IS NULL AND NOT is_reversed")),
        Index("uq_cash_book_entries_count", "count_id", unique=True,
              sqlite_where=text("reverses_id IS NULL AND is_reversed = 0"),
              postgresql_where=text("reverses_id IS NULL AND NOT is_reversed")),
        Index("ix_cash_book_entries_branch_id_entry_date", "branch_id", "entry_date"),
    )

    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)            # + into the drawer, - out of it
    count_id: Mapped[int | None] = mapped_column(ForeignKey("cash_counts.id"), nullable=True)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("cash_book_entries.id"), unique=True, nullable=True)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)


REFUSED_UPDATES = (
    ("cash_transfers", "sent_fixed", changed("transfer_no", "from_branch_id", "to_branch_id", "transfer_date", "amount", "method", "reference"),
     "A cash transfer cannot be changed after it was sent"),
    ("cash_transfer_events", "no_update", None, "A step of a cash transfer cannot be changed"),
    ("cash_counts", "no_update", None, "A cash count cannot be changed"),
    ("cash_book_entries", "only_reversed", "NOT (NEW.is_reversed AND NOT OLD.is_reversed) OR " + changed(
        "branch_id", "entry_date", "kind", "amount", "count_id", "reference", "reason", "reverses_id", "idempotency_key", "created_at",
        "created_by"), "A cash book entry cannot be changed. Reverse it and enter it again"),
)
NO_DELETE = ("cash_transfers", "cash_transfer_events", "cash_counts", "cash_book_entries")
protect((CashTransfer, CashTransferEvent, CashCount, CashBookEntry), REFUSED_UPDATES, (), NO_DELETE)
