"""Savings Scheme (owner-approved 2026-12-23, docs/SAVINGS_SCHEME.md). Batch A: the foundation.

* ``scheme_types``             the template of a scheme: Money or Weight, months, instalment range, bonus,
                               lateness rule, Adjustment Type, wastage option, refund policy, status.
* ``scheme_type_adjustments``  the purity table of a waiver type: what a scheme customer still pays on the
                               covered metal (wastage and MC; % of the covered metal value or ₹ per gram).
* ``scheme_chits``             one customer's enrolment. Chit ID = Group Code + exactly 4 digits. Every
                               financial term is COPIED here at enrolment and never changes afterwards.
* ``scheme_chit_adjustments``  the chit's own copy of the purity table.
* ``scheme_events``            the chit's history, and the Idempotency-Key of every write.
* ``scheme_payments``          one row per receipt (the current version). Several whole instalments per
                               receipt; a Weight receipt converts its whole amount once (3 dp, half-up).
* ``scheme_payment_versions``  every version of every receipt (corrections never overwrite history).
* ``scheme_gift_issues``       gifts handed to a member or, since GST Phase 1B, with a sale bill.
* ``scheme_disbursements``     Batch B: the closure of a chit (Dis. ID). It freezes the closing figures and
                               keeps what is left in three parts (offer, bonus, principal) plus the cost basis
                               of the principal; one active disbursement per chit.
* ``scheme_disbursement_entries``  every movement out of (or back into) a disbursement: refunds (Batch B),
                               uses on bills and orders and their reversals (Batch C).

Money is never revenue: collections are a liability held for the customer. Saved grams are an
entitlement, never Shop Metal Stock.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.common.models import AuditMixin, OfBranchMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base

_MONEY = Numeric(14, 2)
_WT = Numeric(12, 3)
_ZERO = Decimal("0")

MONEY = "money"
WEIGHT = "weight"
KINDS = (MONEY, WEIGHT)

INR = "INR"
WT = "WEIGHT"
NO_WA_MC = "NO_WA_MC"
NO_WT_WA_MC = "NO_WT_WA_MC"
ADJUSTMENTS = (INR, WT, NO_WA_MC, NO_WT_WA_MC)
ADJUSTMENTS_OF = {MONEY: (INR, NO_WA_MC), WEIGHT: (WT, NO_WT_WA_MC)}
WAIVER_TYPES = (NO_WA_MC, NO_WT_WA_MC)

BONUS_NONE = "none"
BONUS_FLAT = "flat"              # ₹ (Money) or grams (Weight)
BONUS_PERCENT = "percent"        # % of the principal (₹ or grams)
BONUS_INSTALMENTS = "instalments"  # N instalments (Weight: average grams per instalment x N)
BONUS_TYPES = (BONUS_NONE, BONUS_FLAT, BONUS_PERCENT, BONUS_INSTALMENTS)

LATE_FLEXIBLE = "flexible"
LATE_WITHIN = "within_days"
LATE_RULES = (LATE_FLEXIBLE, LATE_WITHIN)

DRAFT = "draft"
ACTIVE = "active"
STOPPED = "stopped"
TYPE_STATUSES = (DRAFT, ACTIVE, STOPPED)

CHARGE_PCT = "%"
CHARGE_FLAT = "flat"
CHARGE_TYPES = (CHARGE_PCT, CHARGE_FLAT)

CHIT_ACTIVE = "active"
CHIT_CLOSED = "closed"
CHIT_CANCELLED = "cancelled"
CHIT_STATUSES = (CHIT_ACTIVE, CHIT_CLOSED, CHIT_CANCELLED)

CREDIBILITY = ("good", "neutral", "poor")

CURRENT = "current"      # received today; Day Book on the payment date
LATE = "late"            # received earlier, entered now; Day Book on the entry date, marked "entered later"
IMPORTED = "imported"    # history from the old system; never in the Day Book; recorded grams kept
ENTRY_KINDS = (CURRENT, LATE, IMPORTED)

PAY_ACTIVE = "active"
PAY_CANCELLED = "cancelled"   # voided: entered by mistake, never received (not a refund)

GIFT_ISSUED = "issued"
GIFT_CANCELLED = "cancelled"

CLOSE_MATURITY = "maturity"
CLOSE_EARLY = "early"
BASIS_INR = "INR"
BASIS_WEIGHT = "WEIGHT"
USE_SALE = "sale"
USE_NEW_ADVANCE = "new_advance"
DISB_ACTIVE = "active"
DISB_CANCELLED = "cancelled"
E_REFUND = "refund"
E_USE = "use"
E_REVERSAL = "reversal"
SRC_SALE = "sale"
SRC_ORDER = "order"
SCHEME_MODE = "Chit"       # the non-cash mode of a scheme payment on a bill or an order advance

SERIAL_DIGITS = 4
SERIAL_MAX = 9999


class SchemeType(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "scheme_types"
    __table_args__ = (
        CheckConstraint("kind IN ('money', 'weight')", name="kind_valid"),
        CheckConstraint("status IN ('draft', 'active', 'stopped')", name="status_valid"),
        CheckConstraint("(kind = 'money' AND adjustment_type IN ('INR', 'NO_WA_MC')) OR "
                        "(kind = 'weight' AND adjustment_type IN ('WEIGHT', 'NO_WT_WA_MC'))", name="adjustment_valid"),
        CheckConstraint("bonus_type IN ('none', 'flat', 'percent', 'instalments')", name="bonus_type_valid"),
        CheckConstraint("late_rule IN ('flexible', 'within_days')", name="late_rule_valid"),
        CheckConstraint("months >= 1 AND months <= 60", name="months_valid"),
        CheckConstraint("min_due > 0 AND max_due >= min_due", name="due_range_valid"),
        CheckConstraint("bonus_value >= 0", name="bonus_value_valid"),
    )

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    group_code: Mapped[str] = mapped_column(String(12), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    months: Mapped[int] = mapped_column(Integer, nullable=False)
    min_due: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    max_due: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    bonus_type: Mapped[str] = mapped_column(String(12), nullable=False, default=BONUS_NONE)
    bonus_value: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    late_rule: Mapped[str] = mapped_column(String(12), nullable=False, default=LATE_FLEXIBLE)
    late_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    adjustment_type: Mapped[str] = mapped_column(String(12), nullable=False)
    waive_purchase_wastage: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    refund_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False, default=DRAFT, index=True)
    remark: Mapped[str] = mapped_column(Text, default="", server_default="")

    adjustments: Mapped[list["SchemeTypeAdjustment"]] = relationship(
        back_populates="scheme_type", order_by="SchemeTypeAdjustment.id", lazy="selectin", cascade="all, delete-orphan")


class _Charges:
    """What a scheme customer still pays on the covered metal of one purity (0 = fully waived)."""
    wastage_charge: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    wastage_charge_type: Mapped[str] = mapped_column(String(4), nullable=False, default=CHARGE_PCT)
    mc_charge: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    mc_charge_type: Mapped[str] = mapped_column(String(4), nullable=False, default=CHARGE_FLAT)


class SchemeTypeAdjustment(_Charges, PKMixin, Base):
    __tablename__ = "scheme_type_adjustments"
    __table_args__ = (
        UniqueConstraint("scheme_type_id", "purity_id", name="uq_scheme_type_adjustments_purity"),
        CheckConstraint("wastage_charge >= 0 AND mc_charge >= 0", name="charges_positive"),
        CheckConstraint("wastage_charge_type IN ('%', 'flat') AND mc_charge_type IN ('%', 'flat')", name="charge_types_valid"),
    )

    scheme_type_id: Mapped[int] = mapped_column(ForeignKey("scheme_types.id"), nullable=False, index=True)
    purity_id: Mapped[int] = mapped_column(ForeignKey("purities.id"), nullable=False)

    scheme_type: Mapped[SchemeType] = relationship(back_populates="adjustments")


class SchemeChit(PKMixin, TimestampMixin, AuditMixin, Base):
    __tablename__ = "scheme_chits"
    __table_args__ = (
        Index("ix_scheme_chits_branch_id_enrol_date", "branch_id", "enrol_date"),
        UniqueConstraint("group_code", "serial", name="uq_scheme_chits_group_serial"),
        CheckConstraint("serial >= 1 AND serial <= 9999", name="serial_valid"),
        CheckConstraint("status IN ('active', 'closed', 'cancelled')", name="status_valid"),
        CheckConstraint("credibility IN ('good', 'neutral', 'poor')", name="credibility_valid"),
        CheckConstraint("instalment > 0", name="instalment_positive"),
        CheckConstraint("due_offset >= 0", name="due_offset_valid"),
        CheckConstraint("kind IN ('money', 'weight')", name="kind_valid"),
    )

    chit_no: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    group_code: Mapped[str] = mapped_column(String(12), nullable=False)
    serial: Mapped[int] = mapped_column(Integer, nullable=False)
    scheme_type_id: Mapped[int] = mapped_column(ForeignKey("scheme_types.id"), nullable=False, index=True)
    scheme_name: Mapped[str] = mapped_column(String(80), nullable=False)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    customer_name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_mobile: Mapped[str] = mapped_column(String(20), default="", server_default="")
    customer_address: Mapped[str] = mapped_column(Text, default="", server_default="")
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    employee_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    enrol_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    maturity_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    enrolment_type: Mapped[str] = mapped_column(String(20), default="New", server_default="New")
    collection_type: Mapped[str] = mapped_column(String(30), default="Direct", server_default="Direct")
    # The terms, copied from the scheme type at enrolment (immutable).
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    months: Mapped[int] = mapped_column(Integer, nullable=False)
    instalment: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    bonus_type: Mapped[str] = mapped_column(String(12), nullable=False)
    bonus_value: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)
    late_rule: Mapped[str] = mapped_column(String(12), nullable=False)
    late_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    adjustment_type: Mapped[str] = mapped_column(String(12), nullable=False)
    waive_purchase_wastage: Mapped[bool] = mapped_column(Boolean, nullable=False)
    refund_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    terms: Mapped[dict] = mapped_column(JSON, nullable=False)          # the whole snapshot, as shown at enrolment
    # Update Due No: instalments settled before the chit's records here (imported chits), audited.
    due_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    credibility: Mapped[str] = mapped_column(String(8), nullable=False, default="neutral", server_default="neutral")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=CHIT_ACTIVE, index=True)
    source_ref: Mapped[str] = mapped_column(String(40), default="", server_default="")   # the old system's Chit ID
    remark: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")

    adjustments: Mapped[list["SchemeChitAdjustment"]] = relationship(order_by="SchemeChitAdjustment.id", lazy="selectin")


class SchemeChitAdjustment(_Charges, PKMixin, Base):
    __tablename__ = "scheme_chit_adjustments"
    __table_args__ = (UniqueConstraint("chit_id", "purity_id", name="uq_scheme_chit_adjustments_purity"),)

    chit_id: Mapped[int] = mapped_column(ForeignKey("scheme_chits.id"), nullable=False, index=True)
    purity_id: Mapped[int] = mapped_column(ForeignKey("purities.id"), nullable=False)
    purity_label: Mapped[str] = mapped_column(String(40), default="", server_default="")
    purity_value: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)


class SchemeEvent(PKMixin, OfBranchMixin, Base):
    __tablename__ = "scheme_events"
    __table_args__ = (Index("ix_scheme_events_branch_id_event_date", "branch_id", "event_date"),
                      UniqueConstraint("chit_id", "event_no", name="uq_scheme_events_chit_event_no"))

    chit_id: Mapped[int] = mapped_column(ForeignKey("scheme_chits.id"), nullable=False, index=True)
    event_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    event_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), default="", server_default="")
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class _PaymentFigures:
    """The figures of one version of a receipt."""
    payment_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    instalments: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    rate: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)       # Weight: ₹ per gram (99.9)
    grams: Mapped[Decimal | None] = mapped_column(_WT, nullable=True)         # Weight: round3(amount / rate)
    mode: Mapped[str] = mapped_column(String(30), nullable=False)
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="")
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    agent_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    counter_no: Mapped[str] = mapped_column(String(20), default="", server_default="")
    collection_type: Mapped[str] = mapped_column(String(30), default="Direct", server_default="Direct")
    remarks: Mapped[str] = mapped_column(Text, default="", server_default="")


class SchemePayment(_PaymentFigures, PKMixin, OfBranchMixin, Base):
    __tablename__ = "scheme_payments"
    __table_args__ = (
        CheckConstraint("entry_kind IN ('current', 'late', 'imported')", name="entry_kind_valid"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("amount > 0 AND instalments >= 1", name="amount_positive"),
        CheckConstraint("(rate IS NULL AND grams IS NULL) OR (rate > 0 AND grams > 0)", name="weight_figures"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    receipt_no: Mapped[str | None] = mapped_column(String(24), nullable=True, unique=True)  # none for imported rows
    chit_id: Mapped[int] = mapped_column(ForeignKey("scheme_chits.id"), nullable=False, index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("scheme_events.id"), nullable=False)
    entry_kind: Mapped[str] = mapped_column(String(10), nullable=False)
    entered_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    # The Day Book date: the payment date (current), the entry date (late), none (imported).
    posting_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True, index=True)
    source_ref: Mapped[str] = mapped_column(String(40), default="", server_default="")   # old system's receipt no
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=PAY_ACTIVE, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class SchemePaymentVersion(_PaymentFigures, PKMixin, Base):
    __tablename__ = "scheme_payment_versions"
    __table_args__ = (UniqueConstraint("payment_id", "version", name="uq_scheme_payment_versions_version"),)

    payment_id: Mapped[int] = mapped_column(ForeignKey("scheme_payments.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    event_id: Mapped[int] = mapped_column(ForeignKey("scheme_events.id"), nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class SchemeGiftIssue(PKMixin, OfBranchMixin, Base):
    __tablename__ = "scheme_gift_issues"
    __table_args__ = (
        Index("ix_scheme_gift_issues_branch_id_issue_date", "branch_id", "issue_date"),
        CheckConstraint("quantity >= 1", name="quantity_positive"),
        CheckConstraint("status IN ('issued', 'cancelled')", name="status_valid"),
        CheckConstraint("(chit_id IS NULL) <> (sale_id IS NULL)", name="one_source"),
        CheckConstraint("product_id IS NULL OR (quantity = 1 AND gift_item_id IS NULL)", name="one_piece"),
        CheckConstraint("(unit_cost IS NULL OR unit_cost >= 0) AND (gst_rate IS NULL OR gst_rate >= 0) "
                        "AND (gst_amount IS NULL OR gst_amount >= 0)", name="amounts_not_negative"),
        Index("ux_scheme_gift_issues_piece", "product_id", unique=True,
              sqlite_where=text("status = 'issued'"), postgresql_where=text("status = 'issued'")),
    )

    # A gift to a scheme member, or (GST Phase 1B) with a sale bill: one register for both.
    chit_id: Mapped[int | None] = mapped_column(ForeignKey("scheme_chits.id"), nullable=True, index=True)
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"), nullable=True, index=True)
    gift_item_id: Mapped[int | None] = mapped_column(ForeignKey("gift_items.id"), nullable=True, index=True)
    # A tagged piece from stock: its status is "gifted" while the gift stands.
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    hsn_code: Mapped[str] = mapped_column(String(8), default="", server_default="", nullable=False)
    recipient_name: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    # Kept as they were on the day; empty = not recorded, never taken as 0.
    unit_cost: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    gst_cost: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=Decimal("0"), server_default="0")   # GST in cost of the piece
    gst_rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    gst_amount: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    item: Mapped[str] = mapped_column(String(120), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    issue_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    employee_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    remarks: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=GIFT_ISSUED)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class SchemeDisbursement(PKMixin, TimestampMixin, AuditMixin, Base):
    """The closure of a chit. Basis INR: the three parts are in ₹. Basis WEIGHT: bonus and principal are
    grams, the offer is ₹. ``cost_left`` is the ₹ actually collected for the principal still unused
    (a Weight refund pays exactly that, P10)."""
    __tablename__ = "scheme_disbursements"
    __table_args__ = (
        Index("uq_scheme_disbursements_active", "chit_id", unique=True,
              sqlite_where=text("status = 'active'"), postgresql_where=text("status = 'active'")),
        CheckConstraint("closure_type IN ('maturity', 'early')", name="closure_type_valid"),
        CheckConstraint("basis IN ('INR', 'WEIGHT')", name="basis_valid"),
        CheckConstraint("disbursement_type IN ('sale', 'new_advance')", name="disbursement_type_valid"),
        CheckConstraint("status IN ('active', 'cancelled')", name="status_valid"),
        CheckConstraint("offer_left >= 0 AND bonus_left >= 0 AND principal_left >= 0 AND cost_left >= 0",
                        name="balances_positive"),
        CheckConstraint("offer_left <= offer_amount AND cost_left <= principal_cost", name="balances_bounded"),
        CheckConstraint("closure_type = 'maturity' OR (bonus_open = 0 AND offer_amount = 0 AND basis = 'INR')",
                        name="early_is_principal_only"),
    )

    disb_no: Mapped[str] = mapped_column(String(24), nullable=False, unique=True)
    chit_id: Mapped[int] = mapped_column(ForeignKey("scheme_chits.id"), nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    disb_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    closure_type: Mapped[str] = mapped_column(String(10), nullable=False)
    basis: Mapped[str] = mapped_column(String(8), nullable=False)
    disbursement_type: Mapped[str] = mapped_column(String(12), nullable=False, default=USE_SALE)
    rate: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)          # closing 99.9 rate (Weight)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    employee_name: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # Frozen at closure.
    principal_cost: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)       # ₹ collected
    principal_grams: Mapped[Decimal | None] = mapped_column(_WT, nullable=True)   # Weight chits
    principal_open: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False)   # ₹ or g, by basis
    bonus_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    bonus_open: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)  # ₹ or g
    bonus_value: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)  # ₹ recognised at closure
    offer_amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    offer_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    # What is left.
    offer_left: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    bonus_left: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    principal_left: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    cost_left: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    remarks: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default=DISB_ACTIVE, index=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SchemeDisbursementEntry(PKMixin, OfBranchMixin, Base):
    """One movement of a disbursement. Out (refund, use): positive parts. Back (reversal): the parts of
    the entry it reverses, returned exactly. ``amount`` is the ₹ value given (or paid out)."""
    __tablename__ = "scheme_disbursement_entries"
    __table_args__ = (
        CheckConstraint("kind IN ('refund', 'use', 'reversal')", name="kind_valid"),
        CheckConstraint("offer >= 0 AND bonus >= 0 AND principal >= 0 AND cost >= 0 AND amount >= 0",
                        name="parts_positive"),
        UniqueConstraint("reverses_id", name="uq_scheme_disbursement_entries_reverses"),
    )

    disbursement_id: Mapped[int] = mapped_column(ForeignKey("scheme_disbursements.id"), nullable=False, index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("scheme_events.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    entry_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    offer: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    bonus: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    principal: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    cost: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)      # cost basis of the principal part
    # Batch C (P6): on a use, the ₹ rounding difference of grams (amount - round2(grams x rate), stored, never
    # recalculated), the wastage / MC waived before GST on the bill (a line discount, never a payment), the fine
    # grams it covered, and the per-line working.
    rounding: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    waiver: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO, server_default="0")
    covered_grams: Mapped[Decimal] = mapped_column(_WT, nullable=False, default=_ZERO, server_default="0")
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    forfeited_offer: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    forfeited_bonus: Mapped[Decimal] = mapped_column(Numeric(14, 3), nullable=False, default=_ZERO)
    amount: Mapped[Decimal] = mapped_column(_MONEY, nullable=False, default=_ZERO)
    rate: Mapped[Decimal | None] = mapped_column(_MONEY, nullable=True)
    mode: Mapped[str] = mapped_column(String(30), default="", server_default="")
    reference: Mapped[str] = mapped_column(String(60), default="", server_default="")
    source_type: Mapped[str] = mapped_column(String(12), default="", server_default="")   # sale / order (Batch C)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("scheme_disbursement_entries.id"), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
