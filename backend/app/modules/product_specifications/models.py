"""Product Specifications — name/value specs scoped to type/category/subcategory."""
from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType


class ProductSpecification(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_specifications"

    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    category_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_categories.id"), nullable=True
    )
    subcategory_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_subcategories.id"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    value: Mapped[str] = mapped_column(String(120), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    product_type: Mapped[ProductType | None] = relationship(lazy="joined")
    category: Mapped[ProductCategory | None] = relationship(lazy="joined")
    subcategory: Mapped[ProductSubcategory | None] = relationship(lazy="joined")
