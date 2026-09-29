"""Product Type — the canonical list of metal/product families.

This replaces the old rate-group concept and the Dealer 'metal_type' lookup:
one table (Silver, Silver Articles, Gold, Diamond, …) referenced by Purities,
Metal Standards, Categories, Dealers, etc.
"""
from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class ProductType(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_types"

    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    order_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_editable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    @property
    def label(self) -> str:
        """Alias so shared {id,label} ref schemas work with a ProductType."""
        return self.name
