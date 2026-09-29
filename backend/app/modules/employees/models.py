"""Employee / HR models.

The main ``employees`` row carries Personal + Company + Residential fields.
Sensitive data lives in separate 1:1 tables so it is easy to permission-gate and
never leaks into the general employee query:
  * ``employee_bank``   -> Bank, Account Number, IFSC   (employee.bank:read)
  * ``employee_salary`` -> Salary                        (employee.salary:read)
  * ``employee_documents`` -> uploaded supporting files  (1:many)
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.branches.models import Branch
from app.modules.lookups.models import LookupItem


class Employee(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "employees"

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    # Global running sequence for generated codes (null for imported/legacy codes).
    emp_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # --- Personal ---
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    father_husband_name: Mapped[str] = mapped_column(String(120), default="")
    gender: Mapped[str] = mapped_column(String(20), default="")
    dob: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    contact_number: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    alt_mobile: Mapped[str] = mapped_column(String(20), default="")
    email: Mapped[str] = mapped_column(String(120), default="")
    secondary_email: Mapped[str] = mapped_column(String(120), default="")
    blood_group_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    emergency_contact: Mapped[str] = mapped_column(String(20), default="")
    is_department_head: Mapped[bool] = mapped_column(Boolean, default=False)

    # --- Company ---
    reports_to_id: Mapped[int | None] = mapped_column(
        ForeignKey("employees.id"), nullable=True
    )
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    default_branch_id: Mapped[int] = mapped_column(
        ForeignKey("branches.id"), nullable=False
    )
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    designation_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    work_shift_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    pf_uan_no: Mapped[str] = mapped_column(String(30), default="")
    esi_ref_no: Mapped[str] = mapped_column(String(30), default="")
    doj: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)

    # --- Residential ---
    address1: Mapped[str] = mapped_column(Text, default="")
    address2: Mapped[str] = mapped_column(Text, default="")
    pincode: Mapped[str] = mapped_column(String(10), default="")
    country: Mapped[str] = mapped_column(String(80), default="India")
    state: Mapped[str] = mapped_column(String(120), default="")
    district: Mapped[str] = mapped_column(String(120), default="")
    latitude: Mapped[str] = mapped_column(String(30), default="")
    longitude: Mapped[str] = mapped_column(String(30), default="")
    digipin: Mapped[str] = mapped_column(String(30), default="")
    is_travel_trackable: Mapped[bool] = mapped_column(Boolean, default=False)

    # --- Meta ---
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False, index=True
    )
    photo_path: Mapped[str] = mapped_column(String(255), default="")

    # --- Relationships (for label display) ---
    branch: Mapped[Branch] = relationship(
        foreign_keys=[branch_id], lazy="joined"
    )
    default_branch: Mapped[Branch] = relationship(
        foreign_keys=[default_branch_id], lazy="joined"
    )
    department: Mapped[LookupItem | None] = relationship(
        foreign_keys=[department_id], lazy="joined"
    )
    designation: Mapped[LookupItem | None] = relationship(
        foreign_keys=[designation_id], lazy="joined"
    )
    work_shift: Mapped[LookupItem | None] = relationship(
        foreign_keys=[work_shift_id], lazy="joined"
    )
    blood_group: Mapped[LookupItem | None] = relationship(
        foreign_keys=[blood_group_id], lazy="joined"
    )
    reports_to: Mapped["Employee | None"] = relationship(
        remote_side="Employee.id", foreign_keys=[reports_to_id], lazy="joined"
    )

    bank: Mapped["EmployeeBank | None"] = relationship(
        back_populates="employee",
        uselist=False,
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    salary: Mapped["EmployeeSalary | None"] = relationship(
        back_populates="employee",
        uselist=False,
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    documents: Mapped[list["EmployeeDocument"]] = relationship(
        back_populates="employee",
        lazy="selectin",
        cascade="all, delete-orphan",
    )


class EmployeeBank(PKMixin, TimestampMixin, Base):
    __tablename__ = "employee_bank"

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    bank_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    account_number: Mapped[str] = mapped_column(String(40), default="")
    ifsc_code: Mapped[str] = mapped_column(String(20), default="")

    employee: Mapped[Employee] = relationship(back_populates="bank")
    bank: Mapped[LookupItem | None] = relationship(lazy="joined")


class EmployeeSalary(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "employee_salary"

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    salary: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))

    employee: Mapped[Employee] = relationship(back_populates="salary")


class EmployeeDocument(PKMixin, TimestampMixin, Base):
    __tablename__ = "employee_documents"

    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(120), default="")
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)

    employee: Mapped[Employee] = relationship(back_populates="documents")
