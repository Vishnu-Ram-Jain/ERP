"""Product Label — display labels/badges (Bangles, BestSellers, …)."""
from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class ProductLabel(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_labels"

    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    position: Mapped[str] = mapped_column(String(60), default="")
    image_path: Mapped[str] = mapped_column(String(255), default="")
    template: Mapped[str] = mapped_column(String(60), default="NA")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
