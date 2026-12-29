"""Tax documents (GST Phase 1B, batch 1; docs/proposals/GST_PHASE_1B.md section 4).

Each issued invoice, note, Metal Invoice, Self-Invoice and Purchase Voucher is kept here as it was printed. The bill,
purchase or dealer entry stays the working record; these rows only say what was issued. Nothing here moves money, stock
or a ledger. Only ``documents.py`` writes them.

The triggers at the end let the database itself refuse what must never happen. The migration carries its own copy; a
test compares the two.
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
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.common.models import AuditMixin, OfBranchMixin, PKMixin, TimestampMixin
from app.common.types import UTCDateTime
from app.core.database import Base
from app.modules.gst.triggers import changed, protect

_MONEY = Numeric(14, 2)
_WT = Numeric(12, 3)
_RATE = Numeric(6, 3)
_ZERO = Decimal("0")

# gst_documents.doc_type. PV is the only one that is not a statutory document.
INV, CN, DN, MI, SI, PV = "INV", "CN", "DN", "MI", "SI", "PV"
DOC_TYPES = (INV, CN, DN, MI, SI, PV)
SERIES = (CN, DN, MI, PV, SI)                 # invoices use the bill numbers
ISSUED, SUPERSEDED, DOC_CANCELLED = "issued", "superseded", "cancelled"
# gst_document_links.relation
ADJUSTS, ADDED_TO, REPLACES = "adjusts", "added_to", "replaces"
# gst_periods.status. "Ended" is not one: it follows from the date.
OPEN, REVIEWED, GSTR1_FILED, GSTR3B_FILED = "open", "reviewed", "gstr1_filed", "gstr3b_filed"
FILED = (GSTR1_FILED, GSTR3B_FILED)
# gst_options.option_key
REGISTER, METAL_TWO_SUPPLY, REVERSE_CHARGE = "register", "metal_two_supply", "reverse_charge"
JOB_WORK, CASH_LIMIT, METAL_INVOICE_HSN = "job_work", "cash_limit", "metal_invoice_hsn"
# GST Phase 2. A reverse charge case holds "<service code>@<rate>", or "off".
RCM_RENT, RCM_TRANSPORT, RCM_ADVOCATE, RCM_SECURITY = "rcm_rent", "rcm_transport", "rcm_advocate", "rcm_security"
RCM_CASES = (RCM_RENT, RCM_TRANSPORT, RCM_ADVOCATE, RCM_SECURITY)
MATCH_TOLERANCE, ANNUAL_RETURN = "match_tolerance", "annual_return"
INTEREST_METHOD, REVERSAL_INTEREST, NOTE_TABLE = "interest_method", "reversal_interest", "note_table"
LATE_INTEREST, LATE_FEE_DAY, LATE_FEE_NIL_DAY, LATE_FEE_CAP = "late_interest", "late_fee_day", "late_fee_nil_day", "late_fee_cap"
# The highest late fee of one return: without tax to pay, and by the turnover of the financial year before (``turnover_band``:
# "2627@small", never the turnover itself). ``late_fee_cap`` is the highest fee when that turnover is above ₹5 crore.
TURNOVER_BAND, LATE_FEE_CAP_NIL = "turnover_band", "late_fee_cap_nil"
LATE_FEE_CAP_SMALL, LATE_FEE_CAP_MEDIUM = "late_fee_cap_small", "late_fee_cap_medium"
LATE_FEE_KEYS = (LATE_FEE_DAY, LATE_FEE_NIL_DAY, LATE_FEE_CAP, LATE_FEE_CAP_NIL, LATE_FEE_CAP_SMALL, LATE_FEE_CAP_MEDIUM)
OPTION_KEYS = (REGISTER, METAL_TWO_SUPPLY, REVERSE_CHARGE, JOB_WORK, CASH_LIMIT, METAL_INVOICE_HSN, *RCM_CASES, MATCH_TOLERANCE,
               ANNUAL_RETURN, INTEREST_METHOD, REVERSAL_INTEREST, NOTE_TABLE, LATE_INTEREST, *LATE_FEE_KEYS,
               TURNOVER_BAND)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class GstOption(PKMixin, TimestampMixin, AuditMixin, Base):
    """A GST setting from a date; ``valid_to`` empty = current. The table starts empty: nothing is on."""

    __tablename__ = "gst_options"
    __table_args__ = (
        CheckConstraint(_in("option_key", OPTION_KEYS), name="option_key_valid"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="dates_in_order"),
        UniqueConstraint("option_key", "valid_from"),
        Index("ux_gst_options_current", "option_key", unique=True,
              sqlite_where=text("valid_to IS NULL"), postgresql_where=text("valid_to IS NULL")),
    )

    option_key: Mapped[str] = mapped_column(String(30), nullable=False)
    value: Mapped[str] = mapped_column(String(40), nullable=False)
    valid_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)


class GstPeriod(PKMixin, TimestampMixin, AuditMixin, Base):
    """One GST month. Its row is locked by every save that issues a document in it and by every step that closes it."""

    __tablename__ = "gst_periods"
    __table_args__ = (
        CheckConstraint(_in("status", (OPEN, REVIEWED, GSTR1_FILED, GSTR3B_FILED)), name="status_valid"),
        CheckConstraint("length(period) = 7", name="period_length"),
        CheckConstraint("version >= 1", name="version_positive"),
        UniqueConstraint("period"),
    )

    period: Mapped[str] = mapped_column(String(7), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=OPEN, server_default=OPEN, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)


class GstDocumentSeries(PKMixin, TimestampMixin, Base):
    """Not used any more: ``number_series`` continues it (migration c1a7e4f9b2d6). Kept so that going back is possible."""

    __tablename__ = "gst_document_series"
    __table_args__ = (
        CheckConstraint(_in("doc_type", SERIES), name="doc_type_valid"),
        CheckConstraint("last_no >= 0", name="last_no_not_negative"),
        UniqueConstraint("doc_type", "fy"),
    )

    doc_type: Mapped[str] = mapped_column(String(3), nullable=False)
    fy: Mapped[str] = mapped_column(String(4), nullable=False)
    last_no: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)


class GstDocument(PKMixin, OfBranchMixin, Base):
    """One revision of one issued document, with a complete copy of what was printed."""

    __tablename__ = "gst_documents"
    __table_args__ = (
        Index("ix_gst_documents_branch_id_document_date", "branch_id", "document_date"),
        CheckConstraint(_in("doc_type", DOC_TYPES), name="doc_type_valid"),
        CheckConstraint(_in("status", (ISSUED, SUPERSEDED, DOC_CANCELLED)), name="status_valid"),
        CheckConstraint("revision_no >= 1 AND source_version >= 1", name="versions_positive"),
        CheckConstraint("(statutory AND reporting_period IS NOT NULL AND supply IS NOT NULL AND doc_type <> 'PV') OR "
                        "(NOT statutory AND doc_type = 'PV' AND reporting_period IS NULL)",
                        name="statutory_complete"),
        CheckConstraint("(CASE WHEN sale_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN dealer_transaction_id IS NULL THEN 0 "
                        "ELSE 1 END) + (CASE WHEN purchase_id IS NULL THEN 0 ELSE 1 END) + (CASE WHEN supplier_bill_id IS NULL "
                        "THEN 0 ELSE 1 END) = 1", name="one_source"),
        CheckConstraint("sale_event_id IS NULL OR sale_id IS NOT NULL", name="event_of_sale"),
        CheckConstraint("party_type IN ('customer', 'dealer', 'supplier')", name="party_type_valid"),
        CheckConstraint("delivery_mode IN ('collected', 'delivered', 'courier')", name="delivery_mode_valid"),
        CheckConstraint("supply IS NULL OR supply IN ('intra', 'inter')", name="supply_valid"),
        CheckConstraint("supply IS NULL OR (supply = 'intra' AND igst = 0) OR (supply = 'inter' AND cgst = 0 AND "
                        "sgst = 0)", name="tax_matches_supply"),
        CheckConstraint("taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0 AND total >= 0",
                        name="amounts_not_negative"),
        CheckConstraint("round_off >= -1 AND round_off <= 1", name="round_off_small"),
        CheckConstraint("length(snapshot_sha256) = 64", name="hash_length"),
        CheckConstraint("(status = 'cancelled') = (cancelled_at IS NOT NULL)", name="cancelled_when_cancelled"),
        UniqueConstraint("doc_no", "revision_no"),
        # One save of a bill, dealer entry or purchase issues each kind of document once. A credit note past the legal
        # time limit is kept apart from one that still lowers the tax (gst_effective).
        UniqueConstraint("sale_event_id", "doc_type", "gst_effective", name="uq_gst_documents_sale_event"),
        UniqueConstraint("dealer_transaction_id", "source_version", "doc_type", name="uq_gst_documents_dealer_version"),
        UniqueConstraint("purchase_id", "source_version", "doc_type", name="uq_gst_documents_purchase_version"),
        UniqueConstraint("supplier_bill_id", "source_version", "doc_type", name="uq_gst_documents_bill_version"),
        Index("ux_gst_documents_issued", "doc_no", unique=True,
              sqlite_where=text("status = 'issued'"), postgresql_where=text("status = 'issued'")),
        Index("ix_gst_documents_period", "reporting_period", "doc_type"),
        Index("ix_gst_documents_sale_id", "sale_id"),
        Index("ix_gst_documents_party", "party_type", "party_id"),
    )

    doc_type: Mapped[str] = mapped_column(String(3), nullable=False)
    doc_no: Mapped[str] = mapped_column(String(16), nullable=False)
    revision_no: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    fy: Mapped[str] = mapped_column(String(4), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default=ISSUED, server_default=ISSUED, nullable=False)
    statutory: Mapped[bool] = mapped_column(Boolean, nullable=False)
    gst_effective: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    document_date: Mapped[dt.date] = mapped_column(Date, nullable=False)          # printed on the document
    transaction_date: Mapped[dt.date] = mapped_column(Date, nullable=False)       # the bill's or entry's own date
    supply_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)      # a missed sale only
    reporting_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    sale_id: Mapped[int | None] = mapped_column(ForeignKey("sales.id"), nullable=True)
    dealer_transaction_id: Mapped[int | None] = mapped_column(ForeignKey("dealer_transactions.id"), nullable=True)
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchases.id"), nullable=True)
    supplier_bill_id: Mapped[int | None] = mapped_column(ForeignKey("supplier_bills.id"), nullable=True)
    sale_event_id: Mapped[int | None] = mapped_column(ForeignKey("sale_events.id"), nullable=True)
    source_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    party_type: Mapped[str] = mapped_column(String(10), nullable=False)
    party_id: Mapped[int] = mapped_column(Integer, nullable=False)
    party_name: Mapped[str] = mapped_column(String(200), nullable=False)
    party_gstin: Mapped[str] = mapped_column(String(15), default="", server_default="", nullable=False)
    party_address: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    party_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    delivery_mode: Mapped[str] = mapped_column(String(10), default="collected", server_default="collected", nullable=False)
    delivery_address: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    delivery_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    # Empty on a PV, and on a note to an old bill whose State was never recorded (listed as an exception, never guessed).
    place_of_supply: Mapped[str | None] = mapped_column(String(2), nullable=True)
    supply: Mapped[str | None] = mapped_column(String(5), nullable=True)
    supply_rule: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    supply_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    round_off: Mapped[Decimal] = mapped_column(_MONEY, default=_ZERO, server_default="0", nullable=False)
    total: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(20), default="", server_default="", nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    layout_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    sent_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    sent_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class GstDocumentLine(PKMixin, Base):
    __tablename__ = "gst_document_lines"
    __table_args__ = (
        CheckConstraint("quantity >= 0 AND pcs >= 0 AND taxable >= 0 AND cgst >= 0 AND sgst >= 0 AND igst >= 0",
                        name="amounts_not_negative"),
        UniqueConstraint("document_id", "line_no"),
        Index("ix_gst_document_lines_original_line_id", "original_line_id"),
    )

    document_id: Mapped[int] = mapped_column(ForeignKey("gst_documents.id"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    sale_item_id: Mapped[int | None] = mapped_column(ForeignKey("sale_items.id"), nullable=True)
    original_line_id: Mapped[int | None] = mapped_column(ForeignKey("gst_document_lines.id"), nullable=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    hsn_code: Mapped[str] = mapped_column(String(8), nullable=False)
    unit_code: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(_WT, nullable=False)
    pcs: Mapped[int] = mapped_column(Integer, nullable=False)
    gross_wt: Mapped[Decimal | None] = mapped_column(_WT, nullable=True)
    net_wt: Mapped[Decimal | None] = mapped_column(_WT, nullable=True)
    purity: Mapped[Decimal | None] = mapped_column(Numeric(6, 3), nullable=True)
    tax_rate: Mapped[Decimal] = mapped_column(_RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    sgst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(_MONEY, nullable=False)


class GstDocumentLink(PKMixin, Base):
    """What a note corrects, or the bill an added invoice belongs to. A bill from before the register has no row in
    ``gst_documents``: its own number and date are given instead."""

    __tablename__ = "gst_document_links"
    __table_args__ = (
        CheckConstraint(_in("relation", (ADJUSTS, ADDED_TO, REPLACES)), name="relation_valid"),
        CheckConstraint("related_document_id IS NOT NULL OR original_no <> ''", name="original_given"),
        UniqueConstraint("document_id", "relation", "related_document_id", name="uq_gst_document_links_related"),
        Index("ux_gst_document_links_original", "document_id", "relation", "original_no", unique=True,
              sqlite_where=text("related_document_id IS NULL"), postgresql_where=text("related_document_id IS NULL")),
        Index("ix_gst_document_links_related_document_id", "related_document_id"),
    )

    document_id: Mapped[int] = mapped_column(ForeignKey("gst_documents.id"), nullable=False)
    relation: Mapped[str] = mapped_column(String(10), nullable=False)
    related_document_id: Mapped[int | None] = mapped_column(ForeignKey("gst_documents.id"), nullable=True)
    original_no: Mapped[str] = mapped_column(String(60), default="", server_default="", nullable=False)
    original_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)


class GstDocumentDetail(PKMixin, Base):
    """The customer's address, added after a document was issued without it (decision D4). The document never changes."""

    __tablename__ = "gst_document_details"
    __table_args__ = (
        CheckConstraint("trim(party_address) <> '' AND trim(reason) <> '' AND length(party_state_code) = 2",
                        name="details_given"),
        Index("ix_gst_document_details_document_id", "document_id"),
    )

    document_id: Mapped[int] = mapped_column(ForeignKey("gst_documents.id"), nullable=False)
    party_address: Mapped[str] = mapped_column(Text, nullable=False)
    party_state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    previous_address: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    previous_state_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), server_default=func.now(), nullable=False)
    created_by: Mapped[int] = mapped_column(Integer, nullable=False)


# ---------------------------------------------------------------------------------------------
# What the database itself refuses. The migration carries its own copy; a test compares the two.
# ---------------------------------------------------------------------------------------------
_FILED_SQL = "('gstr1_filed', 'gstr3b_filed')"
_FIXED = ("doc_type", "doc_no", "revision_no", "fy", "statutory", "gst_effective", "document_date", "transaction_date",
          "supply_date", "reporting_period", "sale_id", "dealer_transaction_id", "purchase_id", "sale_event_id",
          "source_version", "party_type", "party_id", "party_name", "party_gstin", "party_address", "party_state_code",
          "delivery_mode", "delivery_address", "delivery_state_code", "place_of_supply", "supply", "supply_rule",
          "supply_reason", "reverse_charge", "taxable", "cgst", "sgst", "igst", "round_off", "total", "reason_code",
          "reason", "snapshot", "snapshot_sha256", "layout_version", "created_at", "created_by")

# (table, trigger name, WHEN condition or None for "every update", message)
REFUSED_UPDATES: tuple[tuple[str, str, str | None, str], ...] = (
    ("gst_documents", "fixed",
     changed(*_FIXED)
     + " OR (OLD.status <> NEW.status AND NOT (OLD.status = 'issued' AND NEW.status IN ('superseded', 'cancelled')))"
     + " OR ((" + changed("cancelled_at", "cancelled_by", "cancel_reason")
     + ") AND NOT (OLD.status = 'issued' AND NEW.status = 'cancelled'))"
     + " OR (OLD.sent_at IS NOT NULL AND (" + changed("sent_at", "sent_by") + "))",
     "An issued tax document cannot be changed"),
    ("gst_document_lines", "no_update", None, "A line of an issued tax document cannot be changed"),
    ("gst_document_links", "no_update", None, "A link of an issued tax document cannot be changed"),
    ("gst_document_details", "no_update", None, "Added customer details cannot be changed: add new ones"),
    ("gst_periods", "forward",
     "OLD.period <> NEW.period OR (OLD.status = 'gstr1_filed' AND NEW.status IN ('open', 'reviewed'))"
     " OR (OLD.status = 'gstr3b_filed' AND (" + changed("status", "version", "reviewed_at", "reviewed_by", "note") + "))",
     "A filed GST month cannot be reopened or changed"),
    ("gst_document_series", "forward", "NEW.last_no < OLD.last_no OR " + changed("doc_type", "fy"),
     "A document number is never used again"),
)
NO_DELETE = ("gst_documents", "gst_document_lines", "gst_document_links", "gst_document_details", "gst_periods",
             "gst_document_series")
# (table, trigger name, event, condition, message): conditions that read another table.
_NEW_IN_FILED = "EXISTS (SELECT 1 FROM gst_periods p WHERE p.period = NEW.reporting_period AND p.status IN " + _FILED_SQL + ")"
LOOKUPS: tuple[tuple[str, str, str, str, str], ...] = (
    ("gst_documents", "month_open", "INSERT", _NEW_IN_FILED, "The GST month of this document is already filed"),
    ("gst_documents", "month_open_change", "UPDATE", "OLD.status <> NEW.status AND " + _NEW_IN_FILED,
     "The GST month of this document is already filed"),
    ("gst_documents", "bill_number", "INSERT",
     "NEW.doc_type = 'INV' AND EXISTS (SELECT 1 FROM sales s WHERE s.bill_no = NEW.doc_no AND s.id <> NEW.sale_id)",
     "This number belongs to another bill"),
)

protect((GstPeriod, GstDocumentSeries, GstDocument, GstDocumentLine, GstDocumentLink, GstDocumentDetail),
        REFUSED_UPDATES, LOOKUPS, NO_DELETE)
