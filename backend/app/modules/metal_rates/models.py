"""Silver / Product rate model.

Rates are organised as Product Type -> Purity -> Daily Rate:

* Purity      -- a fineness within a Product Type, e.g. 99.9, 92.5.
* DailyRate   -- the per-gram rates the Admin sets for a purity on a given date.
                 The base ``rate_per_gram`` plus richer columns used by Sales /
                 Exchange later (online, exchange, self-exchange, cash, self-cash).
                 Unique per (purity, date).
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import AuditMixin, PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base
from app.modules.product_types.models import ProductType

_MONEY = Numeric(14, 2)


class Purity(PKMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "purities"
    __table_args__ = (
        UniqueConstraint("product_type_id", "value", name="uq_purity_type_value"),
    )

    product_type_id: Mapped[int] = mapped_column(
        ForeignKey("product_types.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    label: Mapped[str] = mapped_column(String(30), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    product_type: Mapped[ProductType] = relationship(lazy="joined")


class DailyRate(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "daily_rates"
    __table_args__ = (
        UniqueConstraint("purity_id", "rate_date", name="uq_daily_rate_purity_date"),
    )

    purity_id: Mapped[int] = mapped_column(
        ForeignKey("purities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rate_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    rate_per_gram: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)

    unit: Mapped[str] = mapped_column(String(12), default="1/gm")
    online_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    exchange_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    self_exchange_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    cash_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))
    self_cash_rate: Mapped[Decimal] = mapped_column(_MONEY, default=Decimal("0"))

    purity: Mapped[Purity] = relationship(lazy="joined")
