"""Requests and answers of the coupon endpoints. Amounts are in ₹ only (owner 2026-12-21)."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.common.money import Money
from app.modules.coupons.models import DIGITS, MAX_LOT, MAX_PRINT, MIXED
from app.modules.sales.schemas import SaleCreate

MAX_AMOUNT = Decimal("999999999999.99")      # what Numeric(14, 2) holds


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _reason(v: str) -> str:
    v = (v or "").strip()
    if len(v) < 5:
        raise ValueError("Enter the reason (at least 5 characters).")
    return v


Reason = Annotated[str, Field(max_length=500), AfterValidator(_reason)]


# ----------------------------------------------------------------- settings
class CodeFormat(_In):
    prefix: str = Field(default="SLV", max_length=6, pattern="^[A-Z0-9]*$")
    random_length: int = Field(default=8, ge=8, le=16)
    charset: Literal["mixed", "digits"] = MIXED
    separator: Literal["", "-"] = "-"
    group_size: int = Field(default=4, ge=2, le=8)

    @model_validator(mode="after")
    def _digits(self):
        if self.charset == DIGITS and self.random_length < 10:
            raise ValueError("Digits-only codes need at least 10 characters.")
        return self


class CodeFormatSave(CodeFormat):
    base_version: int = Field(ge=0)


class CodeFormatOut(CodeFormat):
    version: int                 # 0: the defaults, never saved
    combinations: int
    issued: int
    letter: str                  # the instance's letter, in front of every code; empty for Main


class CouponDesign(_In):
    """The printed coupon (a ``coupon`` row of ``print_settings``). The shop name and logo are the invoice's."""
    title: str = Field(default="Discount Coupon", min_length=1, max_length=40)
    terms: str = Field(default="One use. One coupon per bill. No cash value.", max_length=200)
    accent: str = Field(default="#1f3a5f", pattern="^#[0-9a-fA-F]{6}$")
    show_logo: bool = True
    show_shop_name: bool = True
    show_lot_no: bool = True
    cut_lines: bool = True


class DesignSave(_In):
    base_version: int = Field(ge=0)
    design: CouponDesign


class DesignOut(BaseModel):
    version: int
    design: CouponDesign
    defaults: CouponDesign
    shop_name: str
    has_logo: bool


# ----------------------------------------------------------------- lots
class TermsIn(_In):
    amount: Money
    min_bill: Money | None = None
    valid_from: dt.date
    valid_until: dt.date
    description: str = Field(default="", max_length=120)

    @field_validator("amount", "min_bill")
    @classmethod
    def _limit(cls, v: Decimal | None):
        if v is not None and abs(v) > MAX_AMOUNT:
            raise ValueError("The amount is too large.")
        return v


class LotIn(TermsIn):
    quantity: int = Field(ge=1, le=MAX_LOT)
    all_branches: bool = True                # else only at the branch that makes the lot
    note: str = Field(default="", max_length=500)


class TermsUpdate(TermsIn):
    base_version: int = Field(ge=1)          # the terms version the user edited
    expected_count: int = Field(ge=1)        # how many coupons the user was told this changes
    reason: Reason


class NoteUpdate(_In):
    note: str = Field(default="", max_length=500)


class CancelRemaining(_In):
    expected_count: int = Field(ge=1)
    reason: Reason


class CancelCoupon(_In):
    reason: Reason


class Counts(BaseModel):
    """printed + waiting + remaining + cancelled_unprinted = quantity."""
    printed: int = 0                # confirmed by a person, cancelled later or not
    waiting: int = 0                # in a print nobody has answered yet
    remaining: int = 0              # not printed, not cancelled
    cancelled_unprinted: int = 0
    cancelled_printed: int = 0
    redeemed: int = 0               # printed and in use on a bill
    valid: int = 0                  # printed, in date, not used, not cancelled


class TermsGroup(BaseModel):
    """Coupons that share the same terms; more than one group after an edit of a partly printed lot."""
    id: int
    version: int
    amount: Decimal
    min_bill: Decimal | None
    valid_from: dt.date
    valid_until: dt.date
    description: str
    count: int                      # coupons of the lot with these terms, cancelled ones included


class LotOut(BaseModel):
    id: int
    lot_no: str
    quantity: int
    counts: Counts
    terms: list[TermsGroup]         # newest first
    status: str
    note: str
    created_by_name: str
    created_at: dt.datetime
    only_branch: str | None = None  # valid only there


class LotList(BaseModel):
    items: list[LotOut]
    total: int
    page: int
    page_size: int


class TermsVersion(BaseModel):
    version: int
    amount: Decimal
    min_bill: Decimal | None
    valid_from: dt.date
    valid_until: dt.date
    description: str
    reason: str
    created_by_name: str
    created_at: dt.datetime


class PrintBrief(BaseModel):
    id: int
    kind: str
    quantity: int
    state: str                      # not_opened / waiting / closed
    printed: int
    reason: str
    note: str
    requested_by_name: str
    requested_at: dt.datetime
    outcome_by_name: str
    outcome_at: dt.datetime | None


class LotDetail(LotOut):
    changeable: int                 # what Edit and Cancel remaining would touch
    waiting_answer: bool            # a print dialog was opened and nobody said what came out
    code_example: str
    terms_history: list[TermsVersion]
    prints: list[PrintBrief]


class CouponOut(BaseModel):
    id: int
    serial: int
    code: str                       # partly hidden without coupon:print
    amount: Decimal
    valid_from: dt.date
    valid_until: dt.date
    status: str
    print_state: str
    waiting: bool                   # in a print or reprint without an answer
    printed_at: dt.datetime | None
    cancelled_at: dt.datetime | None
    cancel_reason: str


class CouponList(BaseModel):
    items: list[CouponOut]
    total: int
    page: int
    page_size: int


class HistoryEntry(BaseModel):
    at: dt.datetime
    what: str
    by: str
    note: str


# ----------------------------------------------------------------- reports
class RedemptionOut(BaseModel):
    """One use of a coupon on a bill (needs ``coupon_history:read``)."""
    id: int
    coupon_id: int
    lot_id: int
    lot_no: str
    serial: int
    code: str                       # partly hidden without coupon:print
    sale_id: int
    bill_no: str
    customer: str
    employee: str                   # who made the sale
    amount: Decimal
    eligible_amount: Decimal
    redeemed_at: dt.datetime
    redeemed_by_name: str
    reversed_at: dt.datetime | None
    reversed_by_name: str
    reversal_reason: str


class RedemptionList(BaseModel):
    items: list[RedemptionOut]
    total: int
    page: int
    page_size: int
    used: int                       # still in use on their bill
    reversed: int                   # given back by a cancelled bill
    discount: Decimal               # of those still in use


class FoundCoupon(BaseModel):
    id: int
    lot_id: int
    lot_no: str
    serial: int
    code: str                       # partly hidden without coupon:print
    amount: Decimal
    min_bill: Decimal | None
    valid_from: dt.date
    valid_until: dt.date
    description: str
    status: str
    generated_at: dt.datetime
    generated_by_name: str
    printed_at: dt.datetime | None
    cancelled_at: dt.datetime | None
    cancel_reason: str
    last_use: RedemptionOut | None  # its latest use; None without coupon_history:read


class FoundList(BaseModel):
    items: list[FoundCoupon]
    total: int
    page: int
    page_size: int
    details_hidden: bool            # bills and customers were left out


class ReportFigures(BaseModel):
    """generated = unprinted + waiting + unused + redeemed + expired + cancelled."""
    generated: int = 0
    unprinted: int = 0
    waiting: int = 0                # in a print nobody has answered yet
    unused: int = 0                 # printed and not used; in date, or not started yet
    redeemed: int = 0
    expired: int = 0                # printed or not
    cancelled: int = 0              # printed or not
    printed: int = 0                # confirmed as printed, whatever became of them
    discount: Decimal = Decimal("0.00")     # given on bills that still use a coupon


class ReportRow(ReportFigures):
    key: str
    day: dt.date
    lots: int
    lot_id: int | None = None       # a row of one lot
    lot_no: str = ""
    description: str = ""


class CouponReport(BaseModel):
    items: list[ReportRow]
    total: int
    page: int
    page_size: int
    lots: int
    totals: ReportFigures           # of every matching lot


# ----------------------------------------------------------------- printing
class PrintIn(_In):
    """``quantity`` prints the next unprinted coupons; ``coupon_ids`` with a reason reprints chosen ones."""
    quantity: int | None = Field(default=None, ge=1, le=MAX_PRINT)
    coupon_ids: list[Annotated[int, Field(ge=1)]] | None = Field(default=None, min_length=1, max_length=MAX_PRINT)
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _one_kind(self):
        if (self.quantity is None) == (self.coupon_ids is None):
            raise ValueError("Give either how many coupons to print, or which ones to reprint.")
        if self.coupon_ids is not None:
            if len(set(self.coupon_ids)) != len(self.coupon_ids):
                raise ValueError("A coupon is listed twice.")
            self.reason = _reason(self.reason)
        elif self.reason:
            raise ValueError("Only a reprint has a reason.")
        return self


class HandoverIn(_In):
    page_token: str = Field(pattern="^[A-Za-z0-9-]{16,64}$")


class OutcomeIn(_In):
    result: Literal["all", "some", "none"]
    not_printed: list[int] = Field(default_factory=list, max_length=MAX_PRINT)     # positions, for "some"
    note: str = Field(default="", max_length=500)


class PrintedValues(BaseModel):
    """Exactly what is on one coupon."""
    code: str
    lot_no: str
    serial: int
    amount: Decimal
    min_bill: Decimal | None
    issued_on: dt.date
    valid_from: dt.date
    valid_until: dt.date
    description: str


class PrintItemOut(BaseModel):
    position: int
    coupon_id: int
    values: PrintedValues
    result: str | None = None


class PrintPreview(BaseModel):
    """What Print would send now. Nothing is reserved."""
    lot_id: int
    lot_no: str
    kind: str
    design: CouponDesign
    shop_name: str
    items: list[PrintItemOut]


class PrintRequestOut(PrintPreview):
    id: int
    state: str
    reason: str
    note: str
    requested_by_name: str
    requested_at: dt.datetime
    handed_over_at: dt.datetime | None
    outcome_by_name: str
    outcome_at: dt.datetime | None


# ----------------------------------------------------------------- use on a bill
class CouponCheck(_In):
    """What Apply sends: the code and the bill as it stands on the screen. Saving checks everything again."""
    code: str = Field(min_length=1, max_length=40)
    bill_date: dt.date
    party_type: Literal["customer", "dealer"]
    b2b: bool = False
    discount_mode: Literal["none", "line", "percent", "final"] = "none"
    subtotal: Money


class CouponOffer(BaseModel):
    code: str
    amount: Decimal
    min_bill: Decimal | None
    valid_from: dt.date
    valid_until: dt.date
    description: str


class CouponOnBill(BaseModel):
    """What the saved bill and its invoice name the coupon."""
    code: str


class CouponBill(_In):
    """A new bill as Sales takes it, without any discount, and the coupon."""
    code: str = Field(min_length=1, max_length=40)
    bill: SaleCreate
