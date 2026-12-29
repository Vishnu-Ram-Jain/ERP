"""The branches of this instance, and where each employee may work (docs/INSTANCES_AND_BRANCHES.md)."""
import datetime as dt

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Integer, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class Branch(PKMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "branches"
    __table_args__ = (CheckConstraint("transit_alert_days BETWEEN 1 AND 60", name="transit_alert_days_valid"),)

    code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    number_code: Mapped[str] = mapped_column(String(2), unique=True, nullable=False)     # in its numbers; 01 is not written
    address_line1: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    address_line2: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    city: Mapped[str] = mapped_column(String(80), default="", server_default="", nullable=False)
    state: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    state_code: Mapped[str] = mapped_column(String(2), default="", server_default="", nullable=False)
    pincode: Mapped[str] = mapped_column(String(10), default="", server_default="", nullable=False)
    phone: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    email: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    opened_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    closed_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    transit_alert_days: Mapped[int] = mapped_column(Integer, default=2, server_default="2", nullable=False)


class EmployeeBranch(PKMixin, TimestampMixin, Base):
    """A branch where an employee may work. One taken away stays, with ``is_active`` = no."""

    __tablename__ = "employee_branches"
    __table_args__ = (UniqueConstraint("employee_id", "branch_id", name="uq_employee_branches_employee_branch"),)

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), nullable=False)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
