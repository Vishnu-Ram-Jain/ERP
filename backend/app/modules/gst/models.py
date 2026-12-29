"""GST Phase 1A (owner 2026-12-25): the shop's registration by date, the statutory rate reference by date, and where
imported records came from. Design: docs/proposals/GST_PHASE_1A.md §1.

Rows are never deleted. ``gst_rates`` only *states* the legal rate of a code: the Tax Master (``taxes``) still
calculates the GST on bills and purchases until Phase 1B.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, TimestampMixin
from app.core.database import Base

# import_records.gst_status
REVIEW, REPORTED, REPORTABLE, NOT_APPLICABLE = "review", "reported_elsewhere", "reportable", "not_applicable"
# The records whose GST is reported: only these carry a status of their own.
DOCUMENTS = ("sale", "purchase", "purchase_return", "credit_note", "debit_note")
_DOCUMENTS_SQL = "('sale', 'purchase', 'purchase_return', 'credit_note', 'debit_note')"


class GstRegistration(PKMixin, TimestampMixin, AuditMixin, Base):
    """The shop's GST registration. One row per period; ``valid_to`` empty = the current one."""

    __tablename__ = "gst_registrations"
    __table_args__ = (
        CheckConstraint("registration_type IN ('regular', 'composition')", name="registration_type_valid"),
        CheckConstraint("filing_frequency IN ('monthly', 'quarterly')", name="filing_frequency_valid"),
        CheckConstraint("status IN ('active', 'suspended', 'cancelled')", name="status_valid"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="dates_in_order"),
        UniqueConstraint("valid_from"),
        Index("ux_gst_registrations_current", text("(valid_to IS NULL)"), unique=True,
              sqlite_where=text("valid_to IS NULL"), postgresql_where=text("valid_to IS NULL")),
    )

    legal_name: Mapped[str] = mapped_column(String(150), nullable=False)
    trade_name: Mapped[str] = mapped_column(String(150), nullable=False)
    gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    pincode: Mapped[str] = mapped_column(String(6), nullable=False)
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    registration_type: Mapped[str] = mapped_column(String(20), default="regular", server_default="regular", nullable=False)
    registered_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    filing_frequency: Mapped[str] = mapped_column(String(10), default="monthly", server_default="monthly", nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="active", server_default="active", nullable=False)
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    change_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)


class GstRate(PKMixin, TimestampMixin, AuditMixin, Base):
    """The GST rate of an HSN or SAC code from a date. A saved code, rate or start date never changes: a new rate is
    a new row. ``valid_from`` is when the ERP starts using the row; ``statutory_from`` is the date of the notification
    itself, empty until it is confirmed."""

    __tablename__ = "gst_rates"
    __table_args__ = (
        CheckConstraint("kind IN ('HSN', 'SAC')", name="kind_valid"),
        CheckConstraint("treatment IN ('taxable', 'nil', 'exempt', 'non_gst')", name="treatment_valid"),
        CheckConstraint("rate >= 0 AND rate <= 100 AND (treatment = 'taxable' OR rate = 0)", name="rate_valid"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="dates_in_order"),
        UniqueConstraint("code", "variant", "valid_from"),
        Index("ux_gst_rates_current", "code", "variant", unique=True,
              sqlite_where=text("valid_to IS NULL"), postgresql_where=text("valid_to IS NULL")),
    )

    code: Mapped[str] = mapped_column(String(8), nullable=False)
    variant: Mapped[str] = mapped_column(String(30), default="", server_default="", nullable=False)
    kind: Mapped[str] = mapped_column(String(3), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    # Set only when every sale of the code is by weight; empty = the bill line decides (GMS or PCS).
    unit_code: Mapped[str] = mapped_column(String(10), default="", server_default="", nullable=False)
    treatment: Mapped[str] = mapped_column(String(12), default="taxable", server_default="taxable", nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(6, 3), nullable=False)
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    statutory_from: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    reference: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)


class ImportRecord(PKMixin, TimestampMixin, AuditMixin, Base):
    """One record brought in from the old system. The original id, number and date are kept as they were.
    ``entity_id`` points to different tables, so ``gst.imports`` checks that the record exists."""

    __tablename__ = "import_records"
    __table_args__ = (
        CheckConstraint(
            f"(entity_type IN {_DOCUMENTS_SQL} AND gst_status IN ('review', 'reported_elsewhere', 'reportable')) OR "
            f"(entity_type NOT IN {_DOCUMENTS_SQL} AND gst_status = 'not_applicable')", name="gst_status_valid"),
        CheckConstraint("source_ref <> ''", name="source_ref_given"),
        UniqueConstraint("source_system", "entity_type", "source_ref"),
        Index("ix_import_records_entity", "entity_type", "entity_id"),
        # One bill has one origin; two old customers may become one ERP customer.
        Index("ux_import_records_document", "entity_type", "entity_id", unique=True,
              sqlite_where=text(f"entity_type IN {_DOCUMENTS_SQL}"),
              postgresql_where=text(f"entity_type IN {_DOCUMENTS_SQL}")),
    )

    source_system: Mapped[str] = mapped_column(String(20), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    source_ref: Mapped[str] = mapped_column(String(80), nullable=False)
    source_doc_no: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False, index=True)
    source_doc_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    batch: Mapped[str] = mapped_column(String(40), nullable=False)
    gst_status: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
