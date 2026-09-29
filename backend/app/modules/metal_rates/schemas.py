import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.product_types.schemas import ProductTypeRef


class PurityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_type_id: int
    value: Decimal
    label: str
    sort_order: int


class PurityListOut(BaseModel):
    """Purity row for the Meta Data → Purity screen."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    value: Decimal
    label: str
    is_active: bool
    product_type: ProductTypeRef | None = None


class PurityIn(BaseModel):
    product_type_id: int
    value: Decimal = Field(gt=0)
    label: str = ""
    is_active: bool = True


class RateGroupOut(BaseModel):
    """A product type that has purities (used by the rate-entry grouping)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    sort_order: int = 0
    purities: list[PurityOut]


class DailyRateRow(BaseModel):
    """One purity's rates on a given date (rate may be unset -> None)."""

    rate_group_id: int  # product type id
    group_name: str
    purity_id: int
    purity_value: Decimal
    purity_label: str
    rate_date: dt.date
    rate_per_gram: Decimal | None
    unit: str = "1/gm"
    online_rate: Decimal | None = None
    exchange_rate: Decimal | None = None
    self_exchange_rate: Decimal | None = None
    cash_rate: Decimal | None = None
    self_cash_rate: Decimal | None = None


class SetRateItem(BaseModel):
    purity_id: int
    rate_per_gram: Decimal = Field(gt=0, description="Per-gram rate in INR")
    unit: str = "1/gm"
    online_rate: Decimal | None = None
    exchange_rate: Decimal | None = None
    self_exchange_rate: Decimal | None = None
    cash_rate: Decimal | None = None
    self_cash_rate: Decimal | None = None


class SetDailyRatesIn(BaseModel):
    rate_date: dt.date
    rates: list[SetRateItem]


class RateHistoryRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rate_date: dt.date
    rate_per_gram: Decimal
