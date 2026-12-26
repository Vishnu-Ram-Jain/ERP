"""Purchase Return request / response models."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

REASON_MIN = 5
REASON_MAX = 255
Method = Literal["gross", "pure", "value", "metal_value"]
Basis = Literal["gross", "pure"]


def _reason(v: str, what: str) -> str:
    v = (v or "").strip()
    if len(v) < REASON_MIN:
        raise ValueError(f"Enter {what} (at least {REASON_MIN} characters).")
    return v


class ReturnItemIn(BaseModel):
    """A tagged piece (``product_id``) or an untagged quantity of a purchase line
    (``purchase_item_id`` + ``qty`` and, on a weight line, ``gross_wt``)."""
    model_config = ConfigDict(extra="forbid")
    product_id: int | None = Field(None, ge=1)
    purchase_item_id: int | None = Field(None, ge=1)
    qty: int | None = Field(None, ge=1)
    gross_wt: Decimal | None = Field(None, ge=0, max_digits=12, decimal_places=3)

    @model_validator(mode="after")
    def _one_source(self):
        if (self.product_id is None) == (self.purchase_item_id is None):
            raise ValueError("Each item is either a tagged piece (product_id) or untagged goods of a purchase line "
                             "(purchase_item_id).")
        if self.product_id is not None and (self.qty is not None or self.gross_wt is not None):
            raise ValueError("A tagged piece is returned whole: do not send a quantity or weight for it.")
        if self.purchase_item_id is not None and self.qty is None:
            raise ValueError("Enter the quantity of untagged pieces returned.")
        return self


class _Settlement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    method: Method
    metal_basis: Basis | None = None
    # The agreed financial amount (Value, Metal + Value); None = the default amount.
    settle_amount: Decimal | None = Field(None, ge=0, max_digits=14, decimal_places=2)
    amount_reason: str = Field("", max_length=REASON_MAX)
    remark: str = Field("", max_length=500)
    items: list[ReturnItemIn] = Field(min_length=1)


class DealerBlockIn(_Settlement):
    dealer_id: int = Field(ge=1)


class ReturnCreate(BaseModel):
    """One submission: one block per dealer; a return (note) is created for each."""
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=REASON_MAX)
    dealers: list[DealerBlockIn] = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def _r(cls, v: str) -> str:
        return _reason(v, "the reason for the return")

    @model_validator(mode="after")
    def _unique(self):
        ids = [d.dealer_id for d in self.dealers]
        if len(ids) != len(set(ids)):
            raise ValueError("Each dealer may appear only once: all of a dealer's items form one return.")
        return self


class ReturnPreview(BaseModel):
    """The same blocks, checked and calculated without saving. ``return_id``: as an edit of
    that return (its own current figures left out)."""
    model_config = ConfigDict(extra="forbid")
    dealers: list[DealerBlockIn] = Field(min_length=1)
    return_id: int | None = Field(None, ge=1)


class ReturnAmend(_Settlement):
    version: int = Field(ge=1)
    reason: str = Field(max_length=REASON_MAX)

    @field_validator("reason")
    @classmethod
    def _r(cls, v: str) -> str:
        return _reason(v, "the reason for the change")


class ReturnCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    reason: str = Field(max_length=REASON_MAX)

    @field_validator("reason")
    @classmethod
    def _r(cls, v: str) -> str:
        return _reason(v, "the reason for the cancellation")


# ------------------------------------------------------------------ responses
class NameOut(BaseModel):
    id: int | None = None
    name: str = ""


class PieceOut(BaseModel):
    """An inventory piece that can be returned (or is on this return)."""
    product_id: int
    tag_number: str
    status: str
    dealer_id: int | None
    dealer_name: str
    short_code: str
    purchase_id: int
    receipt_no: str
    purchase_date: dt.date | None
    purchase_item_id: int
    line_no: int
    transaction_type: str
    weighted: bool
    category: str
    subcategory: str
    purity: Decimal | None
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    wastage: Decimal
    wst_type: str
    mc: Decimal
    mc_type: str
    mc_amount: Decimal
    purchase_rate: Decimal
    piece_rate: Decimal
    purchase_value: Decimal | None


class LotLineOut(BaseModel):
    purchase_item_id: int
    line_no: int
    transaction_type: str
    weighted: bool
    category: str
    subcategory: str
    purity: Decimal | None
    pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    mc_amount: Decimal
    sub_total: Decimal
    rate_per_gram: Decimal
    piece_rate: Decimal
    wastage: Decimal
    wst_type: str
    tagged_qty: int
    tagged_g_wt: Decimal
    sold_qty: int
    returned_tagged_qty: int
    other_qty: int                      # reversed / other states that are not in stock
    returned_untagged_qty: int
    returned_untagged_g_wt: Decimal
    pending_qty: int
    pending_g_wt: Decimal
    # Cost reconciliation of the line (None when some value is not known).
    tagged_value: Decimal | None
    untagged_returned_value: Decimal | None
    unallocated_value: Decimal | None
    pieces: list[PieceOut]              # eligible tagged pieces (in stock)


class LotOut(BaseModel):
    purchase_id: int
    receipt_no: str
    purchase_date: dt.date | None
    dealer_id: int | None
    dealer_name: str
    short_code: str
    lines: list[LotLineOut]


class ItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    line_no: int
    kind: str
    product_id: int | None
    purchase_id: int
    purchase_item_id: int
    qty: int
    weighted: bool
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    mc_amount: Decimal
    purchase_value: Decimal | None
    cost_discrepancy: Decimal | None
    default_amount: Decimal = Decimal("0")
    settle_value: Decimal
    debit_value: Decimal
    debit_metal: Decimal
    snapshot: dict


class ApplicationOut(BaseModel):
    target: str
    purchase_id: int | None
    ref: str
    value: Decimal
    metal: Decimal


class BlockOut(BaseModel):
    """One dealer's return as calculated (preview) or saved (current version)."""
    dealer_id: int
    dealer_name: str
    short_code: str
    contact_number: str
    method: str
    metal_basis: str | None
    method_label: str
    items: list[ItemOut]
    total_pcs: int
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    purchase_value: Decimal
    mc_total: Decimal
    default_amount: Decimal
    settle_amount: Decimal
    amount_reason: str
    settle_metal: Decimal
    ledger_value: Decimal
    ledger_metal: Decimal
    applications: list[ApplicationOut]
    applied_value: Decimal
    applied_metal: Decimal
    due_value: Decimal
    due_metal: Decimal
    balance_before_value: Decimal
    balance_before_metal: Decimal
    balance_after_value: Decimal
    balance_after_metal: Decimal
    remark: str = ""
    warnings: list[str] = []


class PreviewOut(BaseModel):
    blocks: list[BlockOut]


class HistoryOut(BaseModel):
    action: str
    created_at: dt.datetime
    actor_name: str
    reason: str
    version: int | None


class ReturnDetail(BlockOut):
    id: int
    return_no: str
    batch_id: int
    return_date: dt.date
    status: str
    version: int
    reason: str
    document: dict
    goods_due_value: Decimal                   # ``due_value`` without the GST of the dealer's credit notes, as printed
    dealer_settled_value: Decimal
    dealer_settled_metal: Decimal
    settled_by: list[str]
    cancel_reason: str
    cancelled_at: dt.datetime | None
    created_by_name: str
    created_at: dt.datetime
    batch_return_ids: list[int]
    history: list[HistoryOut]


class BatchOut(BaseModel):
    batch_id: int
    returns: list[ReturnDetail]


class ReturnListRow(BaseModel):
    id: int
    return_no: str
    return_date: dt.date
    dealer_id: int
    dealer_name: str
    short_code: str
    contact_number: str
    status: str
    version: int
    method: str
    metal_basis: str | None
    method_label: str
    total_pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    purchase_value: Decimal
    settle_amount: Decimal
    settle_metal: Decimal
    ledger_value: Decimal
    ledger_metal: Decimal
    due_value: Decimal
    due_metal: Decimal
    dealer_settled_value: Decimal
    dealer_settled_metal: Decimal
    receipt_nos: str
    remark: str
    created_by_name: str


class ReturnSummary(BaseModel):
    count: int
    total_pcs: int
    gross_wt: Decimal
    pure_wt: Decimal
    purchase_value: Decimal
    settle_amount: Decimal
    settle_metal: Decimal
    due_value: Decimal
    due_metal: Decimal
    outstanding_value: Decimal          # owed on the notes less what Receives settled
    outstanding_metal: Decimal


class PagedReturns(BaseModel):
    items: list[ReturnListRow]
    total: int
    page: int
    page_size: int
    summary: ReturnSummary
