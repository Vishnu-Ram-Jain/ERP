"""Product Category — a product family under a Product Type (e.g. GOLD RING → Gold)."""
from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.product_types.models import ProductType


class ProductCategory(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_categories"

    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    product_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_types.id"), nullable=True
    )
    section: Mapped[str] = mapped_column(String(120), default="")
    floor: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    visibility_mode: Mapped[str] = mapped_column(String(20), default="WEB")
    template: Mapped[str] = mapped_column(String(60), default="NA")
    image_path: Mapped[str] = mapped_column(String(255), default="")
    order_no: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # The HSN code its pieces are billed with. The application asks for it (owner 2026-12-27); only older rows may lack it.
    hsn_id: Mapped[int | None] = mapped_column(ForeignKey("hsn_codes.id"), nullable=True)

    product_type: Mapped[ProductType | None] = relationship(lazy="joined")
