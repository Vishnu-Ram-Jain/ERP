"""Who this instance is, and the last number of every kind of record (database design version 2, owner 2026-12-28).

An instance is a complete ERP of its own with its own database (Main, Secondary). Its letter and its range of Tag
Numbers are written once, when it is set up; the database refuses any later change.
"""
import datetime as dt

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin
from app.core.database import Base
from app.modules.gst.triggers import changed, protect

ALL_YEARS = "ALL"                          # the year of a series that never starts again
SALE, PURCHASE, DEALER_TXN, PURCHASE_RETURN = "sale", "purchase", "dealer_transaction", "purchase_return"
ORDER, EXPENSE, MELTING, OLD_SILVER = "order", "expense", "melting", "old_silver_receipt"
CREDIT_NOTE, DEBIT_NOTE, METAL_INVOICE = "credit_note", "debit_note", "metal_invoice"
PAYMENT_VOUCHER, SELF_INVOICE = "payment_voucher", "self_invoice"
STOCK_TRANSFER, CASH_TRANSFER = "stock_transfer", "cash_transfer"
SCHEME_RECEIPT, SCHEME_PAYOUT = "scheme_receipt", "scheme_payout"
CUSTOMER, DEALER, EMPLOYEE, COUPON_LOT = "customer", "dealer", "employee", "coupon_lot"
KINDS = (SALE, PURCHASE, DEALER_TXN, PURCHASE_RETURN, ORDER, EXPENSE, MELTING, OLD_SILVER, CREDIT_NOTE, DEBIT_NOTE,
         METAL_INVOICE, PAYMENT_VOUCHER, SELF_INVOICE, STOCK_TRANSFER, CASH_TRANSFER, SCHEME_RECEIPT, SCHEME_PAYOUT,
         CUSTOMER, DEALER, EMPLOYEE, COUPON_LOT)
LETTERS = ("", "B", "C", "D")              # Main has none; O + S would look like an Old Silver Receipt


def _in(column: str, values) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class InstanceIdentity(PKMixin, Base):
    """One row (id 1): this instance. Written once by the setup or, for the first database, by the migration."""

    __tablename__ = "instance_identity"
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint(_in("letter", LETTERS), name="letter_valid"),
        CheckConstraint("tag_first >= 1000000 AND tag_last > tag_first AND tag_last <= 9999999", name="tag_range"),
        UniqueConstraint("instance_uid"),
    )

    instance_uid: Mapped[str] = mapped_column(String(36), nullable=False)
    letter: Mapped[str] = mapped_column(String(1), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    tag_first: Mapped[int] = mapped_column(Integer, nullable=False)
    tag_last: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class NumberSeries(PKMixin, Base):
    """The last number of one kind, for one branch (``scope`` = the branch) or the whole instance (``scope`` 0), in one
    financial year. ``scope`` is never empty: empty values would not count as equal in the unique rule."""

    __tablename__ = "number_series"
    __table_args__ = (
        CheckConstraint(_in("kind", KINDS), name="kind_valid"),
        CheckConstraint("(branch_id IS NULL AND scope = 0) OR (branch_id IS NOT NULL AND scope = branch_id)", name="scope_valid"),
        CheckConstraint("last_no >= 0", name="last_no_not_negative"),
        UniqueConstraint("kind", "scope", "fy"),
    )

    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id"))
    scope: Mapped[int] = mapped_column(Integer, nullable=False)
    fy: Mapped[str] = mapped_column(String(4), nullable=False)
    last_no: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("instance_identity", "fixed", None, "The identity of this instance cannot be changed"),
    ("number_series", "forward", "NEW.last_no < OLD.last_no OR " + changed("kind", "branch_id", "scope", "fy"),
     "A number is never used again"),
    ("tag_number_counter", "forward", "NEW.next_value < OLD.next_value OR " + changed("first_value", "last_value"),
     "A Tag Number is never used again, and the range of this instance cannot be changed"),
)
NO_DELETE = ("instance_identity", "number_series", "tag_number_counter")       # the last one: app/modules/inventory/models.py

protect((InstanceIdentity, NumberSeries), REFUSED_UPDATES, (), NO_DELETE)
