"""Stock Transfer: what the screens send and get."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.common.money import Money
from app.modules.branches.schemas import BranchName
from app.modules.dealer_transactions.schemas import Reason, Weight
from app.modules.transfers.models import METAL, OLD_SILVER, PIECE, REPAIR, UNTAGGED

MAX_LINES = 1000
Kind = Literal["piece", "untagged", "metal", "old_silver", "repair"]
_NAMES = {PIECE: "tag_number", UNTAGGED: "purchase_item_id", OLD_SILVER: "old_silver_item_id", REPAIR: "order_id"}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LineIn(_In):
    """The goods of one line. ``value``: only for goods without weight or price in the ERP, for the challan (S2): of one piece
    of untagged goods, or of the customer's repair item."""
    kind: Kind
    tag_number: str = Field(default="", max_length=60)
    purchase_item_id: int | None = Field(default=None, ge=1)
    old_silver_item_id: int | None = Field(default=None, ge=1)
    order_id: int | None = Field(default=None, ge=1)
    pieces: int = Field(default=0, ge=0, le=100_000)                # untagged goods
    weight: Weight = Field(default=Decimal("0"), ge=0, le=Decimal("1000000"))    # untagged goods: gross; silver: pure
    value: Money | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _named(self):
        for kind, name in _NAMES.items():
            if bool(getattr(self, name)) != (kind == self.kind):
                raise ValueError(f"A line of kind {self.kind} is named by {_NAMES.get(self.kind, 'its weight')} only.")
        if self.kind == METAL and self.weight <= 0:
            raise ValueError("Enter the pure grams of silver.")
        if self.kind not in (UNTAGGED, METAL) and (self.pieces or self.weight):
            raise ValueError("Pieces and weight are entered only for untagged goods and pure silver.")
        return self


class RequestIn(_In):
    from_branch_id: int = Field(ge=1)
    note: str = Field(min_length=3, max_length=2000)


class DraftIn(_In):
    to_branch_id: int = Field(ge=1)
    lines: list[LineIn] = Field(min_length=1, max_length=MAX_LINES)
    remark: str = Field(default="", max_length=1000)
    carried_by: str = Field(default="", max_length=120)
    vehicle_no: str = Field(default="", max_length=20)


class DraftUpdate(DraftIn):
    version: int = Field(ge=1)


class VersionIn(_In):
    version: int = Field(ge=1)


class ReasonIn(VersionIn):
    reason: Reason


class ArrivedLine(_In):
    """``pieces``: counted. ``weight``: what the scale showed (always kept). A scanned piece needs neither."""
    line_id: int = Field(ge=1)
    pieces: int = Field(default=0, ge=0, le=100_000)
    weight: Weight | None = Field(default=None, ge=0)


class ArrivedIn(VersionIn):
    lines: list[ArrivedLine] = Field(min_length=1, max_length=MAX_LINES)


class LinesIn(ReasonIn):
    line_ids: list[int] = Field(min_length=1, max_length=MAX_LINES)


class CompensationIn(_In):
    amount: Money = Field(gt=0)
    mode: str = Field(min_length=1, max_length=30)
    reference: str = Field(default="", max_length=60)


class SettleRepairIn(VersionIn):
    line_id: int = Field(ge=1)
    compensation: CompensationIn | None = None                      # None: "No compensation", with a reason
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


# ----------------------------------------------------------------------------------------------- answers
class GoodsOut(BaseModel):
    """Goods of this branch that can be put on a transfer."""
    kind: Kind
    tag_number: str = ""
    purchase_item_id: int | None = None
    old_silver_item_id: int | None = None
    order_id: int | None = None
    item_name: str
    purchase_ref: str = ""
    pieces: int = 0                                                 # untagged: how many are here
    weight: Decimal = Decimal("0")
    by_weight: bool = True
    needs_value: bool = False                                       # the challan needs a typed value (S2)
    note: str = ""


class PurchaseHere(BaseModel):
    """A purchase with untagged goods in this branch, to choose its Purchase ID from."""
    receipt_no: str
    original_receipt_no: str | None
    dealer_name: str
    transaction_date: dt.date | None
    pieces: int
    weight: Decimal


class TransferLineOut(BaseModel):
    id: int
    line_no: int
    kind: Kind
    status: str
    tag_number: str
    purchase_item_id: int | None
    old_silver_item_id: int | None
    order_id: int | None
    item_name: str
    purchase_ref: str
    dealer_name: str
    sent_pcs: int
    sent_wt: Decimal
    gross_wt: Decimal
    net_wt: Decimal
    pure_wt: Decimal
    purity_pct: Decimal | None
    hsn_code: str
    challan_value: Decimal
    cost_as_sent: Decimal | None = None
    received_pcs: int
    received_wt: Decimal
    returned_pcs: int
    returned_wt: Decimal
    written_off_pcs: int
    written_off_wt: Decimal
    difference_wt: Decimal
    left_pcs: int
    left_wt: Decimal
    difference_allowed: Decimal                                     # grams: up to this it is a difference of the scales
    can_accept_difference: bool = False


class EventOut(BaseModel):
    id: int
    event_no: int
    kind: str
    event_date: dt.date
    created_at: dt.datetime
    branch: str
    by: str
    line_no: int | None
    item: str
    pieces: int
    weight: Decimal
    measured_wt: Decimal | None
    cost_value: Decimal | None = None
    reason: str
    expense_id: int | None = None
    reversed: bool = False


class TransferRow(BaseModel):
    id: int
    transfer_no: str | None
    status: str
    from_branch_id: int
    from_branch: str
    to_branch_id: int
    to_branch: str
    transfer_date: dt.date | None
    created_at: dt.datetime
    request_note: str
    pieces: int
    gross_wt: Decimal
    left_pcs: int
    left_wt: Decimal
    days: int | None = None                                         # on the way since
    late: bool = False


class TransferOut(TransferRow):
    version: int
    carried_by: str
    vehicle_no: str
    remark: str
    cancel_reason: str
    called_back: bool
    lines: list[TransferLineOut]
    events: list[EventOut]


class TransferPage(BaseModel):
    items: list[TransferRow]
    total: int
    page: int
    page_size: int


class Waiting(BaseModel):
    """The small numbers of the menu and the tabs, and every branch of the shop: goods can go to a branch the person does not work in."""
    to_send: int = 0
    to_receive: int = 0
    on_the_way: int = 0
    differences: int = 0
    late: int = 0
    cash_to_receive: int = 0
    branches: list[BranchName] = []


class ChallanOut(BaseModel):
    challan: dict
    status: str


class CheckRow(BaseModel):
    check: str
    problem: str
    purchase_ref: str = ""
    transfer_no: str = ""


class GoodsTotal(BaseModel):
    """Tagged pieces: each branch, on the way, written off; together they are the shop's."""
    place: str
    pieces: int
    gross_wt: Decimal


class MoneyTotal(BaseModel):
    mode: str
    branches: Decimal                # money in less money out, all branches added up
    shop: Decimal


class CheckOut(BaseModel):
    checked_at: dt.datetime
    goods: list[GoodsTotal]
    money: list[MoneyTotal]
    lines: int
    transfers: int
    problems: list[CheckRow]
