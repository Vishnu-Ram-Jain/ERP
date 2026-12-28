"""Coupon Code tables (ERP-DEV-094, owner approval 2026-12-21; docs/COUPON_MODULE.md section 3).

Seven tables, none of which changes an existing one. Counts and the states Valid / Expired are always worked out from
the coupons, never stored. The triggers below let the database itself refuse what must never happen: deleting a row,
changing a code, moving a printed coupon to other terms, changing a cancelled coupon or a recorded print answer.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, DDL, Date, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, event, func,
    text, true,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.common.models import PKMixin
from app.common.types import UTCDateTime
from app.core.database import Base

UNPRINTED, IN_PRINT, PRINTED = "unprinted", "in_print", "printed"      # coupons.print_state
NOT_PRINTED = "not_printed"                                            # coupon_print_items.result (or PRINTED)
PRINT, REPRINT = "print", "reprint"                                    # coupon_print_requests.kind
MIXED, DIGITS = "mixed", "digits"                                      # coupon_format_versions.charset
MAX_LOT, MAX_PRINT = 1000, 200


class CouponFormatVersion(PKMixin, Base):
    """The code format; every save is a new row, so an old lot can always be explained."""
    __tablename__ = "coupon_format_versions"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("random_length BETWEEN 8 AND 16", name="random_length_valid"),
        CheckConstraint("charset = 'mixed' OR (charset = 'digits' AND random_length >= 10)", name="charset_valid"),
        CheckConstraint("separator IN ('', '-')", name="separator_valid"),
        CheckConstraint("group_size BETWEEN 2 AND 8", name="group_size_valid"),
    )

    version: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    prefix: Mapped[str] = mapped_column(String(6), nullable=False)
    random_length: Mapped[int] = mapped_column(Integer, nullable=False)
    charset: Mapped[str] = mapped_column(String(10), nullable=False)
    separator: Mapped[str] = mapped_column(String(1), nullable=False)
    group_size: Mapped[int] = mapped_column(Integer, nullable=False)
    saved_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    saved_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class CouponLot(PKMixin, Base):
    """One generation. ``updated_by`` is also the column ``lock_row`` uses."""
    __tablename__ = "coupon_lots"
    __table_args__ = (CheckConstraint(f"quantity BETWEEN 1 AND {MAX_LOT}", name="quantity_valid"),)

    lot_no: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id"), nullable=False)
    # No: its coupons count only on a bill of ``branch_id``.
    all_branches: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    format_version_id: Mapped[int] = mapped_column(ForeignKey("coupon_format_versions.id"), nullable=False)
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False,
                                                    index=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class CouponLotTerms(PKMixin, Base):
    """The offer of a lot. An edit adds a version; printed coupons keep theirs."""
    __tablename__ = "coupon_lot_terms"
    __table_args__ = (
        UniqueConstraint("lot_id", "version", name="uq_coupon_lot_terms_lot_version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("min_bill IS NULL OR min_bill > 0", name="min_bill_positive"),
        CheckConstraint("valid_until >= valid_from", name="dates_in_order"),
        CheckConstraint("version = 1 OR length(trim(reason)) > 0", name="reason_required"),
    )

    lot_id: Mapped[int] = mapped_column(ForeignKey("coupon_lots.id"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    min_bill: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)


class Coupon(PKMixin, Base):
    __tablename__ = "coupons"
    __table_args__ = (
        UniqueConstraint("lot_id", "serial", name="uq_coupons_lot_serial"),
        CheckConstraint("serial >= 1", name="serial_positive"),
        CheckConstraint("print_state IN ('unprinted', 'in_print', 'printed')", name="print_state_valid"),
        CheckConstraint("(print_state = 'printed') = (printed_at IS NOT NULL)", name="printed_at_matches"),
        CheckConstraint("(cancelled_at IS NULL) = (cancelled_by IS NULL)", name="cancelled_together"),
        CheckConstraint("cancelled_at IS NULL OR length(trim(cancel_reason)) > 0", name="cancel_reason_required"),
        CheckConstraint("cancelled_at IS NULL OR print_state <> 'in_print'", name="not_cancelled_in_print"),
        Index("ix_coupons_lot_state", "lot_id", "print_state"),
    )

    lot_id: Mapped[int] = mapped_column(ForeignKey("coupon_lots.id"), nullable=False)
    serial: Mapped[int] = mapped_column(Integer, nullable=False)
    terms_id: Mapped[int] = mapped_column(ForeignKey("coupon_lot_terms.id"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    code_key: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)     # capitals, no dashes: for ever
    print_state: Mapped[str] = mapped_column(String(10), nullable=False, default=UNPRINTED,
                                             server_default=UNPRINTED)
    printed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    cancel_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class CouponPrintRequest(PKMixin, Base):
    """One print or reprint, and what a person said came out of the printer."""
    __tablename__ = "coupon_print_requests"
    __table_args__ = (
        CheckConstraint("kind IN ('print', 'reprint')", name="kind_valid"),
        CheckConstraint(f"quantity BETWEEN 1 AND {MAX_PRINT}", name="quantity_valid"),
        CheckConstraint("kind = 'print' OR length(trim(reason)) > 0", name="reprint_reason_required"),
        CheckConstraint("(handed_over_at IS NULL) = (handed_over_by IS NULL) "
                        "AND (handed_over_at IS NULL) = (page_token IS NULL)", name="handover_together"),
        CheckConstraint("(outcome_at IS NULL) = (outcome_by IS NULL)", name="outcome_together"),
    )

    lot_id: Mapped[int] = mapped_column(ForeignKey("coupon_lots.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    design: Mapped[dict] = mapped_column(JSON, nullable=False)
    design_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    idempotency_key: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    page_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handed_over_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    handed_over_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    outcome_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    outcome_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    outcome_note: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")


class CouponPrintItem(PKMixin, Base):
    __tablename__ = "coupon_print_items"
    __table_args__ = (
        UniqueConstraint("request_id", "position", name="uq_coupon_print_items_request_position"),
        UniqueConstraint("request_id", "coupon_id", name="uq_coupon_print_items_request_coupon"),
        CheckConstraint("position >= 1", name="position_positive"),
        CheckConstraint("result IS NULL OR result IN ('printed', 'not_printed')", name="result_valid"),
        # One print without an answer per coupon, whatever the concurrency.
        Index("uq_coupon_print_items_open", "coupon_id", unique=True, sqlite_where=text("result IS NULL"),
              postgresql_where=text("result IS NULL")),
        Index("ix_coupon_print_items_coupon_id", "coupon_id"),
    )

    request_id: Mapped[int] = mapped_column(ForeignKey("coupon_print_requests.id"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    coupon_id: Mapped[int] = mapped_column(ForeignKey("coupons.id"), nullable=False)
    printed_values: Mapped[dict] = mapped_column(JSON, nullable=False)
    result: Mapped[str | None] = mapped_column(String(12), nullable=True)


class CouponRedemption(PKMixin, Base):
    """One use of a coupon on a sales bill. Cancelling the bill fills the reversal once; the row stays for ever."""
    __tablename__ = "coupon_redemptions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("eligible_amount > amount", name="eligible_above_amount"),
        CheckConstraint("(reversed_at IS NULL) = (reversed_by IS NULL) "
                        "AND (reversed_at IS NULL) = (reversal_event_id IS NULL)", name="reversal_together"),
        CheckConstraint("reversed_at IS NULL OR length(trim(reversal_reason)) > 0", name="reversal_reason_required"),
        # One open use per coupon and one coupon per bill, whatever the concurrency.
        Index("uq_coupon_redemptions_open_coupon", "coupon_id", unique=True, sqlite_where=text("reversed_at IS NULL"),
              postgresql_where=text("reversed_at IS NULL")),
        Index("uq_coupon_redemptions_open_sale", "sale_id", unique=True, sqlite_where=text("reversed_at IS NULL"),
              postgresql_where=text("reversed_at IS NULL")),
        Index("ix_coupon_redemptions_coupon_id", "coupon_id"),
        Index("ix_coupon_redemptions_sale_id", "sale_id"),
    )

    coupon_id: Mapped[int] = mapped_column(ForeignKey("coupons.id"), nullable=False)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    eligible_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)       # the bill's Subtotal
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), nullable=False, index=True)
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    redeemed_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    redeemed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False,
                                                     index=True)
    reversed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reversed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reversal_reason: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    reversal_event_id: Mapped[int | None] = mapped_column(ForeignKey("sale_events.id"), nullable=True)


# ---------------------------------------------------------------------------------------------
# What the database itself refuses. The migration carries its own copy; a test compares the two.
# ---------------------------------------------------------------------------------------------
def _changed(*columns: str) -> str:
    """A condition: one of these columns changes. CAST: PostgreSQL cannot compare json values."""
    return " OR ".join(f"CAST(OLD.{c} AS TEXT) {{ne}} CAST(NEW.{c} AS TEXT)" for c in columns)


REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("coupon_format_versions", "no_update", None, "Saved code formats cannot be changed"),
    ("coupon_lot_terms", "no_update", None, "Saved coupon terms cannot be changed"),
    ("coupon_lots", "facts_fixed", _changed("lot_no", "branch_id", "quantity", "format_version_id", "idempotency_key",
                                            "request_hash", "created_by", "created_at"),
     "The number, quantity and origin of a coupon lot cannot be changed"),
    ("coupons", "cancelled_fixed", "OLD.cancelled_at IS NOT NULL", "A cancelled coupon cannot be changed"),
    ("coupons", "code_fixed", _changed("lot_id", "serial", "code", "code_key"),
     "The lot, serial and code of a coupon cannot be changed"),
    ("coupons", "terms_fixed", f"OLD.print_state <> 'unprinted' AND ({_changed('terms_id')})",
     "The terms of a printed coupon cannot be changed"),
    ("coupons", "print_order", "(OLD.print_state = 'printed' AND NEW.print_state <> 'printed') "
                               "OR (OLD.print_state = 'unprinted' AND NEW.print_state = 'printed')",
     "A coupon is printed only through a print request, and stays printed"),
    ("coupon_print_requests", "outcome_fixed", "OLD.outcome_at IS NOT NULL",
     "What came out of the printer is already recorded"),
    ("coupon_print_requests", "facts_fixed",
     _changed("lot_id", "kind", "quantity", "design", "design_version", "reason", "idempotency_key", "request_hash",
              "requested_by", "requested_at") + " OR (OLD.handed_over_at IS NOT NULL AND ("
     + _changed("page_token", "handed_over_by", "handed_over_at") + "))",
     "A coupon print request cannot be changed"),
    ("coupon_print_items", "fixed", "OLD.result IS NOT NULL OR "
     + _changed("request_id", "position", "coupon_id", "printed_values"), "A printed coupon record cannot be changed"),
    ("coupon_redemptions", "fixed", "OLD.reversed_at IS NOT NULL OR "
     + _changed("coupon_id", "sale_id", "amount", "eligible_amount", "customer_id", "employee_id", "redeemed_by",
                "redeemed_at"), "The record of a used coupon cannot be changed"),
)
TABLES = ("coupon_format_versions", "coupon_lots", "coupon_lot_terms", "coupons", "coupon_print_requests",
          "coupon_print_items", "coupon_redemptions")


def statements(dialect: str, table: str) -> list[str]:
    """The triggers of one table."""
    out = []
    if dialect == "sqlite":
        for t, name, when, message in REFUSED_UPDATES:
            if t == table:
                cond = f"WHEN {when.format(ne='IS NOT')} " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} {cond}"
                           f"BEGIN SELECT RAISE(ABORT, '{message}'); END")
        out.append(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                   f"BEGIN SELECT RAISE(ABORT, '{table} rows cannot be deleted'); END")
    elif dialect == "postgresql":
        if table == TABLES[0]:
            out.append("CREATE OR REPLACE FUNCTION coupons_refuse() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
                       "RAISE EXCEPTION USING MESSAGE = TG_ARGV[0], ERRCODE = 'integrity_constraint_violation'; END $$")
        for t, name, when, message in REFUSED_UPDATES:
            if t == table:
                cond = f"WHEN ({when.format(ne='IS DISTINCT FROM')}) " if when else ""
                out.append(f"CREATE TRIGGER {t}_{name} BEFORE UPDATE ON {t} FOR EACH ROW {cond}"
                           f"EXECUTE FUNCTION coupons_refuse('{message}')")
        for what, each in (("DELETE", "ROW"), ("TRUNCATE", "STATEMENT")):
            out.append(f"CREATE TRIGGER {table}_no_{what.lower()} BEFORE {what} ON {table} FOR EACH {each} "
                       f"EXECUTE FUNCTION coupons_refuse('{table} rows cannot be deleted')")
    return out


for _model in (CouponFormatVersion, CouponLot, CouponLotTerms, Coupon, CouponPrintRequest, CouponPrintItem,
               CouponRedemption):
    for _dialect in ("sqlite", "postgresql"):
        for _stmt in statements(_dialect, _model.__tablename__):
            event.listen(_model.__table__, "after_create", DDL(_stmt).execute_if(dialect=_dialect))
