"""GST months and returns (Phase 1B, batch 3; docs/proposals/GST_PHASE_1B.md sections 4.7 to 4.9).

What was filed on the portal, by the accountant, and recorded here by the Admin; which documents each return contained;
what was filed wrongly and where it is corrected; and the written position on an open point. Nothing here changes a
document, a bill, a ledger or stock. ``months.py`` is the only writer.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.triggers import changed, protect

GSTR1, GSTR1A, GSTR3B = "GSTR1", "GSTR1A", "GSTR3B"
FORMS = (GSTR1, GSTR1A, GSTR3B)
# gst_filing_documents.family: a document is in GSTR-1 (with its GSTR-1A) once, and in GSTR-3B once.
OUTWARD, SUMMARY = "GSTR1", "GSTR3B"
# gst_corrections.kind
FILED_WRONG, MISSED_SALE, TAX_TYPE = "filed_wrong", "missed_sale", "tax_type"
# gst_corrections.route
R_GSTR1A, R_LATER, R_CURRENT, R_CREDIT_NOTE = "gstr1a", "later_gstr1", "current", "credit_note"
C_OPEN, C_REPORTED, C_WITHDRAWN = "open", "reported", "withdrawn"
# gst_exception_notes.state
EXPLAINED, POSITION = "explained", "accountant_position"


class GstPeriodFiling(PKMixin, Base):
    """One return of a month as it was filed on the portal. ``figures`` is what the ERP showed, ``portal_totals`` what
    was really filed; the two may differ, and both are kept."""

    __tablename__ = "gst_period_filings"
    __table_args__ = (
        CheckConstraint("form IN ('GSTR1', 'GSTR1A', 'GSTR3B')", name="form_valid"),
        CheckConstraint("trim(arn) <> ''", name="arn_given"),
        UniqueConstraint("period_id", "form"),
    )

    period_id: Mapped[int] = mapped_column(ForeignKey("gst_periods.id"), nullable=False)
    form: Mapped[str] = mapped_column(String(6), nullable=False)
    arn: Mapped[str] = mapped_column(String(20), nullable=False)
    filed_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    figures: Mapped[dict] = mapped_column(JSON, nullable=False)
    portal_totals: Mapped[dict] = mapped_column(JSON, nullable=False)
    open_exceptions: Mapped[list] = mapped_column(JSON, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)


class GstFilingDocument(PKMixin, Base):
    """A document of the month in one filing, or left out of it with the reason."""

    __tablename__ = "gst_filing_documents"
    __table_args__ = (
        CheckConstraint("family IN ('GSTR1', 'GSTR3B')", name="family_valid"),
        CheckConstraint("included OR trim(left_out_reason) <> ''", name="left_out_reason_given"),
        UniqueConstraint("filing_id", "document_id"),
        # Once per kind of return: in GSTR-1 or its GSTR-1A, and independently in GSTR-3B.
        Index("ux_gst_filing_documents_included", "document_id", "family", unique=True,
              sqlite_where=text("included"), postgresql_where=text("included")),
        Index("ix_gst_filing_documents_document_id", "document_id"),
    )

    filing_id: Mapped[int] = mapped_column(ForeignKey("gst_period_filings.id"), nullable=False)
    document_id: Mapped[int] = mapped_column(ForeignKey("gst_documents.id"), nullable=False)
    family: Mapped[str] = mapped_column(String(6), nullable=False)
    included: Mapped[bool] = mapped_column(Boolean, nullable=False)
    return_table: Mapped[str] = mapped_column(String(5), nullable=False)
    left_out_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)


class GstCorrection(PKMixin, TimestampMixin, AuditMixin, Base):
    """A document is right but was filed wrongly, a sale was missed, or a tax type was corrected: what was filed, what is
    right, and in which return it is put right."""

    __tablename__ = "gst_corrections"
    __table_args__ = (
        CheckConstraint("kind IN ('filed_wrong', 'missed_sale', 'tax_type')", name="kind_valid"),
        CheckConstraint("route IN ('gstr1a', 'later_gstr1', 'current', 'credit_note')", name="route_valid"),
        CheckConstraint("status IN ('open', 'reported', 'withdrawn')", name="status_valid"),
        CheckConstraint("(status = 'reported') = (filing_id IS NOT NULL)", name="reported_in_a_filing"),
        CheckConstraint("document_id IS NOT NULL OR sale_id IS NOT NULL", name="subject_given"),
        CheckConstraint("trim(reason) <> ''", name="reason_given"),
        CheckConstraint("length(period) = 7 AND length(target_period) = 7", name="period_length"),
        Index("ix_gst_corrections_period", "period"),
        Index("ix_gst_corrections_target_period", "target_period"),
        Index("ux_gst_corrections_open", "document_id", unique=True,
              sqlite_where=text("status = 'open' AND kind = 'filed_wrong'"),
              postgresql_where=text("status = 'open' AND kind = 'filed_wrong'")),
    )

    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("gst_documents.id"), nullable=True)
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"), nullable=True)
    filed_figures: Mapped[dict] = mapped_column(JSON, nullable=False)
    correct_figures: Mapped[dict] = mapped_column(JSON, nullable=False)
    route: Mapped[str] = mapped_column(String(12), nullable=False)
    target_period: Mapped[str] = mapped_column(String(7), nullable=False)
    status: Mapped[str] = mapped_column(String(10), default=C_OPEN, server_default=C_OPEN, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    accountant_reference: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    filing_id: Mapped[int | None] = mapped_column(ForeignKey("gst_period_filings.id"), nullable=True)


class GstExceptionNote(PKMixin, Base):
    """What was said about an open point of a month. ``accountant_position`` and who gave it: only notes from before 2026-12-28, when
    the answers of the accountant moved out of the program; they still count as a reason. The open points
    themselves are worked out each time and never stored; a changed amount opens the point again."""

    __tablename__ = "gst_exception_notes"
    __table_args__ = (
        CheckConstraint("state IN ('explained', 'accountant_position')", name="state_valid"),
        CheckConstraint("trim(note) <> ''", name="note_given"),
        CheckConstraint("state = 'explained' OR (trim(given_by) <> '' AND given_on IS NOT NULL AND trim(reference) <> '')",
                        name="position_complete"),
        CheckConstraint("length(period) = 7", name="period_length"),
        Index("ix_gst_exception_notes_period", "period", "code"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(30), default="", server_default="", nullable=False)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    given_by: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    given_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    reference: Mapped[str] = mapped_column(String(200), default="", server_default="", nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)


# What the database itself refuses. The migration carries its own copy; a test compares the two.
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_period_filings", "no_update", None, "A recorded GST return cannot be changed"),
    ("gst_filing_documents", "no_update", None, "The document list of a recorded GST return cannot be changed"),
    ("gst_exception_notes", "no_update", None, "A note on an open GST point cannot be changed: add a new one"),
    ("gst_corrections", "fixed",
     changed("kind", "period", "document_id", "sale_id", "filed_figures", "correct_figures", "route", "target_period",
             "reason", "accountant_reference", "created_at", "created_by")
     + " OR (OLD.status <> 'open' AND (" + changed("status", "filing_id") + "))",
     "A GST correction cannot be changed: withdraw it and enter a new one"),
)
NO_DELETE = ("gst_period_filings", "gst_filing_documents", "gst_exception_notes", "gst_corrections")
LOOKUPS: tuple[tuple[str, str, str, str, str], ...] = (
    ("gst_filing_documents", "own_month", "INSERT",
     "NOT EXISTS (SELECT 1 FROM gst_period_filings f JOIN gst_periods p ON p.id = f.period_id JOIN gst_documents d "
     "ON d.id = NEW.document_id WHERE f.id = NEW.filing_id AND d.reporting_period = p.period)",
     "This document belongs to another GST month"),
)

protect((GstPeriodFiling, GstFilingDocument, GstCorrection, GstExceptionNote), REFUSED_UPDATES, LOOKUPS, NO_DELETE)
