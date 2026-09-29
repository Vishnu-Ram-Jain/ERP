"""Cache of pincode lookups so repeat entries work offline and cut API calls."""
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.models import PKMixin, TimestampMixin
from app.core.database import Base


class PincodeCache(PKMixin, TimestampMixin, Base):
    __tablename__ = "pincode_cache"

    pincode: Mapped[str] = mapped_column(
        String(10), unique=True, nullable=False, index=True
    )
    state: Mapped[str] = mapped_column(String(120), default="")
    district: Mapped[str] = mapped_column(String(120), default="")
    areas: Mapped[list | None] = mapped_column(JSON, nullable=True)
