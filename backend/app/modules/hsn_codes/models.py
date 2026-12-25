"""HSN Code — the HSN/GST reference for a Product Type.

Each row maps a Product Type to an HSN name + code, an HSN type (Issue / Receipt)
and a Tax (from the Tax master), with the effective tax percent stored for the
list view. This is the per-product-type HSN/tax source of truth.
"""
from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.product_types.models import ProductType
from app.modules.taxes.models import Tax


class HsnCode(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "hsn_codes"

    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    hsn_name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    hsn_code: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    hsn_type: Mapped[str] = mapped_column(String(20), default="Issue")  # Issue / Receipt
    tax_id: Mapped[int | None] = mapped_column(ForeignKey("taxes.id"), nullable=True)
    tax_pct: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Why the row was switched off (GST Phase 1A).
    note: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)

    product_type: Mapped[ProductType | None] = relationship(
        foreign_keys=[product_type_id], lazy="joined"
    )
    tax: Mapped[Tax | None] = relationship(foreign_keys=[tax_id], lazy="joined")

    @property
    def label(self) -> str:
        """Alias so an HSN fits the shared {id, label} dropdown/ref shape."""
        return self.hsn_name
