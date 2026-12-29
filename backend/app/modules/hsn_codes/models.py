"""HSN Code: the row a product category and a purchase line point to.

There is one list of codes: Settings → GST (``gst_rates``), with the description, unit and GST rate by date. Every goods code
of it has one row here (owner 2026-12-27). ``product_type_id``, ``hsn_type``, ``tax_id`` and ``tax_pct`` belong to the time
before that list: nothing reads them, and the columns stay only so that no data is lost.
"""
from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Index, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base

_IN_USE = text("is_active AND NOT is_deleted")


class HsnCode(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "hsn_codes"
    __table_args__ = (Index("ux_hsn_codes_code", "hsn_code", unique=True, sqlite_where=_IN_USE, postgresql_where=_IN_USE),)

    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    hsn_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    hsn_code: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    hsn_type: Mapped[str] = mapped_column(String(20), default="Issue")  # Issue / Receipt
    tax_id: Mapped[int | None] = mapped_column(ForeignKey("taxes.id"), nullable=True)
    tax_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Why the row was switched off (GST Phase 1A), e.g. "Replaced by 7113".
    note: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)

    @property
    def label(self) -> str:
        """Fits the shared {id, label} shape: a line shows the code itself."""
        return self.hsn_code
