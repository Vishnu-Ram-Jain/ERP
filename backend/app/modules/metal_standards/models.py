"""Metal Standards — hallmark/standard names per Product Type (e.g. 999 → Silver)."""
from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.product_types.models import ProductType


class MetalStandard(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "metal_standards"

    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    order_no: Mapped[int] = mapped_column(Integer, default=0)

    product_type: Mapped[ProductType | None] = relationship(lazy="joined")
