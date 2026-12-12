"""Product Section — a display section on a floor (e.g. "Necklace Section").

Managed under Products → Meta Data. Each section belongs to a Floor (a lookup
item). This is the single source for the "Section" dropdown used by the
Inventory and Purchase forms.
"""
from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.lookups.models import LookupItem


class ProductSection(PKMixin, TimestampMixin, AuditMixin, SoftDeleteMixin, Base):
    __tablename__ = "product_sections"

    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    floor_id: Mapped[int | None] = mapped_column(
        ForeignKey("lookup_items.id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    floor: Mapped[LookupItem | None] = relationship(foreign_keys=[floor_id], lazy="joined")

    @property
    def label(self) -> str:
        """Alias so the section fits the shared {id, label} dropdown/ref shape."""
        return self.name
