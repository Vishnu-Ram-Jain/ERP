"""Shop Metal Stock (ERP-DEV-087, owner-approved 2026-12-17).

The shop's own pure silver (100 % equivalent, grams): one common balance, no batches or FIFO.

* ``shop_metal_stock`` — one row. ``activated_at``: when tracking started (the upgrade).
  Dealer Transactions created before it are historical and never move metal, also when
  they are later edited or cancelled. ``balance`` is the sum of the movements, kept with
  them under this row's lock (the lock target of every movement), never negative.
* ``shop_metal_movements`` — append-only. Signed pure grams (+ in, - out) with the actual
  gross weight and purity when known. Sources: ``opening`` (once, Admin), ``adjustment``
  (Admin, reason required), ``melting`` (recovered pure of a processed Melting entry) and
  ``dealer_transaction`` (metal physically paid to / received from a dealer; never a cash
  conversion), ``transfer_out`` / ``transfer_in`` (sent to or received from another branch; app/modules/transfers). A correction or cancellation never edits a row: it adds a reversal
  (``reverses_id``) and, for an edit, the new movements.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import OfBranchMixin, PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base

_METAL = Numeric(12, 3)
_ZERO = Decimal("0")

OPENING = "opening"
ADJUSTMENT = "adjustment"
MELTING = "melting"
DEALER_TRANSACTION = "dealer_transaction"
TRANSFER_OUT = "transfer_out"
TRANSFER_IN = "transfer_in"
SOURCES = (OPENING, ADJUSTMENT, MELTING, DEALER_TRANSACTION, TRANSFER_OUT, TRANSFER_IN)


class ShopMetalStock(PKMixin, OfBranchMixin, Base):
    __tablename__ = "shop_metal_stock"
    __table_args__ = (UniqueConstraint("branch_id"), CheckConstraint("balance >= 0", name="balance_not_negative"),)

    activated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    balance: Mapped[Decimal] = mapped_column(_METAL, nullable=False, default=_ZERO, server_default="0")
    updated_at: Mapped[dt.datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), onupdate=func.now(), nullable=False)


class ShopMetalMovement(PKMixin, OfBranchMixin, Base):
    __tablename__ = "shop_metal_movements"
    __table_args__ = (
        Index("ix_shop_metal_movements_branch_id_movement_date", "branch_id", "movement_date"),
        CheckConstraint("source_type IN ('opening', 'adjustment', 'melting', 'dealer_transaction', 'transfer_out', 'transfer_in')",
                        name="source_valid"),
        CheckConstraint("pure_wt <> 0", name="pure_not_zero"),
        CheckConstraint("balance_after >= 0", name="balance_not_negative"),
    )

    movement_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    source_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference: Mapped[str] = mapped_column(String(40), nullable=False, default="", server_default="")
    pure_wt: Mapped[Decimal] = mapped_column(_METAL, nullable=False)          # signed: + in, - out
    gross_wt: Mapped[Decimal | None] = mapped_column(_METAL, nullable=True)   # actual physical weight
    purity_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    balance_after: Mapped[Decimal] = mapped_column(_METAL, nullable=False)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("shop_metal_movements.id"), nullable=True,
                                                    unique=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
