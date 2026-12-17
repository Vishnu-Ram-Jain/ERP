"""Old Silver Process and Shop Metal Stock request / response models (ERP-DEV-087)."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.inventory.schemas import TagItemInput, TaggedItemOut

REASON_MIN = 5
REASON_MAX = 255
# Awaiting Processing / Processing Pending / Processed (owner 2026-12-17).
ProcessStatus = Literal["awaiting", "pending", "processed"]


def _reason(v: str) -> str:
    v = (v or "").strip()
    if len(v) < REASON_MIN:
        raise ValueError(f"Enter the reason (at least {REASON_MIN} characters).")
    return v


# ------------------------------------------------------------------ exchange items
class ExchangeItemOut(BaseModel):
    id: int
    sale_id: int
    bill_no: str
    bill_date: dt.date
    party_name: str
    line_no: int
    category_name: str
    subcategory_name: str
    gross_wt: Decimal
    net_wt: Decimal
    purity_pct: Decimal
    pure_wt: Decimal
    value: Decimal | None = None             # only for holders of sale:view_cost
    process_status: ProcessStatus
    batch_id: int | None = None
    batch_no: str = ""
    batch_kind: str = ""


class ExchangeTotals(BaseModel):
    count: int = 0
    gross_wt: Decimal = Decimal("0")
    pure_wt: Decimal = Decimal("0")
    value: Decimal | None = Decimal("0")


class ExchangeList(BaseModel):
    items: list[ExchangeItemOut]
    total: int
    page: int
    page_size: int
    totals: dict[str, ExchangeTotals]     # awaiting / pending / processed, over the filters (not the page)


# ------------------------------------------------------------------ entries
class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_ids: list[int] = Field(min_length=1, max_length=500)
    batch_date: dt.date | None = None
    remark: str = Field("", max_length=500)

    @field_validator("item_ids")
    @classmethod
    def _unique(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("An exchange item is selected twice.")
        return v


class MeltingProcess(BaseModel):
    """The confirmed recovered Pure Weight (authoritative), or the Melting % of the Gross Wt it
    is calculated from (pure = Gross x % / 100, 3 dp half-up)."""
    model_config = ConfigDict(extra="forbid")
    recovered_pure_wt: Decimal | None = Field(None, gt=0, max_digits=12, decimal_places=3)
    melting_pct: Decimal | None = Field(None, gt=0, le=100, max_digits=7, decimal_places=3)

    @model_validator(mode="after")
    def _one(self):
        if self.recovered_pure_wt is None and self.melting_pct is None:
            raise ValueError("Enter the recovered Pure Weight or the Melting %.")
        return self


class BatchCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=REASON_MAX)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _reason(v)


class LineClose(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=REASON_MAX)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _reason(v)


class PieceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tag_number: str
    gross_wt: Decimal
    pure_wt: Decimal
    status: str
    is_deleted: bool = False
    purchase_value: Decimal | None = None     # only for holders of sale:view_cost


class LineOut(BaseModel):
    id: int
    line_no: int
    old_silver_item_id: int
    sale_id: int
    bill_no: str
    bill_date: dt.date | None
    category_id: int | None
    category_name: str
    subcategory_id: int | None
    subcategory_name: str
    gross_wt: Decimal
    net_wt: Decimal
    purity_pct: Decimal
    pure_wt: Decimal
    value: Decimal | None = None              # exchange value: only for holders of sale:view_cost
    is_active: bool
    closed: bool
    tagged_count: int = 0
    tagged_wt: Decimal = Decimal("0")
    pending_wt: Decimal = Decimal("0")
    done: bool = False
    pieces: list[PieceOut] = []


class BatchOut(BaseModel):
    id: int
    batch_no: str
    kind: str
    batch_date: dt.date
    status: str
    remark: str
    item_count: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    value: Decimal | None = None
    recovered_pure_wt: Decimal | None = None
    melting_pct: Decimal | None = None
    loss_wt: Decimal | None = None
    processed_at: dt.datetime | None = None
    cancel_reason: str = ""
    cancelled_at: dt.datetime | None = None
    created_at: dt.datetime | None = None
    tagged_count: int = 0
    can_cancel: bool = False
    cancel_blocker: str = ""


class BatchDetail(BatchOut):
    lines: list[LineOut] = []


class PagedBatches(BaseModel):
    items: list[BatchOut]
    total: int
    page: int
    page_size: int


# ------------------------------------------------------------------ receipt tagging
class OldSilverTagRequest(BaseModel):
    """Tag pieces of one Old Silver Receipt line: one entry per physical piece, as on a gm
    purchase line. Category / Subcategory default to the exchange item's; Section is required.
    Product Type follows the Category and Purity is the item's (Purity master)."""
    model_config = ConfigDict(extra="forbid")
    items: list[TagItemInput] = Field(min_length=1, max_length=200)
    inward_type_id: int | None = None


class OldSilverTagResult(BaseModel):
    created: list[TaggedItemOut] = []
    line: LineOut
    batch_status: str


# ------------------------------------------------------------------ shop metal stock
class MetalSummary(BaseModel):
    balance: Decimal
    activated_at: dt.datetime
    opening_set: bool


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    movement_date: dt.date
    source_type: str
    source_id: int | None
    source_version: int | None
    reference: str
    pure_wt: Decimal
    gross_wt: Decimal | None
    purity_pct: Decimal | None
    balance_after: Decimal
    reverses_id: int | None
    reason: str
    created_by_name: str = ""
    created_at: dt.datetime | None = None


class PagedMovements(BaseModel):
    items: list[MovementOut]
    total: int
    page: int
    page_size: int


class MetalEntry(BaseModel):
    """Opening stock or an adjustment: the pure weight, or the actual gross weight and purity."""
    model_config = ConfigDict(extra="forbid")
    pure_wt: Decimal | None = Field(None, gt=0, max_digits=12, decimal_places=3)
    gross_wt: Decimal | None = Field(None, gt=0, max_digits=12, decimal_places=3)
    purity_pct: Decimal | None = Field(None, gt=0, le=100, max_digits=6, decimal_places=3)
    movement_date: dt.date | None = None
    reason: str = Field(max_length=REASON_MAX)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _reason(v)

    @model_validator(mode="after")
    def _pair(self):
        if (self.gross_wt is None) != (self.purity_pct is None):
            raise ValueError("Enter both the gross weight and the purity, or neither.")
        return self


class MetalAdjust(MetalEntry):
    direction: Literal["add", "reduce"]
