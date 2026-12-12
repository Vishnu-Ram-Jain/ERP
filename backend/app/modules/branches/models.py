"""Branch master. Single branch today (Manikonda); modelled for many."""
from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base


class Branch(PKMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "branches"

    code: Mapped[str] = mapped_column(String(10), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
