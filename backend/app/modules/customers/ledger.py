"""Customer balance ledger (Sales Stage 3, owner approval 2026-12-11).

Append-only, like the dealer ledger:

* Credit (positive) = the shop owes the customer (e.g. an exchange worth more than the
  bill, or money kept as credit when a bill is cancelled);
* Debit (negative)  = the customer owes the shop (an unpaid bill balance, or credit spent).

A customer's balance is the SUM of their entries (there are no customer opening balances in
this release). Entries are never updated or deleted: a cancellation appends a reversal of
every open entry of the bill (``reverses_id`` points at the entry it cancels out).

Each entry names its source (``source_type`` "sale", the bill id and Bill No) and the sale
event that wrote it, so a bill's own outstanding amount is always traceable; the bill also
stores its own ``amount_due`` and never depends on the running balance alone.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Index, Integer, Numeric, String, Text, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.common.money import money
from app.common.models import OfBranchMixin, PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base

_ZERO = Decimal("0")

SOURCE_SALE = "sale"
# Operations
OP_SALE_DUE = "sale_due"                # Dr: the unpaid balance of a bill
OP_EXCHANGE_CREDIT = "exchange_credit"  # Cr: exchange worth more than the bill
OP_CREDIT_USED = "credit_used"          # Dr: credit spent with the Customer Balance mode
OP_COLLECTION = "collection"            # Cr: a payment collected later (Stage 4)
OP_CANCEL_REVERSAL = "cancel_reversal"  # reversal of an open entry, by a cancellation
OP_CANCEL_CREDIT = "cancel_credit"      # Cr: money paid kept as credit at cancellation
OP_EDIT_REVERSAL = "edit_reversal"      # reversal of an open entry, by a bill edit (owner 2026-12-12)
OP_EDIT_CREDIT = "edit_credit"          # Cr: money paid above the edited bill, kept as credit
OP_ORDER_CREDIT = "order_credit"        # Cr: a Product Order advance kept as credit (2026-12-21; source "order")

OPERATION_LABELS = {
    OP_SALE_DUE: "Bill balance due",
    OP_EXCHANGE_CREDIT: "Exchange credit",
    OP_CREDIT_USED: "Customer Balance used",
    OP_COLLECTION: "Payment collected",
    OP_CANCEL_REVERSAL: "Reversed (bill cancelled)",
    OP_CANCEL_CREDIT: "Kept as credit (bill cancelled)",
    OP_EDIT_REVERSAL: "Reversed (bill edited)",
    OP_EDIT_CREDIT: "Kept as credit (bill edited)",
    OP_ORDER_CREDIT: "Order advance kept as credit",
}


class CustomerLedgerEntry(PKMixin, OfBranchMixin, Base):
    """One movement of a customer's balance. Append-only."""

    __tablename__ = "customer_ledger_entries"
    __table_args__ = (Index("ix_customer_ledger_entries_branch_id_entry_date", "branch_id", "entry_date"),)

    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    source_ref: Mapped[str] = mapped_column(String(40), default="", server_default="")
    event_id: Mapped[int | None] = mapped_column(ForeignKey("sale_events.id"), nullable=True)
    operation: Mapped[str] = mapped_column(String(20), nullable=False)
    # Signed: + Credit (shop owes customer), - Debit (customer owes shop).
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reverses_id: Mapped[int | None] = mapped_column(
        ForeignKey("customer_ledger_entries.id"), nullable=True, index=True)
    narration: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


async def balance(session: AsyncSession, customer_id: int) -> Decimal:
    """The customer's balance: + Credit (shop owes) / - Debit (customer owes)."""
    total = (await session.execute(
        select(func.coalesce(func.sum(CustomerLedgerEntry.amount), 0))
        .where(CustomerLedgerEntry.customer_id == customer_id))).scalar_one()
    return money(total)


def available_credit(bal: Decimal) -> Decimal:
    """Credit the customer can spend with the Customer Balance mode: the Cr part only."""
    return bal if bal > 0 else _ZERO


async def entries_of(session: AsyncSession, customer_id: int) -> list[CustomerLedgerEntry]:
    return list((await session.execute(
        select(CustomerLedgerEntry).where(CustomerLedgerEntry.customer_id == customer_id)
        .order_by(CustomerLedgerEntry.id))).scalars())


async def source_entries(session: AsyncSession, source_type: str, source_id: int) -> list[CustomerLedgerEntry]:
    return list((await session.execute(
        select(CustomerLedgerEntry)
        .where(CustomerLedgerEntry.source_type == source_type, CustomerLedgerEntry.source_id == source_id)
        .order_by(CustomerLedgerEntry.id))).scalars())


def open_entries(entries: list[CustomerLedgerEntry]) -> list[CustomerLedgerEntry]:
    """Entries not reversed (and not reversals themselves)."""
    reversed_ids = {e.reverses_id for e in entries if e.reverses_id is not None}
    return [e for e in entries if e.reverses_id is None and e.id not in reversed_ids]
