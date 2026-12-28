"""Cash Book and Cash Transfer: what the screens send and get."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.common.money import Money
from app.modules.dealer_transactions.schemas import Reason
from app.modules.reports.schemas import DayBookMode, Period
from app.modules.sales.service import MONEY_MODES

Text60 = Annotated[str, StringConstraints(max_length=60)]
Text500 = Annotated[str, StringConstraints(max_length=500)]
_MOST = Decimal("999999999.99")
Amount = Annotated[Money, Field(gt=0, le=_MOST)]
Counted = Annotated[Money, Field(ge=0, le=_MOST)]
EntryKind = Literal["bank_deposit", "bank_withdrawal", "owner_in", "owner_out"]
Method = Literal[MONEY_MODES]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReasonIn(_In):
    reason: Reason


# ------------------------------------------------------------------ Cash Book
class OpeningIn(_In):
    """What was in the drawer at the start of ``day``, before the first payment. ``reason``: compulsory for a correction."""
    day: dt.date
    amount: Counted
    reason: Text500 = ""


class EntryIn(_In):
    kind: EntryKind
    day: dt.date
    amount: Amount                              # always positive; the kind says whether it goes in or out
    reference: Text60 = ""
    reason: Text500 = ""


class CountIn(_In):
    counted: Counted
    reason: Text500 = ""


class AcceptIn(ReasonIn):
    difference: Money                           # what the person saw: refused when it is no longer that


class CountOut(BaseModel):
    id: int
    day: dt.date
    count_no: int
    expected: Decimal
    counted: Decimal
    difference: Decimal
    reason: str
    by: str
    created_at: dt.datetime
    state: Literal["exact", "open", "accepted", "replaced", "explained"]
    expected_now: Decimal | None                # when entries were added or changed for that day after the count
    difference_now: Decimal | None              # what accepting would correct
    count_again: bool = False                   # an accepted correction would not be right: the drawer has to be counted again


class EntryOut(BaseModel):
    id: int
    day: dt.date
    kind: str
    amount: Decimal
    reference: str
    reason: str
    is_reversed: bool
    reverses_id: int | None
    by: str
    created_at: dt.datetime
    can_reverse: bool


class DayOut(BaseModel):
    day: dt.date
    opening: Decimal
    received: Decimal
    paid: Decimal
    transfers: Decimal                          # money from and to other branches
    bank: Decimal
    owner: Decimal
    difference: Decimal
    closing: Decimal
    count_id: int | None = None


class NowOut(BaseModel):
    """For the dashboard and the forms."""
    branch_id: int
    branch: str
    opening_day: dt.date | None
    opening_amount: Decimal | None
    cash: Decimal | None                        # None: no opening cash yet
    below_zero: bool = False
    open_difference: Decimal | None = None


class CashBookOut(NowOut):
    period: Period
    start: Decimal | None                       # at the beginning of the first day shown
    end: Decimal | None
    days: list[DayOut]                          # newest first, only days on which something happened
    totals: DayOut | None
    other_modes: list[DayBookMode]              # money that did not go through the drawer
    counts: list[CountOut]
    entries: list[EntryOut]
    never_found: Decimal                        # cash transfers of this branch closed as a difference: beside the drawer
    several_branches: bool


class CashRow(BaseModel):
    key: str
    source: str
    source_label: str
    txn_type: str
    doc_no: str
    doc_id: int | None
    party: str
    mode: str
    reference: str
    money_in: Decimal
    money_out: Decimal
    user: str
    hidden: bool = False                        # the person may not read this module: only the amount is shown


class BelowZero(BaseModel):
    branch: str
    cash: Decimal


# ------------------------------------------------------------------ Cash Transfer
class SendIn(_In):
    to_branch_id: int = Field(ge=1)
    amount: Amount
    method: Method
    day: dt.date
    reference: Text60 = ""
    remark: Text500 = ""


class AmountIn(_In):
    version: int = Field(ge=1)
    amount: Amount


class StepIn(ReasonIn):
    version: int = Field(ge=1)


class CashEventOut(BaseModel):
    id: int
    kind: str
    day: dt.date
    branch: str
    amount: Decimal
    reason: str
    reversed: bool
    by: str
    created_at: dt.datetime


class CashTransferRow(BaseModel):
    id: int
    transfer_no: str
    from_branch_id: int
    from_branch: str
    to_branch_id: int
    to_branch: str
    day: dt.date
    amount: Decimal
    method: str
    reference: str
    remark: str
    status: str
    received: Decimal
    returned: Decimal
    difference: Decimal
    left: Decimal
    days: int | None
    late: bool
    by: str


class CashTransferOut(CashTransferRow):
    version: int
    events: list[CashEventOut]


class CashTransferPage(BaseModel):
    items: list[CashTransferRow]
    total: int
