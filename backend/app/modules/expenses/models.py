"""Expenses (owner 2026-12-18, Reporting and Expenses Phase 1).

* ``expense_categories`` / ``expense_subcategories``: the configuration (never deleted; an
  unused or old entry is deactivated so earlier expenses keep it).
* ``expenses``: one operating expense, positive and fully paid when entered. An edit raises
  ``version``; a cancellation keeps the row (status ``cancelled``). Both need a reason and are
  audited. Purchases, dealer settlements and customer refunds are never entered here.
* ``expense_payments``: the money of each version by mode; the payments of the current version
  add up exactly to the amount.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, OfBranchMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base

ACTIVE = "active"
CANCELLED = "cancelled"
_MONEY = Numeric(14, 2)


class ExpenseCategory(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "expense_categories"

    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ExpenseSubcategory(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "expense_subcategories"
    __table_args__ = (UniqueConstraint("category_id", "name", name="uq_expense_subcategories_category_name"),)

    category_id: Mapped[int] = mapped_column(ForeignKey("expense_categories.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    category: Mapped[ExpenseCategory] = relationship(lazy="joined")


class Expense(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "expenses"
    __table_args__ = (
        Index("ix_expenses_branch_id_expense_date", "branch_id", "expense_date"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    expense_no: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    expense_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    category_id: Mapped[int] = mapped_column(ForeignKey("expense_categories.id"), nullable=False, index=True)
    subcategory_id: Mapped[int | None] = mapped_column(ForeignKey("expense_subcategories.id"), nullable=True,
                                                       index=True)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    paid_to: Mapped[str] = mapped_column(String(150), default="", server_default="")
    description: Mapped[str] = mapped_column(Text, default="", server_default="")
    bill_no: Mapped[str] = mapped_column(String(60), default="", server_default="")   # the supplier's bill
    attachment_path: Mapped[str] = mapped_column(String(255), default="", server_default="")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default=ACTIVE, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")

    category: Mapped[ExpenseCategory] = relationship(lazy="joined")
    subcategory: Mapped[ExpenseSubcategory | None] = relationship(lazy="joined")


class ExpensePayment(PKMixin, OfBranchMixin, Base):
    __tablename__ = "expense_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        UniqueConstraint("expense_id", "version", "mode", name="uq_expense_payments_version_mode"),
    )

    expense_id: Mapped[int] = mapped_column(ForeignKey("expenses.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="")
