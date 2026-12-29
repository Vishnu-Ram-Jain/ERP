"""Tax master — the GST tax rows an HSN code can point to.

Each row is a named GST component (e.g. "IGST - 3 (Expense)") carrying its
component type (IGST / SGST / CGST), rate (%) and a purpose label.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import Boolean, Date, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class Tax(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "taxes"

    label: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    tax_type: Mapped[str] = mapped_column(String(10), default="")  # IGST / SGST / CGST
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    purpose: Mapped[str] = mapped_column(String(80), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # GST Phase 1A: the dates the row applies to (empty = always) and why it was switched off.
    valid_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
