"""Product Subcategory — under a Category (e.g. Gold Ring → GOLD RING category)."""
from decimal import Decimal

from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.product_categories.models import ProductCategory
from app.modules.product_types.models import ProductType


class ProductSubcategory(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_subcategories"

    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_categories.id"), nullable=True
    )
    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    min_discount: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    max_discount: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    tag_prefix: Mapped[str] = mapped_column(String(20), default="")
    short_code: Mapped[str] = mapped_column(String(20), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    category: Mapped[ProductCategory | None] = relationship(lazy="joined")
    product_type: Mapped[ProductType | None] = relationship(lazy="joined")
