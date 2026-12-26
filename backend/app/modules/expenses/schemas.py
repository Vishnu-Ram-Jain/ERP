import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.common.money import Money
from app.modules.itc.bill_schemas import GstBillIn, GstBillOut

MAX_PAYMENTS = 6


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ----------------------------------------------------------------- configuration
class CategoryIn(_In):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    is_active: bool = True


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    is_active: bool


class SubcategoryIn(_In):
    category_id: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    is_active: bool = True


class Ref(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class SubcategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    category: Ref
    name: str
    description: str
    is_active: bool


# ----------------------------------------------------------------- expenses
class PaymentIn(_In):
    mode: str = Field(min_length=1, max_length=30)
    amount: Money
    reference: str = Field(default="", max_length=60)


class ExpenseIn(_In):
    expense_date: dt.date
    category_id: int = Field(ge=1)
    subcategory_id: int | None = Field(default=None, ge=1)
    amount: Money
    paid_to: str = Field(default="", max_length=150)
    description: str = Field(default="", max_length=1000)
    bill_no: str = Field(default="", max_length=60)
    payments: list[PaymentIn] = Field(min_length=1, max_length=MAX_PAYMENTS)
    gst_bill: GstBillIn | None = None   # GST Phase 2; on an edit, left out = unchanged, null = taken off


def _reason(v: str) -> str:
    v = (v or "").strip()
    if len(v) < 5:
        raise ValueError("Enter the reason (at least 5 characters).")
    return v


class ExpenseUpdate(ExpenseIn):
    version: int = Field(ge=1)          # the version being edited (refused when it is no longer current)
    reason: str = Field(max_length=255)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _reason(v)


class ExpenseCancel(_In):
    version: int = Field(ge=1)
    reason: str = Field(max_length=255)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _reason(v)


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    mode: str
    amount: Decimal
    reference: str


class ExpenseOut(BaseModel):
    id: int
    expense_no: str
    expense_date: dt.date
    category: Ref
    subcategory: Ref | None
    amount: Decimal
    paid_to: str
    description: str
    bill_no: str
    has_attachment: bool
    status: str
    version: int
    modes: str                          # "Cash, UPI": the current version's modes, for the list
    created_by_name: str
    created_at: dt.datetime


class HistoryEntry(BaseModel):
    action: str                          # create / update / cancel / attachment
    at: dt.datetime
    by: str
    reason: str
    before: dict | None
    after: dict | None


class ExpenseDetail(ExpenseOut):
    payments: list[PaymentOut]
    cancel_reason: str
    cancelled_at: dt.datetime | None
    history: list[HistoryEntry]
    gst_bill: GstBillOut | None = None


class ModeTotal(BaseModel):
    mode: str
    amount: Decimal


class ExpenseTotals(BaseModel):
    count: int
    amount: Decimal
    by_mode: list[ModeTotal]


class ExpenseList(BaseModel):
    items: list[ExpenseOut]
    total: int
    page: int
    page_size: int
    totals: ExpenseTotals              # of every active expense matching the filters (all pages)
