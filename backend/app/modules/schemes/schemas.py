"""Savings Scheme request and response shapes (Batch A). Money and grams are decimal strings in JSON."""
import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer

from app.common.money import Money
from app.modules.sales.schemas import InvoiceSeller

REASON_MIN = 5
REASON_MAX = 255
Kind = Literal["money", "weight"]
Adjustment = Literal["INR", "WEIGHT", "NO_WA_MC", "NO_WT_WA_MC"]
BonusType = Literal["none", "flat", "percent", "instalments"]
ChargeType = Literal["%", "flat"]
Credibility = Literal["good", "neutral", "poor"]
EntryKind = Literal["current", "late", "imported"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReasonIn(_In):
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


# ------------------------------------------------------------------ scheme types
class AdjustmentIn(_In):
    purity_id: int = Field(ge=1)
    wastage_charge: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)
    wastage_charge_type: ChargeType = "%"
    mc_charge: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)
    mc_charge_type: ChargeType = "flat"


class SchemeTypeIn(_In):
    name: str = Field(min_length=2, max_length=80)
    group_code: str = Field(min_length=2, max_length=8)
    kind: Kind
    months: int = Field(ge=1, le=60)
    min_due: Money = Field(gt=0)
    max_due: Money = Field(gt=0)
    bonus_type: BonusType = "none"
    bonus_value: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=3)
    late_rule: Literal["flexible", "within_days"] = "flexible"
    late_days: int | None = Field(default=None, ge=0, le=60)
    adjustment_type: Adjustment
    waive_purchase_wastage: bool = False
    refund_allowed: bool = False
    status: Literal["draft", "active", "stopped"] = "draft"
    remark: str = Field(default="", max_length=1000)
    adjustments: list[AdjustmentIn] = Field(default_factory=list, max_length=40)


class AdjustmentOut(BaseModel):
    purity_id: int
    purity_label: str
    purity_value: Decimal
    wastage_charge: Decimal
    wastage_charge_type: str
    mc_charge: Decimal
    mc_charge_type: str


class SchemeTypeOut(BaseModel):
    id: int
    name: str
    group_code: str
    kind: str
    months: int
    min_due: Decimal
    max_due: Decimal
    bonus_type: str
    bonus_value: Decimal
    late_rule: str
    late_days: int | None
    adjustment_type: str
    waive_purchase_wastage: bool
    refund_allowed: bool
    status: str
    remark: str
    adjustments: list[AdjustmentOut]
    chits: int                 # enrolments so far (any status)
    active_chits: int
    capacity_left: int         # Chit IDs still available in this group (of 9,999)
    terms_locked: bool         # chits exist: the money terms can no longer change
    created_at: dt.datetime


# ------------------------------------------------------------------ chits
class ChitCreate(_In):
    scheme_type_id: int = Field(ge=1)
    customer_id: int = Field(ge=1)
    instalment: Money = Field(gt=0)
    enrol_date: dt.date | None = None          # default today; an earlier date needs scheme:import
    employee_id: int | None = Field(default=None, ge=1)
    enrolment_type: str = Field(default="New", max_length=20)
    collection_type: str = Field(default="Direct", max_length=30)
    credibility: Credibility = "neutral"
    source_ref: str = Field(default="", max_length=40)
    remark: str = Field(default="", max_length=1000)


class ChitUpdate(_In):
    """Details that are not terms: the money terms of a chit never change."""
    employee_id: int | None = Field(default=None, ge=1)
    enrolment_type: str = Field(default="New", max_length=20)
    collection_type: str = Field(default="Direct", max_length=30)
    source_ref: str = Field(default="", max_length=40)
    remark: str = Field(default="", max_length=1000)


class CredibilityIn(_In):
    credibility: Credibility
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class DueOffsetIn(_In):
    due_offset: int = Field(ge=0, le=60)
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class ChitRow(BaseModel):
    id: int
    chit_no: str
    group_code: str
    scheme_type_id: int
    scheme_name: str
    kind: str
    adjustment_type: str
    customer_id: int
    customer_name: str
    customer_mobile: str
    employee_name: str
    enrol_date: dt.date
    maturity_date: dt.date
    months: int
    instalment: Decimal
    dues_paid: int
    dues_overdue: int
    overdue_amount: Decimal = Decimal("0")   # dues_overdue x instalment
    principal: Decimal
    grams: Decimal | None
    credibility: str
    collection_type: str
    status: str
    progress: str              # "Overdue 2", "Fully paid – awaiting maturity", "Maturity reached – 1 due open" ...
    gift_status: str           # "Issued" / "Not issued"
    disb_no: str = ""          # closed: the active Dis. ID
    source_ref: str
    created_at: dt.datetime


class PagedChits(BaseModel):
    items: list[ChitRow]
    total: int
    page: int
    page_size: int
    summary: dict


class PaymentIn(_In):
    payment_date: dt.date | None = None         # default today
    instalments: int = Field(default=1, ge=1, le=60)
    amount: Money = Field(gt=0)
    rate: Money | None = Field(default=None, gt=0)          # Weight: default the day's 99.9 rate
    grams: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)  # imported only
    mode: str = Field(max_length=30)
    reference: str = Field(default="", max_length=60)
    agent_id: int | None = Field(default=None, ge=1)
    counter_no: str = Field(default="", max_length=20)
    collection_type: str = Field(default="Direct", max_length=30)
    remarks: str = Field(default="", max_length=1000)
    entry_kind: EntryKind = "current"
    source_ref: str = Field(default="", max_length=40)


class PaymentCorrect(_In):
    """The whole corrected receipt: every field, changed or not, plus the reason."""
    payment_date: dt.date
    instalments: int = Field(ge=1, le=60)
    amount: Money = Field(gt=0)
    rate: Money | None = Field(default=None, gt=0)
    grams: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)  # imported only
    mode: str = Field(max_length=30)
    reference: str = Field(default="", max_length=60)
    agent_id: int | None = Field(default=None, ge=1)
    counter_no: str = Field(default="", max_length=20)
    collection_type: str = Field(default="Direct", max_length=30)
    remarks: str = Field(default="", max_length=1000)
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class PaymentOut(BaseModel):
    id: int
    receipt_no: str | None
    chit_id: int
    payment_date: dt.date
    entered_on: dt.date
    posting_date: dt.date | None
    entry_kind: str
    instalments: int
    due_from: int | None        # dues settled (active payments only)
    due_to: int | None
    amount: Decimal
    rate: Decimal | None
    grams: Decimal | None
    mode: str
    reference: str
    agent_id: int | None
    agent_name: str
    counter_no: str
    collection_type: str
    remarks: str
    source_ref: str
    status: str
    version: int
    cancel_reason: str
    created_by_name: str
    created_at: dt.datetime


class PaymentVersionOut(BaseModel):
    version: int
    payment_date: dt.date
    instalments: int
    amount: Decimal
    rate: Decimal | None
    grams: Decimal | None
    mode: str
    reference: str
    agent_name: str
    counter_no: str
    collection_type: str
    remarks: str
    reason: str
    created_by_name: str
    created_at: dt.datetime


class GiftIn(_In):
    # One of: a tagged piece from stock, a gift item the shop buys, or (as before) a description.
    item: str = Field(default="", max_length=120)
    tag_number: str = Field(default="", max_length=60)
    gift_item_id: int | None = Field(default=None, ge=1)
    unit_cost: Money | None = Field(default=None, ge=0)      # of a gift item, when it is not the usual cost
    quantity: int = Field(default=1, ge=1, le=100)
    issue_date: dt.date | None = None
    employee_id: int | None = Field(default=None, ge=1)
    remarks: str = Field(default="", max_length=1000)

    @model_serializer(mode="wrap")
    def _as_before(self, handler):
        """The new fields count only when used, so other requests keep the hash they always had."""
        return {k: v for k, v in handler(self).items() if v or k not in ("tag_number", "gift_item_id", "unit_cost")}


class GiftOut(BaseModel):
    id: int
    tagged: bool = False
    item: str
    quantity: int
    issue_date: dt.date
    employee_name: str
    remarks: str
    status: str
    cancel_reason: str


class EventOut(BaseModel):
    event_no: int
    kind: str
    date: dt.date
    reason: str
    details: dict | None
    actor_name: str
    created_at: dt.datetime


class ChitDetail(ChitRow):
    customer_address: str
    employee_id: int | None
    enrolment_type: str
    bonus_type: str
    bonus_value: Decimal
    late_rule: str
    late_days: int | None
    waive_purchase_wastage: bool
    refund_allowed: bool
    due_offset: int
    remark: str
    receipts: int
    rounding_bound: Decimal | None       # Weight: most the grams differ from the unrounded total
    next_due_no: int | None
    next_due_date: dt.date | None
    instalments_complete: bool
    maturity_reached: bool
    adjustments: list[AdjustmentOut]
    payments: list[PaymentOut]
    gifts: list[GiftOut]
    events: list[EventOut]
    cancel_reason: str
    disbursement: "DisbursementOut | None" = None
    past_disbursements: list[str] = []       # cancelled Dis. IDs of this chit


class RateOut(BaseModel):
    date: dt.date
    rate: Decimal | None        # the day's 99.9 rate, None when not set


class PaymentReceipt(BaseModel):
    seller: InvoiceSeller
    show_rate: bool              # print the silver rate (print setting; the rate itself is saved data)
    receipt_no: str
    payment_id: int
    status: str
    chit_no: str
    scheme_name: str
    kind: str
    customer_name: str
    customer_mobile: str
    customer_address: str
    payment_date: dt.date
    entered_on: dt.date
    entry_kind: str
    instalments: int
    due_from: int | None
    due_to: int | None
    months: int
    amount: Decimal
    rate: Decimal | None
    grams: Decimal | None
    mode: str
    reference: str
    agent_name: str
    principal: Decimal           # totals of the chit's active payments, this one included
    total_grams: Decimal | None
    dues_paid: int
    maturity_date: dt.date
    version: int
    cancel_reason: str


class PassbookRow(BaseModel):
    receipt_no: str
    payment_date: dt.date
    due_from: int | None
    due_to: int | None
    amount: Decimal
    rate: Decimal | None
    grams: Decimal | None
    mode: str
    status: str
    cumulative_amount: Decimal
    cumulative_grams: Decimal | None


class Passbook(BaseModel):
    seller: InvoiceSeller
    show_rate: bool              # print the silver rate (print setting; the rate itself is saved data)
    chit_no: str
    scheme_name: str
    kind: str
    adjustment_type: str
    customer_name: str
    customer_mobile: str
    customer_address: str
    enrol_date: dt.date
    maturity_date: dt.date
    months: int
    instalment: Decimal
    bonus_text: str
    status: str
    rows: list[PassbookRow]
    principal: Decimal
    grams: Decimal | None
    dues_paid: int
    printed_on: dt.date


# ------------------------------------------------------------------ Batch B: closure
class ClosureOption(BaseModel):
    basis: str                   # INR / WEIGHT
    principal: Decimal           # ₹ or g, by basis
    bonus: Decimal
    offer: Decimal
    value_inr: Decimal | None    # INR basis: the ₹ the customer can use
    grams: Decimal | None        # WEIGHT basis: the grams the customer can use


class ClosurePreview(BaseModel):
    chit_id: int
    chit_no: str
    kind: str
    closure_type: str            # maturity / early (derived, never chosen)
    instalments_complete: bool
    maturity_reached: bool
    late_dues: list[int]
    bonus_eligible: bool
    bonus_reason: str            # why no bonus, when there is none
    principal_cost: Decimal      # ₹ collected
    principal_grams: Decimal | None
    bonus: Decimal               # ₹ (Money) or g (Weight), earned only when eligible
    rate: Decimal | None         # the day's 99.9 rate (Weight)
    options: list[ClosureOption]
    blocked: str                 # why the chit cannot be closed now ("" = it can)


class CloseIn(_In):
    closure_type: Literal["maturity", "early"]        # must match the server's own finding
    basis: Literal["INR", "WEIGHT"]
    rate: Money | None = Field(default=None, gt=0)    # Weight: default the day's 99.9 rate
    offer_amount: Money = Field(default=Decimal("0"), ge=0)
    offer_reason: str = Field(default="", max_length=255)
    disbursement_type: Literal["sale", "new_advance"] = "sale"
    employee_id: int | None = Field(default=None, ge=1)
    remarks: str = Field(default="", max_length=1000)


class RefundIn(_In):
    mode: str = Field(max_length=30)
    reference: str = Field(default="", max_length=60)
    reason: str = Field(min_length=REASON_MIN, max_length=REASON_MAX)


class EntryOut(BaseModel):
    id: int
    kind: str
    entry_date: dt.date
    offer: Decimal
    bonus: Decimal
    principal: Decimal
    cost: Decimal
    forfeited_offer: Decimal
    forfeited_bonus: Decimal
    amount: Decimal
    rate: Decimal | None
    mode: str
    reference: str
    source_type: str
    source_id: int | None
    source_ref: str
    reverses_id: int | None
    reversed: bool
    reason: str
    created_by_name: str
    created_at: dt.datetime


class DisbursementOut(BaseModel):
    id: int
    disb_no: str
    chit_id: int
    disb_date: dt.date
    closure_type: str
    basis: str
    disbursement_type: str
    rate: Decimal | None
    employee_name: str
    principal_cost: Decimal
    principal_grams: Decimal | None
    principal_open: Decimal
    bonus_eligible: bool
    bonus_open: Decimal
    bonus_value: Decimal
    offer_amount: Decimal
    offer_reason: str
    offer_left: Decimal
    bonus_left: Decimal
    principal_left: Decimal
    cost_left: Decimal
    available_inr: Decimal | None     # INR basis: offer + bonus + principal left
    available_grams: Decimal | None   # WEIGHT basis: bonus + principal grams left (offer ₹ apart)
    use_status: str                   # Completed / Partially Used / Used / Refunded / Cancelled
    remarks: str
    status: str
    cancel_reason: str
    can_cancel: bool
    refundable: Decimal | None        # what a refund would pay now (None: refunds not allowed)
    entries: list[EntryOut]
    created_by_name: str
    created_at: dt.datetime


class DisbursementVoucher(BaseModel):
    seller: InvoiceSeller
    show_rate: bool              # print the silver rate (print setting; the rate itself is saved data)
    disbursement: DisbursementOut
    chit_no: str
    scheme_name: str
    kind: str
    adjustment_type: str
    customer_name: str
    customer_mobile: str
    customer_address: str
    enrol_date: dt.date
    maturity_date: dt.date
    months: int
    dues_paid: int


ChitDetail.model_rebuild()


# ------------------------------------------------------------------ Batch C: redemption
class TransferIn(_In):
    order_id: int = Field(ge=1)
    amount: Money = Field(gt=0)


class OpenDisbursement(BaseModel):
    """A disbursement a customer can use now (the Sales and Order pickers)."""
    id: int
    disb_no: str
    chit_id: int
    chit_no: str
    scheme_name: str
    basis: str
    adjustment_type: str          # effective (an early closure redeems as INR)
    waives: bool
    available_inr: Decimal | None
    available_grams: Decimal | None
    offer_left: Decimal
    value_today: Decimal | None   # ₹ at today's 99.9 rate (Weight)
    rate_today: Decimal | None


# ================================================================== Batch D: reports, statement, dashboard
class SchemePaged(BaseModel):
    """A scheme report page: the rows of the page, every matching row's count and the totals of all of them."""
    total: int
    items: list
    summary: dict = {}


class CollectionRow(BaseModel):
    id: int
    receipt_no: str
    chit_id: int
    chit_no: str
    customer_id: int
    customer_name: str
    scheme_name: str
    kind: str
    entry_kind: str
    payment_date: dt.date
    entered_on: dt.date
    posting_date: dt.date | None
    instalments: int
    amount: Decimal
    rate: Decimal | None
    grams: Decimal | None
    mode: str
    reference: str
    agent_name: str
    version: int
    status: str
    source_ref: str


class ClosureRow(BaseModel):
    id: int
    disb_no: str
    disb_date: dt.date
    chit_id: int
    chit_no: str
    customer_name: str
    scheme_name: str
    kind: str
    closure_type: str
    basis: str
    rate: Decimal | None
    principal_cost: Decimal
    principal_grams: Decimal | None
    principal_open: Decimal
    bonus_open: Decimal
    bonus_value: Decimal
    offer_amount: Decimal
    employee_name: str
    status: str
    cancel_reason: str


class MovementRow(BaseModel):
    id: int
    entry_date: dt.date
    kind: str              # use / reversal / refund
    disbursement_id: int
    disb_no: str
    basis: str
    chit_id: int
    chit_no: str
    customer_name: str
    source_type: str       # sale / order / ""
    source_id: int | None
    reference: str
    amount: Decimal        # ₹ given (use), returned (reversal) or paid out (refund)
    grams: Decimal | None  # Weight basis: bonus + principal grams
    offer: Decimal
    bonus: Decimal
    principal: Decimal
    cost: Decimal
    waiver: Decimal
    rounding: Decimal
    rate: Decimal | None
    mode: str
    reversed: bool


class UnusedRow(BaseModel):
    id: int
    disb_no: str
    disb_date: dt.date
    age_days: int
    chit_id: int
    chit_no: str
    customer_id: int
    customer_name: str
    customer_mobile: str
    closure_type: str
    basis: str
    offer_left: Decimal
    bonus_left: Decimal
    principal_left: Decimal
    cost_left: Decimal
    available_inr: Decimal | None
    available_grams: Decimal | None
    value_today: Decimal | None


class GiftRow(BaseModel):
    id: int
    issue_date: dt.date
    # Given with a chit, or with a sale bill (GST Phase 1B).
    chit_id: int | None
    chit_no: str
    sale_id: int | None = None
    bill_no: str = ""
    customer_name: str
    scheme_name: str
    item: str
    hsn_code: str = ""
    tagged: bool = False
    unit_cost: Decimal | None = None      # holders of the cost permission only
    gst_cost: Decimal | None = None       # GST in cost of the piece given (GST Phase 2)
    gst_amount: Decimal | None = None
    quantity: int
    employee_name: str
    remarks: str
    status: str


class EmployeeRow(BaseModel):
    employee: str
    enrolments: int
    enrolled_instalment: Decimal    # Σ instalment of the chits enrolled
    receipts: int
    collected: Decimal
    grams: Decimal
    closures: int


class LiabilityRow(BaseModel):
    chit_id: int
    chit_no: str
    customer_id: int
    customer_name: str
    scheme_name: str
    kind: str
    state: str                      # open / matured / closed
    state_label: str
    disb_no: str
    principal_cost: Decimal         # ₹ collected (cost basis of the principal still held)
    principal_grams: Decimal | None
    bonus: Decimal                  # ₹ or g (by unit)
    bonus_unit: str                 # INR / g
    bonus_unrecognised: Decimal     # P11: earned on a matured, unclosed chit (₹ value); P&L only at closure
    offer: Decimal
    opening_inr: Decimal            # closed, INR basis: principal + bonus + offer at closure
    used_inr: Decimal               # uses less reversals (₹ given)
    refunded_inr: Decimal
    forfeited_inr: Decimal
    available_inr: Decimal          # ₹ still owed (money chits, INR disbursements, offers)
    available_grams: Decimal        # grams still owed (Weight)
    value_inr: Decimal | None       # available grams at the as-of rate
    unrealised: Decimal | None      # value - cost basis of those grams


class StatementRow(BaseModel):
    date: dt.date
    chit_id: int
    chit_no: str
    document: str
    description: str
    cash: Decimal                   # money actually received (+) or paid out (-)
    inr: Decimal                    # entitlement change in ₹
    grams: Decimal                  # entitlement change in grams
    balance_inr: Decimal            # the chit's entitlement after this row
    balance_grams: Decimal
    status: str = ""                # voided / cancelled / reversed


class CustomerStatement(BaseModel):
    customer_id: int
    chits: list[ChitRow]
    rows: list[StatementRow]
    received: Decimal
    refunded: Decimal
    available_inr: Decimal
    available_grams: Decimal


class SchemeDashboard(BaseModel):
    date_from: dt.date
    date_to: dt.date
    active_chits: int
    active_money: int
    active_weight: int
    today_receipts: int
    today_amount: Decimal
    today_grams: Decimal
    period_receipts: int
    period_amount: Decimal
    period_grams: Decimal
    overdue_chits: int
    overdue_dues: int
    overdue_amount: Decimal
    maturing_chits: int             # active, maturity in the next 30 days
    matured_unclosed: int           # active, maturity date reached
    unused_disbursements: int
    unused_inr: Decimal
    unused_grams: Decimal
    money_held: Decimal             # active Money chits: principal
    weight_held: Decimal            # active Weight chits: grams
    weight_cost: Decimal            # ₹ collected for those grams
    weight_value: Decimal | None    # at today's 99.9 rate
    rate_today: Decimal | None
    pending_gifts: int              # active chits with no gift issued
